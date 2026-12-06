import json
from pathlib import Path

import pdfplumber

from app.evaluation.datasets import derive_unaffected_keys, load_sequence_dataset
from app.evaluation.predictions import (
    CandidateDiagnostic,
    MethodCasePrediction,
    PredictedEvidence,
    PredictedFlag,
    PredictedItem,
    PredictedOperation,
)
from app.evaluation.scoring import (
    Metric,
    aggregate,
    extraction_item_outcomes,
    issue_outcomes,
    score_case,
    score_extraction,
    state_item_outcomes,
)

DATA = Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1"


def test_state_item_outcomes_cover_alias_values_duplicates_extras_and_unproduced():
    case = _case()
    expected = case.expected_states[0][0].model_copy(
        update={"aliases": ("alternate deadline",), "value_aliases": ("May 14",)}
    )
    rows = (
        PredictedItem(name=" alternate deadline ", value="may 14", status="stated"),
        PredictedItem(name=expected.key, value="wrong", status="stated"),
        PredictedItem(name="unknown field", value="x", status="stated"),
        PredictedItem(name=expected.key, value=None, status="uncertain"),
    )
    result = state_item_outcomes(rows, (expected,))
    assert [item["outcome"] for item in result["items"]] == [
        "correct",
        "duplicate",
        "extra",
        "not_scored",
    ]
    assert result["items"][0]["expected_key"] == expected.key
    assert result["items"][0]["value_match"] == "alias"
    normalized = state_item_outcomes(
        (PredictedItem(name=expected.key, value=f" {expected.value.upper()} ", status="stated"),),
        (expected,),
    )
    assert normalized["items"][0]["value_match"] == "normalized"
    overlapping_alias = expected.model_copy(
        update={"value_aliases": (f" {expected.value.upper()} ",)}
    )
    overlapping = state_item_outcomes(
        (PredictedItem(name=expected.key, value=f" {expected.value.upper()} ", status="stated"),),
        (overlapping_alias,),
    )
    assert overlapping["items"][0]["value_match"] == "normalized"
    assert (
        score_case(
            case,
            MethodCasePrediction(
                case_id=case.case_id,
                method="llm_only_baseline",
                condition="baseline_unassisted",
                execution="completed",
                states=(
                    (
                        PredictedItem(
                            name=expected.key, value=f" {expected.value.upper()} ", status="stated"
                        ),
                    ),
                ),
            ),
            {},
        )["snapshots"][0]["exact_value_correct"]
        == 1
    )
    absent = state_item_outcomes(None, (expected,))
    assert absent == {"produced": False, "items": [], "missing_keys": [expected.key]}


def test_issue_outcomes_keep_silent_resolution_separate_from_detection():
    case = next(c for c in load_sequence_dataset(DATA / "dataset.json").cases if c.expected_issues)
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(None for _ in case.documents),
    )
    outcomes = issue_outcomes(case, prediction)
    assert all(item["outcome"] == "not_detected" for item in outcomes)
    assert all(item["flag_index"] is None and not item["silent"] for item in outcomes)
    issue = case.expected_issues[0]
    flag = PredictedFlag(
        document_id=issue.document_id,
        kind=issue.kind,
        names=issue.keys,
        origin="test",
    )
    detected_prediction = prediction.model_copy(update={"flags": (flag,)})
    detected = issue_outcomes(case, detected_prediction)[0]
    assert detected["outcome"] == "detected" and detected["flag_index"] == 0
    silent_prediction = prediction.model_copy(
        update={
            "flags": (flag,),
            "operations": (
                PredictedOperation(
                    document_id=issue.document_id,
                    intent="update",
                    name=issue.keys[0],
                    value="contradictory value",
                ),
            ),
        }
    )
    silent = issue_outcomes(case, silent_prediction)[0]
    assert silent["outcome"] == "silently_resolved" and silent["silent"]


def test_extraction_item_outcomes_align_alias_keys_and_keep_status_mismatch():
    case = next(
        c
        for c in load_sequence_dataset(DATA / "dataset.json").cases
        if c.case_id == "conflicting-schedule"
    )
    document = case.documents[0]
    item = next(
        item
        for item in document.expected_extraction["requirements"]
        if item["name"] == "Site visit date"
    )
    alias = next(
        alias
        for state in case.expected_states[0]
        if state.key == "Site visit date"
        for alias in state.aliases
    )
    prediction = {
        "metadata": [],
        "requirements": [{**item, "name": alias, "status": "ambiguous"}],
        "instructions": [],
    }
    result = extraction_item_outcomes(document, case, prediction)
    row = result["predicted"][0]
    assert row["outcome"] == "incorrect"
    expected_index = document.expected_extraction["requirements"].index(item)
    assert row["expected"] == {"collection": "requirements", "index": expected_index}
    expected_row = next(
        row
        for row in result["expected"]
        if row["collection"] == "requirements" and row["index"] == expected_index
    )
    assert expected_row["outcome"] == "incorrect"


def test_synthetic_offline_outcomes_reconcile_with_all_captured_scores():
    from app.evaluation.baseline import ScriptedBaselineProvider, run_baseline_case
    from app.evaluation.end_to_end import _page_texts
    from app.evaluation.extraction_mode import run_extraction_mode

    dataset = load_sequence_dataset(DATA / "dataset.json")
    provider = ScriptedBaselineProvider.from_file(DATA / "scripted-predictions" / "baseline.json")
    for case in dataset.cases:
        provider.case_id = case.case_id
        prediction, _ = run_baseline_case(case, DATA, provider)
        score = score_case(case, prediction, _page_texts(case, DATA))
        for index, expected in enumerate(case.expected_states):
            items = prediction.states[index] if index < len(prediction.states) else None
            outcome = state_item_outcomes(items, expected)
            counts = {
                name: sum(row["outcome"] == name for row in outcome["items"])
                for name in ("correct", "incorrect", "extra", "duplicate")
            }
            snapshot = score["snapshots"][index]
            assert counts["correct"] == snapshot["normalized_correct"]
            assert counts["incorrect"] == snapshot["wrong"]
            assert counts["extra"] == snapshot["extra"]
            assert counts["duplicate"] == snapshot["duplicate"]
            assert len(outcome["missing_keys"]) == snapshot["missing"]
        issue_outcome = issue_outcomes(case, prediction)
        assert (
            sum(row["outcome"] == "detected" for row in issue_outcome)
            == score["issues"]["recall"].numerator
        )

    captured = json.loads(
        (Path(__file__).parent / "fixtures" / "synthetic-end-to-end-predictions.json").read_text()
    )
    expected_counts = {
        # Snapshot order: normalized, exact, wrong, missing, extra, duplicate; then issue recall.
        ("deadline-shift", "baseline_unassisted"): (
            ((6, 6, 0, 0, 0, 0), (6, 6, 0, 0, 0, 0)),
            (0, 0),
        ),
        ("deadline-shift", "tenderdiff_policy_reviewer"): (
            ((0, 0, 0, 6, 0, 0), (0, 0, 0, 6, 0, 0)),
            (0, 0),
        ),
        ("deadline-shift", "tenderdiff_oracle_reviewer"): (
            ((0, 0, 0, 6, 0, 0), (0, 0, 0, 6, 0, 0)),
            (0, 0),
        ),
        ("price-revisions", "baseline_unassisted"): (
            ((3, 3, 0, 3, 0, 0), (3, 3, 0, 3, 0, 0), (2, 2, 1, 3, 0, 0)),
            (0, 0),
        ),
        ("price-revisions", "tenderdiff_policy_reviewer"): (
            ((0, 0, 0, 6, 0, 0), (0, 0, 0, 6, 0, 0), (0, 0, 0, 6, 0, 0)),
            (0, 0),
        ),
        ("price-revisions", "tenderdiff_oracle_reviewer"): (
            ((0, 0, 0, 6, 0, 0), (0, 0, 0, 6, 0, 0), (0, 0, 0, 6, 0, 0)),
            (0, 0),
        ),
        ("equipment-add-remove", "baseline_unassisted"): (
            ((2, 2, 1, 5, 1, 0), (2, 2, 1, 6, 1, 0), (1, 1, 1, 6, 2, 0)),
            (0, 0),
        ),
        ("equipment-add-remove", "tenderdiff_policy_reviewer"): (
            ((0, 0, 0, 8, 0, 0), (0, 0, 0, 9, 0, 0), (0, 0, 0, 8, 0, 0)),
            (0, 0),
        ),
        ("equipment-add-remove", "tenderdiff_oracle_reviewer"): (
            ((0, 0, 0, 8, 0, 0), (1, 1, 0, 8, 0, 0), (1, 1, 0, 7, 0, 0)),
            (0, 0),
        ),
        ("table-and-wording", "baseline_unassisted"): (
            ((3, 3, 0, 4, 0, 0), (3, 3, 0, 4, 0, 0)),
            (0, 0),
        ),
        ("table-and-wording", "tenderdiff_policy_reviewer"): (
            ((0, 0, 0, 7, 0, 0), (0, 0, 0, 7, 0, 0)),
            (0, 0),
        ),
        ("table-and-wording", "tenderdiff_oracle_reviewer"): (
            ((0, 0, 0, 7, 0, 0), (0, 0, 0, 7, 0, 0)),
            (0, 0),
        ),
        ("unsupported-extra", "baseline_unassisted"): (
            ((3, 3, 0, 3, 0, 0), (1, 1, 2, 4, 1, 0)),
            (0, 0),
        ),
        ("unsupported-extra", "tenderdiff_policy_reviewer"): (
            ((0, 0, 0, 6, 0, 0), (0, 0, 0, 7, 0, 0)),
            (0, 0),
        ),
        ("unsupported-extra", "tenderdiff_oracle_reviewer"): (
            ((0, 0, 0, 6, 0, 0), (1, 1, 0, 6, 0, 0)),
            (0, 0),
        ),
    }
    assert {(record["case_id"], record["condition"]) for record in captured} == set(expected_counts)
    cases_by_id = {case.case_id: case for case in dataset.cases}
    for record in captured:
        case = cases_by_id[record["case_id"]]
        expected_snapshots, expected_issues = expected_counts[
            (record["case_id"], record["condition"])
        ]
        prediction = MethodCasePrediction.model_validate(record["prediction"])
        score = score_case(case, prediction, _page_texts(case, DATA))
        score_snapshots = []
        for index, expected in enumerate(case.expected_states):
            items = prediction.states[index] if index < len(prediction.states) else None
            outcomes = state_item_outcomes(items, expected)
            snapshot = score["snapshots"][index]
            fields = (
                "normalized_correct",
                "exact_value_correct",
                "wrong",
                "missing",
                "extra",
                "duplicate",
            )
            score_counts = tuple(snapshot[field] for field in fields)
            assert score_counts == expected_snapshots[index]
            helper_counts = (
                sum(row["outcome"] == "correct" for row in outcomes["items"]),
                sum(row["value_match"] in {"exact", "normalized"} for row in outcomes["items"]),
                sum(row["outcome"] == "incorrect" for row in outcomes["items"]),
                len(outcomes["missing_keys"]),
                sum(row["outcome"] == "extra" for row in outcomes["items"]),
                sum(row["outcome"] == "duplicate" for row in outcomes["items"]),
            )
            assert helper_counts == expected_snapshots[index]
            score_snapshots.append(score_counts)
        assert tuple(score_snapshots) == expected_snapshots
        issue_rows = issue_outcomes(case, prediction)
        issue_counts = (
            sum(row["outcome"] == "detected" for row in issue_rows),
            len(issue_rows),
        )
        assert issue_counts == expected_issues
        assert (
            score["issues"]["recall"].numerator,
            score["issues"]["recall"].denominator,
        ) == expected_issues

    artifact = run_extraction_mode(
        dataset,
        DATA / "dataset.json",
        strategies=("native_pdf", "parsed_document"),
        include_held_out=True,
    )
    documents = {
        (case.case_id, doc.document_id): (case, doc)
        for case in dataset.cases
        for doc in case.documents
    }
    for record in artifact["records"]:
        case_id, document_id = record["case_id"].split("--", 1)
        case, document = documents[(case_id, document_id)]
        if document.expected_extraction is None:
            continue
        outcomes = extraction_item_outcomes(document, case, record["prediction"])
        score = record["phase9_score"]
        assert (
            sum(row["outcome"] == "correct" for row in outcomes["predicted"])
            == score["precision"].numerator
        )
        assert (
            sum(row["outcome"] in {"correct", "incorrect"} for row in outcomes["predicted"])
            == score["identity_precision"].numerator
        )


def _case():
    return load_sequence_dataset(DATA / "dataset.json").cases[0]


def test_null_metrics_and_abstention_are_not_assertions():
    case = _case()
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(
            tuple(PredictedItem(name=x.key, value=x.value, status="uncertain") for x in state)
            for state in case.expected_states
        ),
    )
    score = score_case(case, pred, {})
    assert score["final"]["normalized_correct"] == 0
    assert score["final"]["uncertain_items"] == len(case.expected_states[-1])
    assert score["acceptance"]["far"] == Metric.of(0, 0)
    assert score["acceptance"]["coverage"].value == 0


def test_failed_execution_all_cases_and_completed_scored_views():
    case = _case()
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="failed",
        states=tuple(
            tuple(PredictedItem(name=x.key, value=x.value, status="stated") for x in state)
            for state in case.expected_states
        ),
    )
    score = score_case(case, pred, {})
    partial = score_case(case, pred.model_copy(update={"execution": "partial"}), {})
    groups = aggregate([score, partial], [case, case])
    group = next(
        iter(next(iter(next(iter(next(iter(groups.values())).values())).values())).values())
    )
    assert group["scored"]["case_count"] == 0
    assert group["all_cases"]["case_count"] == 2
    recall = group["all_cases"]["metrics"]["final.recall"]["micro"]
    assert recall == Metric.of(0, 2 * len(case.expected_states[-1]))
    precision = group["all_cases"]["metrics"]["final.precision"]["micro"]
    assert precision == Metric.of(0, 2 * len(case.expected_states[-1]))
    assert group["all_cases"]["execution_coverage"] == Metric.of(0, 2)


def test_absent_failed_outputs_keep_expected_denominators_and_undefined_prediction_rates():
    case = next(
        c
        for c in load_sequence_dataset(DATA / "dataset.json").cases
        if c.case_id == "duplicate-notice"
    )
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="failed",
        states=tuple(None for _ in case.documents),
    )
    score = score_case(case, prediction, {})
    group = aggregate([score], [case])["llm_only_baseline"]["baseline_unassisted"][case.cohort][
        case.split
    ]["all_cases"]
    metrics = {name: values["micro"] for name, values in group["metrics"].items()}
    for index, expected in enumerate(case.expected_states):
        assert metrics[f"snapshots.{index}.recall"] == Metric.of(0, len(expected))
    assert metrics["acceptance.coverage"] == Metric.of(0, len(case.expected_states[-1]))
    for index in range(1, len(case.expected_states)):
        assert metrics[f"preservation.{index - 1}.metric"] == Metric.of(
            0, len(derive_unaffected_keys(case, index))
        )
    assert metrics["operations.recall"] == Metric.of(0, len(case.expected_operations))
    assert metrics["issues.recall"] == Metric.of(0, len(case.expected_issues))
    for name in (
        "acceptance.precision",
        "acceptance.far",
        "operations.precision",
        "issues.flag_false_discovery_proportion",
        "evidence.availability",
        "evidence.reference_validity",
        "evidence.source_match",
        "evidence.source_supported",
    ):
        assert metrics[name].value is None


def test_macro_excludes_undefined_case_and_reports_contributors():
    case = _case()
    empty = case.model_copy(
        update={"case_id": "empty", "expected_states": tuple(() for _ in case.documents)}
    )
    scores = []
    for current in (case, empty):
        pred = MethodCasePrediction(
            case_id=current.case_id,
            method="llm_only_baseline",
            condition="baseline_unassisted",
            execution="completed",
            states=tuple(() for _ in current.documents),
        )
        scores.append(score_case(current, pred, {}))
    group = next(iter(aggregate(scores, [case, empty]).values()))
    while "scored" not in group:
        group = next(iter(group.values()))
    metrics = group["scored"]["metrics"]
    recall = metrics["final.recall"]["macro"]
    assert recall["value"] == 0
    assert recall["contributing_case_count"] == 1


def test_aggregate_handles_per_document_metrics_across_different_sequence_lengths():
    cases = load_sequence_dataset(DATA / "dataset.json").cases
    pair = next(
        (short, long)
        for short in cases
        for long in cases
        if short.cohort == long.cohort
        and short.split == long.split
        and len(short.documents) < len(long.documents)
        and long.expected_states[len(short.documents)]
    )
    short, long = pair
    scores = []
    for case in pair:
        prediction = MethodCasePrediction(
            case_id=case.case_id,
            method="llm_only_baseline",
            condition="baseline_unassisted",
            execution="completed",
            states=tuple(
                tuple(
                    PredictedItem(name=item.key, value=item.value, status="stated")
                    for item in state
                )
                for state in case.expected_states
            ),
        )
        scores.append(score_case(case, prediction, {}))
    group = aggregate(scores, list(pair))["llm_only_baseline"]["baseline_unassisted"][long.cohort][
        long.split
    ]["scored"]
    metric = group["metrics"][f"snapshots.{len(short.documents)}.recall"]
    extra_state_count = len(long.expected_states[len(short.documents)])
    assert metric["macro"]["contributing_case_count"] == 1
    assert metric["micro"] == Metric.of(extra_state_count, extra_state_count)


def test_alias_duplicate_and_uncertain_handling():
    case = _case()
    expected = case.expected_states[0][0]
    items = (
        PredictedItem(
            name=expected.aliases[0] if expected.aliases else expected.key,
            value=expected.value,
            status="stated",
        ),
        PredictedItem(name=expected.key, value="wrong", status="stated"),
        PredictedItem(name=expected.key, value=expected.value, status="uncertain"),
    )
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=(items, *[tuple() for _ in case.documents[1:]]),
    )
    score = score_case(case, pred, {})
    assert score["snapshots"][0]["normalized_correct"] == 1
    assert score["snapshots"][0]["duplicate"] == 1
    assert score["snapshots"][0]["uncertain_items"] == 1


def test_preservation_uses_normalized_alias_and_excludes_targeted_key():
    case = _case()
    unaffected_keys = derive_unaffected_keys(case, 1)
    key = next(iter(unaffected_keys))
    expected_states = [list(state) for state in case.expected_states]
    modified_expected = []
    modified_prediction = []
    for item in expected_states[1]:
        if item.key == key:
            item = item.model_copy(update={"aliases": ("Alternate " + item.key + "!",)})
        modified_expected.append(item)
        name = "alternate " + item.key if item.key == key else item.key
        modified_prediction.append(PredictedItem(name=name, value=item.value, status="stated"))
    expected_states[1] = modified_expected
    case = case.model_copy(update={"expected_states": tuple(tuple(x) for x in expected_states)})
    states = [
        tuple(PredictedItem(name=x.key, value=x.value, status="stated") for x in state)
        for state in case.expected_states
    ]
    states[1] = tuple(modified_prediction)
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(states),
    )
    score = score_case(case, pred, {})
    assert score["preservation"][0] == {
        "produced": True,
        "metric": Metric.of(len(unaffected_keys), len(unaffected_keys)),
    }
    no_snapshot = pred.model_copy(update={"states": (pred.states[0], None)})
    missing = score_case(case, no_snapshot, {})["preservation"][0]
    assert missing["produced"] is False
    assert missing["metric"].numerator == 0


def test_invalid_zero_page_is_not_valid_or_source_matched():
    case = _case()
    item = case.expected_states[-1][0]
    pred_item = PredictedItem(
        name=item.key,
        value=item.value,
        status="stated",
        evidence=(
            PredictedEvidence(
                document_id=case.documents[-1].document_id, page_number=0, quote="exact quote"
            ),
            PredictedEvidence(
                document_id=case.documents[-1].document_id, page_number=1, quote=None
            ),
        ),
    )
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(
            (pred_item,) if i == len(case.documents) - 1 else () for i in range(len(case.documents))
        ),
    )
    evidence = score_case(case, pred, {case.documents[-1].document_id: ["exact quote"]})["evidence"]
    assert evidence["reference_validity"] == Metric.of(1, 2)
    assert evidence["source_match"] == Metric.of(0, 2)


def test_issue_flags_match_one_to_one_and_operations_count_silent_resolution():
    cases = load_sequence_dataset(DATA / "dataset.json").cases
    case = next(c for c in cases if len(c.expected_issues) == 1)
    issue = case.expected_issues[0]
    names = issue.keys[:1]
    flags = tuple(
        PredictedFlag(
            document_id=issue.document_id,
            kind="ambiguity",
            names=names,
            origin="test",
        )
        for _ in range(2)
    )
    op = PredictedOperation(
        document_id=issue.document_id,
        intent="update",
        name=names[0],
        value=next(
            item.value
            for item in case.expected_states[
                case.documents.index(
                    next(d for d in case.documents if d.document_id == issue.document_id)
                )
                - 1
            ]
            if item.key == names[0]
        ),
    )
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(None for _ in case.documents),
        flags=flags,
        operations=(op,),
    )
    issues = score_case(case, pred, {})["issues"]
    assert issues["recall"] == Metric.of(1, len(case.expected_issues))
    assert issues["silent_resolution_rate"] == Metric.of(0, len(case.expected_issues))
    assert issues["flag_false_discovery_proportion"] == Metric.of(1, 2)
    conflicting = pred.model_copy(
        update={"operations": (op.model_copy(update={"value": "conflicting value"}),)}
    )
    conflict_issues = score_case(case, conflicting, {})["issues"]
    assert conflict_issues["recall"].numerator == 0
    assert conflict_issues["silent_resolution_rate"] == Metric.of(1, len(case.expected_issues))

    issue_document_index = next(
        i for i, document in enumerate(case.documents) if document.document_id == issue.document_id
    )
    issue_key = issue.keys[0]
    conflicting_states = [
        [PredictedItem(name=item.key, value=item.value, status="stated") for item in state]
        for state in case.expected_states
    ]
    target = next(
        item for item in conflicting_states[issue_document_index] if item.name == issue_key
    )
    target_index = conflicting_states[issue_document_index].index(target)
    conflicting_states[issue_document_index][target_index] = target.model_copy(
        update={"value": "conflicting state value"}
    )
    state_conflict = pred.model_copy(
        update={"states": tuple(tuple(state) for state in conflicting_states), "operations": ()}
    )
    state_conflict_issues = score_case(case, state_conflict, {})["issues"]
    assert state_conflict_issues["recall"] == Metric.of(0, len(case.expected_issues))
    assert state_conflict_issues["silent_resolution_rate"] == Metric.of(
        1, len(case.expected_issues)
    )
    assert state_conflict_issues["flag_false_discovery_proportion"] == Metric.of(2, 2)


def test_cohorts_remain_separate_and_baseline_diagnostics_are_explicit():
    case = _case()
    other = case.model_copy(update={"case_id": "real", "cohort": "real_world"})
    scores = []
    for current in (case, other):
        pred = MethodCasePrediction(
            case_id=current.case_id,
            method="llm_only_baseline",
            condition="baseline_unassisted",
            execution="completed",
            states=tuple(() for _ in current.documents),
        )
        score = score_case(current, pred, {})
        assert score["candidate_diagnostics"] == "not_applicable"
        scores.append(score)
    grouped = aggregate(scores, [case, other])["llm_only_baseline"]["baseline_unassisted"]
    assert set(grouped) == {"synthetic_regression", "real_world"}


def test_amendment_add_candidate_is_checked_against_expected_operation():
    case = next(
        c
        for c in load_sequence_dataset(DATA / "dataset.json").cases
        if c.case_id == "equipment-add-remove"
    )
    operation = next(op for op in case.expected_operations if op.intent == "add")
    candidate = CandidateDiagnostic(
        document_id=operation.document_id,
        collection="requirement",
        name=operation.key,
        target_name=operation.key,
        value=operation.value,
        intent=operation.intent,
        routing="eligible_for_human_decision",
        decision="accepted",
    )
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="tenderdiff",
        condition="tenderdiff_policy_reviewer",
        execution="completed",
        states=tuple(None for _ in case.documents),
        candidates=(candidate,),
    )
    diagnostics = score_case(case, pred, {})["candidate_diagnostics"]
    assert diagnostics["false_positive_acceptance"] == Metric.of(0, 0)
    assert diagnostics["unnecessary_deferral"] == Metric.of(0, 1)
    deferred = pred.model_copy(
        update={"candidates": (candidate.model_copy(update={"decision": "deferred"}),)}
    )
    diagnostics = score_case(case, deferred, {})["candidate_diagnostics"]
    assert diagnostics["unnecessary_deferral"] == Metric.of(1, 1)
    wrong_intent = candidate.model_copy(update={"intent": "update"})
    diagnostics = score_case(case, pred.model_copy(update={"candidates": (wrong_intent,)}), {})[
        "candidate_diagnostics"
    ]
    assert diagnostics["false_positive_acceptance"] == Metric.of(1, 1)


def test_original_candidate_diagnostics_align_by_name_with_hand_computed_rates():
    case = _case()
    expected, incorrect = case.expected_states[0][:2]
    candidates = (
        CandidateDiagnostic(
            document_id=case.documents[0].document_id,
            collection="requirement",
            name=expected.key,
            value=expected.value,
            routing="eligible_for_human_decision",
            decision="accepted",
        ),
        CandidateDiagnostic(
            document_id=case.documents[0].document_id,
            collection="requirement",
            name=incorrect.key,
            value="wrong value",
            routing="eligible_for_human_decision",
            decision="accepted",
        ),
        CandidateDiagnostic(
            document_id=case.documents[0].document_id,
            collection="requirement",
            name=expected.key,
            value=expected.value,
            routing="review_required",
            decision="deferred",
        ),
        CandidateDiagnostic(
            document_id=case.documents[0].document_id,
            collection="requirement",
            name=incorrect.key,
            value="wrong value",
            routing="review_required",
            decision="deferred",
        ),
    )
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="tenderdiff",
        condition="tenderdiff_policy_reviewer",
        execution="completed",
        states=tuple(None for _ in case.documents),
        candidates=candidates,
    )
    diagnostics = score_case(case, prediction, {})["candidate_diagnostics"]
    assert diagnostics["false_positive_acceptance"] == Metric.of(1, 2)
    assert diagnostics["unnecessary_deferral"] == Metric.of(1, 2)
    assert diagnostics["review_burden"] == Metric.of(2, 4)


def test_operation_mismatch_and_json_ready_metrics():
    case = _case()
    expected = case.expected_operations[0]
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(None for _ in case.documents),
        operations=(
            PredictedOperation(
                document_id=expected.document_id, intent="add", name=expected.key, value="wrong"
            ),
        ),
    )
    score = score_case(case, pred, {})
    assert score["operations"]["incorrect_additions"] == 1
    assert score["operations"]["incorrect_modifications"] == 0
    assert score["operations"]["precision"] == Metric.of(0, 1)
    assert score["operations"]["correct"] == 0
    assert score["operations"]["recall"] == Metric.of(0, len(case.expected_operations))
    json.dumps(score)
    json.dumps(aggregate([score], [case]))


def test_operations_match_repeated_occurrences_and_prior_state_aliases():
    case = _case()
    expected = case.expected_operations[0]
    key = expected.key
    before = list(case.expected_states[0])
    for index, item in enumerate(before):
        if item.key == key:
            before[index] = item.model_copy(update={"aliases": ("Prior " + key,)})
    case = case.model_copy(
        update={
            "expected_states": (tuple(before), *case.expected_states[1:]),
            "expected_operations": (expected, expected.model_copy()),
        }
    )
    operation = PredictedOperation(
        document_id=expected.document_id,
        intent=expected.intent,
        name="prior " + key,
        value=expected.value,
    )
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(None for _ in case.documents),
        operations=(operation, operation),
    )
    scored = score_case(case, prediction, {})["operations"]
    assert scored["correct"] == 2
    assert scored["precision"] == Metric.of(2, 2)
    assert scored["recall"] == Metric.of(2, 2)


def test_failure_origin_ignores_unrelated_candidates_and_operations():
    case = _case()
    expected = case.expected_operations[0]
    mentioned_key = case.expected_states[0][0].key
    case = case.model_copy(
        update={"out_of_scope": ({"description": f"This note mentions {mentioned_key}."},)}
    )
    pred = MethodCasePrediction(
        case_id=case.case_id,
        method="tenderdiff",
        condition="tenderdiff_policy_reviewer",
        execution="completed",
        states=tuple(None for _ in case.documents),
        operations=(
            PredictedOperation(
                document_id=expected.document_id,
                intent=expected.intent,
                name=expected.key,
                value=expected.value,
            ),
        ),
        candidates=(
            CandidateDiagnostic(
                document_id=case.documents[0].document_id,
                collection="requirement",
                name="Unrelated item",
                target_name="Unrelated item",
                value="anything",
                intent="add",
                routing="review_required",
                decision="deferred",
            ),
            CandidateDiagnostic(
                document_id=expected.document_id,
                collection="requirement",
                name=mentioned_key,
                target_name=mentioned_key,
                value=case.expected_states[0][0].value,
                intent="update",
                routing="review_required",
                decision="deferred",
            ),
        ),
    )
    origins = score_case(case, pred, {})["failure_origins"]
    assert origins["extraction"] > 0
    assert "review_policy" not in origins
    assert "unsupported_language" not in origins


def test_correct_deferred_original_candidate_attributes_missing_state_key_to_review_policy():
    case = _case()
    expected = case.expected_states[0][0]
    states = [
        [PredictedItem(name=item.key, value=item.value, status="stated") for item in state]
        for state in case.expected_states
    ]
    states[0] = [item for item in states[0] if item.name != expected.key]
    candidate = CandidateDiagnostic(
        document_id=case.documents[0].document_id,
        collection="requirement",
        name=expected.key,
        value=expected.value,
        routing="review_required",
        decision="deferred",
    )
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="tenderdiff",
        condition="tenderdiff_policy_reviewer",
        execution="completed",
        states=tuple(tuple(state) for state in states),
        candidates=(candidate,),
    )
    score = score_case(case, prediction, {})
    assert score["candidate_diagnostics"]["unnecessary_deferral"] == Metric.of(1, 1)
    assert score["failure_origins"] == {"review_policy": 1}


def test_correct_deferred_proposal_uses_target_name_for_review_policy_origin():
    case = _case()
    operation = case.expected_operations[0]
    document_index = next(d.order for d in case.documents if d.document_id == operation.document_id)
    states = [
        [PredictedItem(name=item.key, value=item.value, status="stated") for item in state]
        for state in case.expected_states
    ]
    states[document_index] = [item for item in states[document_index] if item.name != operation.key]
    candidate = CandidateDiagnostic(
        document_id=operation.document_id,
        collection="requirement",
        name="Proposal display label",
        target_name=operation.key,
        value=operation.value,
        intent=operation.intent,
        routing="review_required",
        decision="deferred",
    )
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="tenderdiff",
        condition="tenderdiff_policy_reviewer",
        execution="completed",
        states=tuple(tuple(state) for state in states),
        candidates=(candidate,),
    )
    score = score_case(case, prediction, {})
    assert score["candidate_diagnostics"]["unnecessary_deferral"] == Metric.of(1, 1)
    assert score["failure_origins"] == {"review_policy": 1}


def test_extraction_null_f1_and_quote_less_evidence_denominator():
    case = _case()
    document = case.documents[0]
    empty = score_extraction(document, case, None, {document.document_id: ["text", "more"]})
    assert empty["precision"].value is None
    assert empty["recall"].value == 0
    assert empty["f1"] is None


def test_extraction_headline_requires_status_and_normalized_value():
    case = _case()
    source_document = case.documents[0]
    expected_raw = json.loads(json.dumps(source_document.expected_extraction))
    field = next(name for name in ("metadata", "requirements") if expected_raw.get(name))
    expected_item = expected_raw[field][0]
    document = source_document.model_copy(
        update={
            "expected_extraction": {
                "document_kind": expected_raw["document_kind"],
                field: [expected_item],
            }
        }
    )
    wrong_value = json.loads(json.dumps(document.expected_extraction))
    wrong_value[field][0]["extracted_value"] = "incorrect"
    wrong_value_score = score_extraction(document, case, wrong_value, {})
    assert wrong_value_score["precision"] == Metric.of(0, 1)
    assert wrong_value_score["recall"] == Metric.of(0, 1)
    assert wrong_value_score["identity_precision"] == Metric.of(1, 1)

    expected_display_value = json.loads(json.dumps(document.expected_extraction))
    expected_display_value[field][0]["extracted_value"] = "Example Value"
    normalized_document = document.model_copy(
        update={"expected_extraction": expected_display_value}
    )
    normalized_value = json.loads(json.dumps(expected_display_value))
    normalized_value[field][0]["extracted_value"] = "example value"
    normalized_score = score_extraction(normalized_document, case, normalized_value, {})
    assert normalized_score["precision"] == Metric.of(1, 1)
    assert normalized_score["recall"] == Metric.of(1, 1)
    assert normalized_score["exact_value_correct"] == Metric.of(0, 1)
    assert normalized_score["normalized_value_correct"] == Metric.of(1, 1)

    wrong_status = json.loads(json.dumps(document.expected_extraction))
    wrong_status[field][0]["status"] = "ambiguous"
    wrong_status[field][0]["extracted_value"] = None
    status_score = score_extraction(document, case, wrong_status, {})
    assert status_score["precision"] == Metric.of(0, 1)
    assert status_score["identity_precision"] == Metric.of(1, 1)

    expected_uncertain = json.loads(json.dumps(document.expected_extraction))
    expected_uncertain[field][0]["status"] = "ambiguous"
    expected_uncertain[field][0]["extracted_value"] = None
    expected_uncertain[field][0]["issue"] = "Unclear value"
    uncertain_doc = document.model_copy(update={"expected_extraction": expected_uncertain})
    reversed_status = json.loads(json.dumps(expected_uncertain))
    reversed_status[field][0]["status"] = "extracted"
    reversed_status[field][0]["extracted_value"] = "asserted value"
    reversed_status[field][0]["issue"] = None
    reverse_score = score_extraction(uncertain_doc, case, reversed_status, {})
    assert reverse_score["precision"] == Metric.of(0, 1)
    assert reverse_score["identity_precision"] == Metric.of(1, 1)


def test_extraction_support_and_reference_validity_use_page_count():
    case = _case()
    source_document = case.documents[0]
    expected_raw = json.loads(json.dumps(source_document.expected_extraction))
    field = next(name for name in ("metadata", "requirements") if expected_raw.get(name))
    candidate = expected_raw[field][0]
    candidate["evidence"] = []
    document = source_document.model_copy(
        update={
            "expected_extraction": {
                "document_kind": expected_raw["document_kind"],
                field: [candidate],
            }
        }
    )
    unsupported = score_extraction(document, case, document.expected_extraction, {})
    assert unsupported["unsupported_claim_rate"] == Metric.of(1, 1)
    assert unsupported["extra_candidates"] == 0

    supported = json.loads(json.dumps(document.expected_extraction))
    supported[field][0]["evidence"] = [{"page_number": 1, "quote": "supported quote"}]
    supported_score = score_extraction(
        document, case, supported, {document.document_id: ["supported quote"]}
    )
    assert supported_score["unsupported_claim_rate"] == Metric.of(0, 1)

    out_of_range = json.loads(json.dumps(document.expected_extraction))
    out_of_range[field][0]["evidence"] = [
        {"page_number": document.page_count + 1, "quote": "absent"}
    ]
    invalid = score_extraction(document, case, out_of_range, {})
    assert invalid["evidence_reference_validity"] == Metric.of(0, 1)
    assert invalid["evidence_source_match"] == Metric.of(0, 1)

    no_page_text = json.loads(json.dumps(document.expected_extraction))
    no_page_text[field][0]["evidence"] = [{"page_number": 1, "quote": "absent"}]
    missing_text = score_extraction(document, case, no_page_text, {})
    assert missing_text["evidence_reference_validity"] == Metric.of(1, 1)
    assert missing_text["evidence_source_match"] == Metric.of(0, 1)


def test_dataset_scripted_extractions_score_without_error():
    dataset = load_sequence_dataset(DATA / "dataset.json")
    scripted = json.loads((DATA / "scripted-predictions" / "extraction.json").read_text())
    for case in dataset.cases:
        for document in case.documents:
            if document.expected_extraction is None:
                continue
            path = DATA / document.source_path
            if path.suffix == ".pdf":
                with pdfplumber.open(path) as pdf:
                    source = [page.extract_text() or "" for page in pdf.pages]
            else:
                source = path.read_text().split("\f")
            actual = scripted[case.case_id][document.document_id]
            score = score_extraction(document, case, actual, {document.document_id: source})
            assert score["precision"].denominator >= 0
