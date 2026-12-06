"""Pure deterministic scoring for sequence and extraction evaluations."""

from collections import Counter, defaultdict
from statistics import mean
from typing import Any

from app.evaluation.datasets import (
    SequenceCase,
    SequenceDocument,
    derive_unaffected_keys,
    normalize_alias,
)
from app.evaluation.predictions import MethodCasePrediction, PredictedItem

SCORING_VERSION = "reliability-scoring-v1"


class Metric(dict):
    def __init__(self, numerator: int, denominator: int, value: float | None):
        super().__init__(numerator=numerator, denominator=denominator, value=value)

    @property
    def numerator(self) -> int:
        return self["numerator"]

    @property
    def denominator(self) -> int:
        return self["denominator"]

    @property
    def value(self) -> float | None:
        return self["value"]

    @classmethod
    def of(cls, n: int, d: int) -> "Metric":
        return cls(n, d, n / d if d else None)


def _value(value: str | None) -> str | None:
    return normalize_alias(value) if value is not None else None


def _alignment(items: tuple[PredictedItem, ...], expected: tuple):
    used: set[str] = set()
    aligned: list[tuple[PredictedItem, Any] | tuple[PredictedItem, None, str]] = []
    for item in items:
        if item.status != "stated":
            continue
        norm = normalize_alias(item.name)
        all_matches = [
            e for e in expected if norm in {normalize_alias(x) for x in (e.key, *e.aliases)}
        ]
        found = next((e for e in all_matches if e.key not in used), None)
        if found:
            used.add(found.key)
            aligned.append((item, found))
        elif all_matches:
            aligned.append((item, None, "duplicate"))
        else:
            aligned.append((item, None, "extra"))
    return aligned


def _snapshot(items: tuple[PredictedItem, ...] | None, expected: tuple) -> dict:
    uncertain = sum(i.status == "uncertain" for i in items or ())
    if items is None:
        return {
            "produced": False,
            "normalized_correct": 0,
            "exact_value_correct": 0,
            "wrong": 0,
            "missing": len(expected),
            "extra": 0,
            "duplicate": 0,
            "precision": Metric.of(0, 0),
            "recall": Metric.of(0, len(expected)),
            "exact_snapshot": None,
            "uncertain_items": uncertain,
            "missing_keys": [item.key for item in expected],
            "wrong_keys": [],
            "extra_names": [],
        }
    aligned = _alignment(items, expected)
    correct = exact = wrong = extra = duplicate = 0
    matched: set[str] = set()
    wrong_keys = []
    extra_names = []
    for row in aligned:
        item, exp = row[:2]
        if exp is None:
            if row[2] == "duplicate":
                duplicate += 1
            else:
                extra += 1
            extra_names.append(item.name)
            continue
        matched.add(exp.key)
        if _value(item.value) in {_value(exp.value), *(_value(v) for v in exp.value_aliases)}:
            correct += 1
            if _value(item.value) == _value(exp.value):
                exact += 1
        else:
            wrong += 1
            wrong_keys.append(exp.key)
    missing = len(expected) - len(matched)
    asserted = sum(i.status == "stated" for i in items)
    return {
        "produced": True,
        "normalized_correct": correct,
        "exact_value_correct": exact,
        "wrong": wrong,
        "missing": missing,
        "extra": extra,
        "duplicate": duplicate,
        "precision": Metric.of(correct, asserted),
        "recall": Metric.of(correct, len(expected)),
        "exact_snapshot": not (wrong or missing or extra or duplicate),
        "uncertain_items": uncertain,
        "missing_keys": [item.key for item in expected if item.key not in matched],
        "wrong_keys": wrong_keys,
        "extra_names": extra_names,
    }


def score_case(
    case: SequenceCase, prediction: MethodCasePrediction, page_texts: dict[str, list[str]]
) -> dict:
    snapshots = []
    for i, exp in enumerate(case.expected_states):
        items = prediction.states[i] if i < len(prediction.states) else None
        snapshots.append(_snapshot(items, exp))
    final_items = prediction.states[-1] if prediction.states else None
    final = snapshots[-1] if snapshots else _snapshot(None, ())
    operations_expected = list(case.expected_operations)
    op_counts = {
        "correct": 0,
        "incorrect_additions": 0,
        "incorrect_modifications": 0,
        "incorrect_removals": 0,
    }
    claimed: set[int] = set()
    for op in prediction.operations:
        document = next((d for d in case.documents if d.document_id == op.document_id), None)
        matching = []
        if document is not None:
            before = case.expected_states[document.order - 1] if document.order else ()
            after = case.expected_states[document.order]
            for expected_index, expected_op in enumerate(operations_expected):
                if expected_op.document_id != op.document_id:
                    continue
                target_state = after if expected_op.intent == "add" else before
                aliases = {
                    normalize_alias(alias)
                    for item in target_state
                    if item.key == expected_op.key
                    for alias in (item.key, *item.aliases)
                }
                if normalize_alias(op.name) in aliases:
                    value_aliases = {
                        _value(alias)
                        for item in after
                        if item.key == expected_op.key
                        for alias in item.value_aliases
                    }
                    value_matches = expected_op.intent == "remove" or _value(op.value) in {
                        _value(expected_op.value),
                        *value_aliases,
                    }
                    matching.append(
                        (
                            expected_index,
                            expected_op,
                            expected_op.intent == op.intent and value_matches,
                        )
                    )
        match = next(
            (
                (expected_index, expected_op)
                for expected_index, expected_op, correct in matching
                if correct and expected_index not in claimed
            ),
            None,
        )
        if match:
            claimed.add(match[0])
            op_counts["correct"] += 1
        else:
            label = {
                "add": "incorrect_additions",
                "update": "incorrect_modifications",
                "remove": "incorrect_removals",
            }[op.intent]
            op_counts[label] += 1
    op_counts["precision"] = Metric.of(op_counts["correct"], len(prediction.operations))
    op_counts["recall"] = Metric.of(op_counts["correct"], len(operations_expected))

    preservation = []
    for i in range(1, len(case.expected_states)):
        unaffected = derive_unaffected_keys(case, i)
        items = prediction.states[i] if i < len(prediction.states) else None
        aligned = _alignment(items or (), case.expected_states[i])
        correct_keys = {
            exp.key
            for item, exp, *_ in aligned
            if exp is not None
            and _value(item.value) in {_value(exp.value), *(_value(v) for v in exp.value_aliases)}
        }
        n = len(unaffected & correct_keys)
        preservation.append(
            {"produced": items is not None, "metric": Metric.of(n, len(unaffected))}
        )

    accepted = sum(
        s["normalized_correct"] + s["wrong"] + s["extra"] + s["duplicate"] for s in [final]
    )
    expected_final = len(case.expected_states[-1]) if case.expected_states else 0
    acceptance = {
        "precision": Metric.of(final["normalized_correct"], accepted),
        "far": Metric.of(accepted - final["normalized_correct"], accepted),
        "coverage": Metric.of(final["normalized_correct"], expected_final),
    }
    pooled_accepted = sum(
        s["normalized_correct"] + s["wrong"] + s["extra"] + s["duplicate"] for s in snapshots
    )
    pooled_correct = sum(s["normalized_correct"] for s in snapshots)
    acceptance["pooled_precision"] = Metric.of(pooled_correct, pooled_accepted)

    diagnostics: Any = (
        "not_applicable"
        if prediction.method == "llm_only_baseline"
        else _candidate_diagnostics(case, prediction)
    )
    issues = _score_issues(case, prediction)
    evidence = _score_evidence(case, final_items, page_texts)
    origins = _failure_origins(case, prediction, snapshots, op_counts, diagnostics)
    return {
        "case_id": case.case_id,
        "method": prediction.method,
        "condition": prediction.condition,
        "execution": prediction.execution,
        "snapshots": snapshots,
        "intermediate": snapshots[:-1],
        "final": final,
        "preservation": preservation,
        "operations": op_counts,
        "acceptance": acceptance,
        "candidate_diagnostics": diagnostics,
        "issues": issues,
        "evidence": evidence,
        "failure_origins": origins,
    }


def _candidate_diagnostics(case, prediction):
    counts = Counter()
    correct = incorrect = accepted_bad = deferred_good = 0
    for c in prediction.candidates:
        idx = next((d.order for d in case.documents if d.document_id == c.document_id), -1)
        is_correct = _candidate_is_correct(case, idx, c)
        correct += is_correct
        incorrect += not is_correct
        accepted_bad += c.decision == "accepted" and not is_correct
        deferred_good += c.decision != "accepted" and is_correct
        counts[f"routing:{c.routing}"] += 1
        counts[f"decision:{c.decision}"] += 1
    return {
        "false_positive_acceptance": Metric.of(accepted_bad, incorrect),
        "unnecessary_deferral": Metric.of(deferred_good, correct),
        "review_burden": Metric.of(
            sum(c.decision != "accepted" for c in prediction.candidates), len(prediction.candidates)
        ),
        "counts": dict(counts),
    }


def _score_issues(case, prediction):
    flags = list(prediction.flags)
    for index, items in enumerate(prediction.states):
        for item in items or ():
            if item.status == "uncertain":
                document_id = (
                    case.documents[index].document_id if index < len(case.documents) else ""
                )
                flags.append(
                    type("Flag", (), {"document_id": document_id, "names": (item.name,)})()
                )
    claimed: set[int] = set()
    detected = silent = 0
    for issue in case.expected_issues:
        index = next((d.order for d in case.documents if d.document_id == issue.document_id), -1)
        prior_items = case.expected_states[index - 1] if index > 0 else ()
        prior_by_key = {item.key: item for item in prior_items}
        target = {
            normalize_alias(alias)
            for key in issue.keys
            for alias in (key, *prior_by_key.get(key, type("E", (), {"aliases": ()})()).aliases)
        }
        prior = (
            {
                normalize_alias(alias): item.value
                for item in prior_items
                for alias in (item.key, *item.aliases)
            }
            if index > 0
            else {}
        )
        current = prediction.states[index] if 0 <= index < len(prediction.states) else None
        changed = any(
            item.status == "stated"
            and normalize_alias(item.name) in target
            and normalize_alias(item.name) in prior
            and _value(item.value) != _value(prior[normalize_alias(item.name)])
            for item in current or ()
        )
        issue_ops = [
            op
            for op in prediction.operations
            if op.document_id == issue.document_id and normalize_alias(op.name) in target
        ]
        conflicting_op = any(
            op.intent == "remove"
            or normalize_alias(op.name) in prior
            and _value(op.value) != _value(prior[normalize_alias(op.name)])
            for op in issue_ops
        )
        silent += bool(target and (changed or conflicting_op))
        matched = next(
            (
                i
                for i, f in enumerate(flags)
                if i not in claimed
                and f.document_id == issue.document_id
                and (not target or any(normalize_alias(n) in target for n in f.names))
            ),
            None,
        )
        if matched is not None and not (changed or conflicting_op):
            claimed.add(matched)
            detected += 1
    return {
        "recall": Metric.of(detected, len(case.expected_issues)),
        "silent_resolution_rate": Metric.of(silent, len(case.expected_issues)),
        "flag_false_discovery_proportion": Metric.of(len(flags) - len(claimed), len(flags)),
    }


def _score_evidence(case, items, page_texts):
    asserted = [i for i in items or () if i.status == "stated"]
    refs = [(item, ev) for item in asserted for ev in item.evidence]
    docs = {d.document_id: d for d in case.documents}
    valid = [
        ev.document_id in docs
        and ev.page_number is not None
        and ev.page_number >= 1
        and ev.page_number <= docs[ev.document_id].page_count
        for _, ev in refs
    ]
    matched = [
        ok
        and ev.quote is not None
        and ev.page_number is not None
        and ev.page_number >= 1
        and ev.page_number <= len(page_texts.get(ev.document_id, []))
        and ev.quote in page_texts[ev.document_id][ev.page_number - 1]
        for (_, ev), ok in zip(refs, valid, strict=True)
    ]
    agreement = sum(
        any(
            (ev.document_id, ev.page_number)
            in {
                (x.document_id, x.page_number)
                for expected in (case.expected_states[-1] if case.expected_states else ())
                if normalize_alias(item.name)
                in {normalize_alias(alias) for alias in (expected.key, *expected.aliases)}
                for x in expected.evidence
            }
            for ev in item.evidence
        )
        for item in asserted
    )
    return {
        "availability": Metric.of(sum(bool(i.evidence) for i in asserted), len(asserted)),
        "reference_validity": Metric.of(sum(valid), len(refs)),
        "source_match": Metric.of(sum(matched), len(refs)),
        "source_supported": Metric.of(
            sum(
                any(matched[j] for j, (it, _) in enumerate(refs) if it is item) for item in asserted
            ),
            len(asserted),
        ),
        "annotation_agreement_location_proxy": Metric.of(agreement, len(asserted)),
        "unsupported_claim_rate": Metric.of(
            len(asserted)
            - sum(
                any(matched[j] for j, (it, _) in enumerate(refs) if it is item) for item in asserted
            ),
            len(asserted),
        ),
    }


def _failure_origins(case, prediction, snapshots, op_counts, diagnostics):
    origins = Counter()
    for index, snapshot in enumerate(snapshots):
        doc_id = case.documents[index].document_id
        errors = [(key, "key") for key in (*snapshot["wrong_keys"], *snapshot["missing_keys"])]
        errors.extend((name, "name") for name in snapshot["extra_names"])
        for name, kind in errors:
            if prediction.execution == "failed":
                origin = "execution"
            elif kind == "key" and _key_is_out_of_scope(case, name):
                origin = "unsupported_language"
            else:
                related_candidates = [
                    candidate
                    for candidate in prediction.candidates
                    if candidate.document_id == doc_id
                    and _candidate_matches_key(
                        case, index, _candidate_identity(index, candidate), name, kind
                    )
                ]
                related_ops = [
                    operation
                    for operation in prediction.operations
                    if operation.document_id == doc_id
                    and _candidate_matches_key(case, index, operation.name, name, kind)
                ]
                correct_deferred = any(
                    candidate.decision == "deferred"
                    and _candidate_is_correct(case, index, candidate)
                    for candidate in related_candidates
                )
                if correct_deferred:
                    origin = "review_policy"
                elif related_candidates or related_ops:
                    expected_ops = [
                        operation
                        for operation in case.expected_operations
                        if operation.document_id == doc_id and operation.key == name
                    ]
                    accepted_correct = any(
                        candidate.decision == "accepted"
                        and _candidate_is_correct(case, index, candidate)
                        for candidate in related_candidates
                    )
                    if expected_ops and accepted_correct and not related_ops:
                        origin = "reconciliation"
                    else:
                        origin = "undetermined"
                else:
                    origin = "extraction"
            origins[origin] += 1
    return dict(origins)


def _key_is_out_of_scope(case, key):
    target = normalize_alias(key)

    def values(value):
        if isinstance(value, dict):
            for child in value.values():
                yield from values(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from values(child)
        elif isinstance(value, str):
            yield value

    return any(normalize_alias(value) == target for value in values(case.out_of_scope))


def _candidate_matches_key(case, index, name, key, kind):
    if kind == "name":
        return normalize_alias(name) == normalize_alias(key)
    states = (case.expected_states[index], case.expected_states[index - 1] if index else ())
    return any(
        item.key == key
        and normalize_alias(name) in {normalize_alias(alias) for alias in (item.key, *item.aliases)}
        for state in states
        for item in state
    )


def _candidate_identity(index, candidate):
    return candidate.name if index == 0 else candidate.target_name or ""


def _candidate_is_correct(case, index, candidate):
    if index == 0:
        if candidate.intent is not None or candidate.target_name is not None:
            return False
        expected = case.expected_states[0]
        item = next(
            (
                item
                for item in expected
                if normalize_alias(_candidate_identity(index, candidate))
                in {normalize_alias(alias) for alias in (item.key, *item.aliases)}
            ),
            None,
        )
        return item is not None and _value(candidate.value) in {
            _value(item.value),
            *(_value(value) for value in item.value_aliases),
        }
    op = next(
        (
            op
            for op in case.expected_operations
            if op.document_id == candidate.document_id
            and candidate.intent == op.intent
            and _candidate_matches_key(
                case, index, _candidate_identity(index, candidate), op.key, "key"
            )
        ),
        None,
    )
    return op is not None and (
        op.intent == "remove"
        or _value(candidate.value)
        in {
            _value(op.value),
            *(
                _value(value)
                for item in case.expected_states[index]
                if item.key == op.key
                for value in item.value_aliases
            ),
        }
    )


def aggregate(case_scores: list[dict], cases: list[SequenceCase]) -> dict:
    case_by_id = {c.case_id: c for c in cases}
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for score in case_scores:
        case = case_by_id[score["case_id"]]
        groups[(score["method"], score["condition"], case.cohort, case.split)].append(score)
    result = {}
    for key, rows in groups.items():
        method, condition, cohort, split = key
        result.setdefault(method, {}).setdefault(condition, {}).setdefault(cohort, {})[split] = {}
        grouped = result[method][condition][cohort][split]
        for view in ("scored", "all_cases"):
            included = [r for r in rows if view == "all_cases" or r["execution"] == "completed"]
            paths = set().union(*(_metric_paths(row) for row in included)) if included else set()
            combined = {}
            for path in sorted(paths):
                metrics = []
                for row in included:
                    metric = _metric_at(row, path)
                    if metric is None:
                        continue
                    if view == "all_cases" and row["execution"] != "completed":
                        # Retain expected denominators; absent predictions keep zero denominators.
                        metric = Metric.of(0, metric.denominator)
                    metrics.append(metric)
                defined = [m.value for m in metrics if m.value is not None]
                n = sum(m.numerator for m in metrics)
                d = sum(m.denominator for m in metrics)
                combined[".".join(path)] = {
                    "micro": Metric.of(n, d),
                    "macro": {
                        "value": mean(defined) if defined else None,
                        "contributing_case_count": len(defined),
                    },
                }
            grouped[view] = {
                "case_count": len(included),
                "execution_coverage": Metric.of(
                    sum(r["execution"] == "completed" for r in rows), len(rows)
                ),
                "metrics": combined,
            }
    return result


def _metric_paths(value: Any, prefix: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    if isinstance(value, Metric):
        return {prefix}
    if isinstance(value, dict):
        return (
            set().union(*(_metric_paths(child, (*prefix, key)) for key, child in value.items()))
            if value
            else set()
        )
    if isinstance(value, list):
        return (
            set().union(
                *(_metric_paths(child, (*prefix, str(index))) for index, child in enumerate(value))
            )
            if value
            else set()
        )
    return set()


def _metric_at(value: Any, path: tuple[str, ...]) -> Metric | None:
    for part in path:
        try:
            value = value[int(part)] if isinstance(value, list) else value[part]
        except (IndexError, KeyError):
            return None
    return value if isinstance(value, Metric) else None


def score_extraction(
    document: SequenceDocument, case: SequenceCase, predicted, page_texts: dict[str, list[str]]
) -> dict:
    """Score one production ExtractionOutput against the document's expected output."""
    expected_raw = document.expected_extraction or {}
    raw = predicted.model_dump(mode="json") if hasattr(predicted, "model_dump") else predicted or {}
    fields = ("metadata", "requirements", "instructions")
    expected = [(field, item) for field in fields for item in expected_raw.get(field, [])]
    actual = [(field, item) for field in fields for item in raw.get(field, [])]
    state = case.expected_states[document.order]
    keys = {
        normalize_alias(alias): item.key for item in state for alias in (item.key, *item.aliases)
    }

    def identity(collection, item):
        name = normalize_alias(item.get("name", ""))
        return collection, item.get("category"), keys.get(name, name)

    expected_ids = [identity(collection, item) for collection, item in expected]
    predicted_ids = [identity(collection, item) for collection, item in actual]
    remaining = Counter(expected_ids)
    matched_pairs = []
    duplicate = 0
    extra = 0
    for pair, item in zip(predicted_ids, actual, strict=True):
        if remaining[pair]:
            remaining[pair] -= 1
            expected_index = next(
                i
                for i, expected_pair in enumerate(expected_ids)
                if expected_pair == pair and i not in {x[0] for x in matched_pairs}
            )
            matched_pairs.append((expected_index, item))
        elif pair in expected_ids:
            duplicate += 1
        else:
            extra += 1
    matched = len(matched_pairs)
    identity_precision = Metric.of(matched, len(actual))
    identity_recall = Metric.of(matched, len(expected))
    correct = 0
    value_pairs = []
    for expected_index, (_, predicted_item) in matched_pairs:
        expected_item = expected[expected_index][1]
        same_status = predicted_item.get("status") == expected_item.get("status")
        if same_status and (
            expected_item.get("status") != "extracted"
            or _value(predicted_item.get("extracted_value"))
            == _value(expected_item.get("extracted_value"))
        ):
            correct += 1
        if same_status and expected_item.get("status") == "extracted":
            value_pairs.append((expected_item, predicted_item))
    precision, recall = Metric.of(correct, len(actual)), Metric.of(correct, len(expected))
    f1 = (
        None
        if precision.value is None or recall.value is None
        else 2 * precision.value * recall.value / (precision.value + recall.value)
        if precision.value + recall.value
        else 0.0
    )
    exact_values = normalized_values = 0
    for expected_item, item in value_pairs:
        expected_value = expected_item.get("extracted_value")
        predicted_value = item.get("extracted_value")
        if predicted_value == expected_value:
            exact_values += 1
        if _value(predicted_value) == _value(expected_value):
            normalized_values += 1

    refs = [(item, evidence) for _, item in actual for evidence in item.get("evidence", [])]
    valid = [
        evidence.get("page_number") is not None
        and 1 <= evidence["page_number"] <= document.page_count
        for _, evidence in refs
    ]
    source_match = [
        ok
        and evidence.get("quote") is not None
        and evidence["page_number"] <= len(page_texts.get(document.document_id, []))
        and evidence["quote"]
        in page_texts.get(document.document_id, [])[evidence["page_number"] - 1]
        for (_, evidence), ok in zip(refs, valid, strict=True)
    ]
    expected_uncertain_ids = {
        expected_ids[i] for i, (_, item) in enumerate(expected) if item.get("status") != "extracted"
    }
    predicted_uncertain_ids = {
        predicted_ids[i] for i, (_, item) in enumerate(actual) if item.get("status") != "extracted"
    }
    matched_uncertain = len(expected_uncertain_ids & predicted_uncertain_ids)
    proposal_expected = expected_raw.get("proposals", [])
    proposal_actual = raw.get("proposals", [])
    prop_expected_ids = [
        (
            p.get("intent"),
            normalize_alias(p.get("target_description") or p.get("target_quote") or ""),
        )
        for p in proposal_expected
    ]
    prop_actual_ids = [
        (
            p.get("intent"),
            normalize_alias(p.get("target_description") or p.get("target_quote") or ""),
        )
        for p in proposal_actual
    ]
    remaining_proposals = Counter(prop_expected_ids)
    prop_matches = 0
    for proposal in prop_actual_ids:
        if remaining_proposals[proposal]:
            remaining_proposals[proposal] -= 1
            prop_matches += 1
    source_supported = {
        id(item): any(source_match[i] for i, (ref_item, _) in enumerate(refs) if ref_item is item)
        for _, item in actual
    }
    extracted_items = [item for _, item in actual if item.get("status") == "extracted"]
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "identity_precision": identity_precision,
        "identity_recall": identity_recall,
        "identity_f1": (
            None
            if identity_precision.value is None or identity_recall.value is None
            else 2
            * identity_precision.value
            * identity_recall.value
            / (identity_precision.value + identity_recall.value)
            if identity_precision.value + identity_recall.value
            else 0.0
        ),
        "exact_value_correct": Metric.of(exact_values, len(value_pairs)),
        "normalized_value_correct": Metric.of(normalized_values, len(value_pairs)),
        "missing": sum(remaining.values()),
        "extra": extra,
        "duplicate": duplicate,
        "evidence_reference_validity": Metric.of(sum(valid), len(refs)),
        "evidence_source_match": Metric.of(sum(source_match), len(refs)),
        "unsupported_claim_rate": Metric.of(
            sum(not source_supported[id(item)] for item in extracted_items), len(extracted_items)
        ),
        "annotation_agreement_location_proxy": Metric.of(
            sum(
                any(
                    (e.get("page_number"), e.get("quote"))
                    in {
                        (x.get("page_number"), x.get("quote"))
                        for x in expected[ei][1].get("evidence", [])
                    }
                    for e in item.get("evidence", [])
                )
                for ei, (_, item) in matched_pairs
            ),
            matched,
        ),
        "explicit_uncertainty": Metric.of(matched_uncertain, len(expected_uncertain_ids)),
        "extra_candidates": extra,
        "proposals": {
            "precision": Metric.of(prop_matches, len(proposal_actual)),
            "recall": Metric.of(prop_matches, len(proposal_expected)),
        },
    }
