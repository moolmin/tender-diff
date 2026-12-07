from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.api import analysis as analysis_api
from app.api import reconciliation as reconciliation_api
from app.api import router as document_api
from app.api import tenders as tenders_api
from app.documents.storage import LocalBlobStorage
from app.evaluation import end_to_end as end_to_end_api
from app.evaluation import tenderdiff_adapter
from app.evaluation.datasets import load_sequence_dataset
from app.evaluation.end_to_end import run_end_to_end
from app.evaluation.scoring import score_case
from app.evaluation.tenderdiff_adapter import (
    ScriptedExtractionProvider,
    run_tenderdiff_case,
    tenderdiff_outputs,
)
from app.verification import ACCEPTANCE_POLICY_VERSION

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration

DATASET_PATH = Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"


@pytest.mark.parametrize("case_id", ("deadline-shift", "unsupported-extra"))
@pytest.mark.parametrize("condition", ("tenderdiff_policy_reviewer", "tenderdiff_oracle_reviewer"))
def test_tenderdiff_adapter_uses_sandbox_api_and_captures_snapshots(
    case_id, condition, migrated_schema, tmp_path, monkeypatch
):
    dataset = load_sequence_dataset(DATASET_PATH)
    case = next(item for item in dataset.cases if item.case_id == case_id)
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    storage = LocalBlobStorage(tmp_path)

    def forbidden_default_factory():
        raise AssertionError("application session factory must not be used")

    for module in (document_api, reconciliation_api, tenders_api, analysis_api):
        monkeypatch.setattr(module, "get_session_factory", forbidden_default_factory)
        for name in ("_storage", "_default_storage"):
            if hasattr(module, name):
                monkeypatch.setattr(
                    module,
                    name,
                    lambda: (_ for _ in ()).throw(
                        AssertionError("application storage must not be used")
                    ),
                )

    provider = ScriptedExtractionProvider(tenderdiff_outputs(case, DATASET_PATH.parent))
    verification_collections = {}
    accepted_metadata_payloads = []
    original_response = tenderdiff_adapter._response

    def capture_decision_payload(client, record, method, path, **kwargs):
        response = original_response(client, record, method, path, **kwargs)
        if method == "post" and path.endswith("/verification-executions"):
            inputs = kwargs["json"]["inputs"]
            verification_collections[response["id"]] = inputs["candidate"]["collection"]
        elif method == "post" and path.endswith("/decisions"):
            execution_id = path.split("/")[-2]
            payload = kwargs["json"]
            if (
                verification_collections.get(execution_id) == "metadata"
                and payload["decision"] == "accept"
            ):
                accepted_metadata_payloads.append(payload)
        return response

    monkeypatch.setattr(tenderdiff_adapter, "_response", capture_decision_payload)
    prediction, artifact = run_tenderdiff_case(
        case,
        DATASET_PATH.parent,
        condition=condition,
        sandbox_factory=factory,
        sandbox_storage=storage,
        provider=provider,
        run_id=f"integration-{case_id}-{condition}",
        reviewer_inputs={"case": case} if condition == "tenderdiff_oracle_reviewer" else None,
    )
    assert artifact["status"] == "completed", artifact.get("failure_detail")
    assert not any(key.startswith("failure_") for key in artifact)
    assert any("source presence does not prove correctness" in note for note in artifact["notes"])
    assert any("policy-reviewer-v2 is simulated" in note for note in artifact["notes"])
    assert any(ACCEPTANCE_POLICY_VERSION in note for note in artifact["notes"])
    assert any(
        "accepts only supported_unique_evidence originals" in note for note in artifact["notes"]
    )
    assert any(
        "Amendment proposals remain outside semantic verification scope" in note
        for note in artifact["notes"]
    )
    assert not any(
        "Eligibility requires value-only evidence quotes" in note for note in artifact["notes"]
    )
    assert list(tmp_path.rglob("blobs/*/*/*"))
    assert artifact["history"] == artifact["snapshots"]
    history_responses = [
        entry["response"]
        for entry in artifact["responses"]
        if entry["method"] == "GET" and entry["path"].endswith("/history")
    ]
    assert history_responses[-1] == artifact["history"]
    assert artifact["state_snapshots"]
    if artifact["history"]:
        assert artifact["state_snapshots"][-1] == artifact["history"][-1]
    assert all(decision["condition"] == condition for decision in artifact["decisions"])
    assert all(decision["reviewer_version"] for decision in artifact["decisions"])
    if condition == "tenderdiff_oracle_reviewer":
        assert accepted_metadata_payloads
        assert all("metadata_approval" not in payload for payload in accepted_metadata_payloads)
    assert artifact["decision_histories"]
    assert any(artifact["decision_histories"].values())
    assert len(prediction.states) == len(case.documents)
    score_case(case, prediction, {document.document_id: [] for document in case.documents})


def test_oracle_applies_sequential_updates_through_application_services(migrated_schema, tmp_path):
    dataset = load_sequence_dataset(DATASET_PATH)
    case = next(item for item in dataset.cases if item.case_id == "price-revisions")
    outputs = tenderdiff_outputs(case, DATASET_PATH.parent)
    outputs = deepcopy(outputs)
    original = next(document for document in case.documents if document.kind == "original")
    candidate = next(
        item
        for item in outputs[original.sha256]["requirements"]
        if item["name"] == "Maximum contract value"
    )
    candidate["evidence"][0]["quote"] = "EUR 12,500.00"
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    results = {}
    for condition in ("tenderdiff_policy_reviewer", "tenderdiff_oracle_reviewer"):
        storage = LocalBlobStorage(tmp_path / condition)
        prediction, artifact = run_tenderdiff_case(
            case,
            DATASET_PATH.parent,
            condition=condition,
            sandbox_factory=factory,
            sandbox_storage=storage,
            provider=ScriptedExtractionProvider(outputs),
            run_id=f"sequential-{condition}",
            reviewer_inputs={"case": case} if condition == "tenderdiff_oracle_reviewer" else None,
        )
        assert artifact["status"] == "completed", artifact.get("failure_detail")
        results[condition] = (prediction, artifact)
    policy, _ = results["tenderdiff_policy_reviewer"]
    oracle, oracle_artifact = results["tenderdiff_oracle_reviewer"]

    def price_values(prediction):
        return [
            next(item.value for item in state if item.name == "Maximum contract value")
            for state in prediction.states
        ]

    assert price_values(oracle) == ["EUR 12,500.00", "EUR 14,000.00", "EUR 13,750.00"]
    assert price_values(policy) == ["EUR 12,500.00"] * 3
    assert [(op.document_id, op.intent, op.name, op.value) for op in oracle.operations] == [
        ("amendment-1", "update", "Maximum contract value", "EUR 14,000.00"),
        ("amendment-2", "update", "Maximum contract value", "EUR 13,750.00"),
    ]
    assert policy.operations == ()
    for prediction, _artifact in (
        results["tenderdiff_policy_reviewer"],
        results["tenderdiff_oracle_reviewer"],
    ):
        proposal_candidates = [candidate for candidate in prediction.candidates if candidate.intent]
        assert proposal_candidates
        assert all(candidate.routing == "rejected_for_policy" for candidate in proposal_candidates)
        assert all(candidate.resolution is not None for candidate in proposal_candidates)
    for prediction, artifact in (
        results["tenderdiff_oracle_reviewer"],
        results["tenderdiff_policy_reviewer"],
    ):
        original_candidate = next(
            c
            for c in prediction.candidates
            if c.document_id == "original" and c.name == "Maximum contract value"
        )
        assert original_candidate.routing == "eligible_for_human_decision"
        assert original_candidate.resolution is None
        assert set(original_candidate.verification) == {
            "resolution",
            "source_match",
            "semantic",
            "semantic_rule_id",
        }
        assert original_candidate.verification["resolution"] == "resolved"
        assert original_candidate.verification["source_match"] == "unique"
        assert original_candidate.verification["semantic"] == "supported"
        assert original_candidate.verification["semantic_rule_id"]
        assert original_candidate.decision == "accepted"
        expected_version = (
            "oracle-reviewer-v1"
            if prediction.condition == "tenderdiff_oracle_reviewer"
            else "policy-reviewer-v2"
        )
        assert all(d["reviewer_version"] == expected_version for d in artifact["decisions"])


def test_policy_conflicting_schedule_records_unresolved_target(migrated_schema, tmp_path):
    dataset = load_sequence_dataset(DATASET_PATH)
    case = next(item for item in dataset.cases if item.case_id == "conflicting-schedule")
    engine, _ = migrated_schema
    prediction, artifact = run_tenderdiff_case(
        case,
        DATASET_PATH.parent,
        condition="tenderdiff_policy_reviewer",
        sandbox_factory=sessionmaker(engine, class_=Session, expire_on_commit=False),
        sandbox_storage=LocalBlobStorage(tmp_path),
        provider=ScriptedExtractionProvider(tenderdiff_outputs(case, DATASET_PATH.parent)),
        run_id="unresolved-policy",
    )
    assert artifact["status"] == "completed"
    assert any(
        flag.kind == "unresolved_target" and flag.origin == "resolve" for flag in prediction.flags
    )
    unresolved = next(
        candidate
        for candidate in prediction.candidates
        if candidate.resolution and candidate.resolution.startswith("amendment_unresolved")
    )
    assert unresolved.routing == "rejected_for_policy"


def _s9_garbage_case_and_outputs(case):
    outputs = deepcopy(tenderdiff_outputs(case, DATASET_PATH.parent))
    if case.case_id == "price-revisions":
        original = next(document for document in case.documents if document.kind == "original")
        candidate = next(
            item
            for item in outputs[original.sha256]["requirements"]
            if item["name"] == "Maximum contract value"
        )
        candidate["evidence"][0]["quote"] = "EUR 12,500.00"
    garbage_docs = tuple(
        doc.model_copy(update={"expected_extraction": {"bad": True}}) for doc in case.documents
    )
    garbage_states = tuple(
        tuple(
            item.model_copy(
                update={
                    "key": "garbage",
                    "category": "garbage",
                    "aliases": ("garbage",),
                    "value": "garbage",
                    "value_aliases": ("garbage",),
                    "evidence": (),
                }
            )
            for item in state
        )
        for state in case.expected_states
    )
    garbage = case.model_copy(
        update={
            "documents": garbage_docs,
            "expected_states": garbage_states,
            "expected_operations": tuple(
                item.model_copy(
                    update={
                        "document_id": "garbage",
                        "intent": "add",
                        "key": "garbage",
                        "value": "garbage",
                    }
                )
                for item in case.expected_operations
            ),
            "expected_issues": tuple(
                item.model_copy(
                    update={
                        "document_id": "garbage",
                        "kind": "unsupported",
                        "keys": ("garbage",),
                        "description": "garbage",
                    }
                )
                for item in case.expected_issues
            ),
        }
    )
    return garbage, outputs


@pytest.mark.parametrize("case_id", ("deadline-shift", "price-revisions"))
def test_policy_is_independent_of_expected_outputs(case_id, migrated_schema, tmp_path):
    dataset = load_sequence_dataset(DATASET_PATH)
    case = next(item for item in dataset.cases if item.case_id == case_id)
    garbage, outputs = _s9_garbage_case_and_outputs(case)
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    runs = []
    for ix, selected in enumerate((case, garbage)):
        prediction, artifact = run_tenderdiff_case(
            selected,
            DATASET_PATH.parent,
            condition="tenderdiff_policy_reviewer",
            sandbox_factory=factory,
            sandbox_storage=LocalBlobStorage(tmp_path / str(ix)),
            provider=ScriptedExtractionProvider(outputs),
            run_id=f"blind-{ix}",
        )
        runs.append((prediction, artifact))

    def decisions(artifact):
        return [
            (d["decision"], d["rationale"], d["reviewer_version"]) for d in artifact["decisions"]
        ]

    assert decisions(runs[0][1]) == decisions(runs[1][1])
    assert runs[0][0] == runs[1][0]
    if case_id == "price-revisions":
        assert any(candidate.decision == "accepted" for candidate in runs[0][0].candidates)


def test_provider_failure_marks_unprocessed_snapshot_none(migrated_schema, tmp_path):
    dataset = load_sequence_dataset(DATASET_PATH)
    case = next(item for item in dataset.cases if item.case_id == "deadline-shift")
    first = case.documents[0]
    output = tenderdiff_outputs(case, DATASET_PATH.parent)[first.sha256]
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    prediction, artifact = run_tenderdiff_case(
        case,
        DATASET_PATH.parent,
        condition="tenderdiff_policy_reviewer",
        sandbox_factory=factory,
        sandbox_storage=LocalBlobStorage(tmp_path),
        provider=ScriptedExtractionProvider({first.sha256: output}),
        run_id="integration-provider-failure",
    )
    assert artifact["status"] in {"partial", "failed"}
    assert prediction.states[-1] is None
    score_case(case, prediction, {document.document_id: [] for document in case.documents})


def test_offline_end_to_end_runs_development_cases(migrated_schema, tmp_path, monkeypatch):
    dataset = load_sequence_dataset(DATASET_PATH)
    engine, _ = migrated_schema
    monkeypatch.setattr(
        end_to_end_api,
        "get_database_settings",
        lambda: SimpleNamespace(url="postgresql://app:unused@localhost:5432/different_app_db"),
    )
    artifact = run_end_to_end(
        dataset,
        DATASET_PATH,
        sandbox_url=engine.url.render_as_string(hide_password=False),
        sandbox_storage_root=tmp_path,
    )
    selected = [case for case in dataset.cases if case.split != "held_out"]
    assert all(row["prediction"]["execution"] == "completed" for row in artifact["records"]), [
        row["prediction"]
        for row in artifact["records"]
        if row["prediction"]["execution"] != "completed"
    ]
    assert len(artifact["records"]) == len(selected) * 3
    assert "aggregates" in artifact
    assert artifact["provider_kind"] == "scripted_fake"
    limitations = " ".join(artifact["limitations"])
    assert "normalized-scalar-equality-v1" in limitations
    assert "source_matched_text_requires_human_judgment" in limitations
    assert any(row["execution"].get("extraction_reused") for row in artifact["records"])
