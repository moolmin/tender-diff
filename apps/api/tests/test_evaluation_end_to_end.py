import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import router as document_api
from app.api.config import DocumentAPISettings
from app.documents.ingestion import DocumentIngestionStorageError
from app.evaluation import end_to_end as end_to_end_api
from app.evaluation.datasets import load_sequence_dataset
from app.evaluation.end_to_end import refuse_shared_database, run_end_to_end
from app.evaluation.predictions import MethodCasePrediction
from app.evaluation.reviewers import (
    POLICY_REVIEWER_VERSION,
    oracle_candidate,
    policy_original,
    policy_proposal,
)
from app.evaluation.tenderdiff_adapter import (
    ScriptedExtractionProvider,
    _response,
    canonicalize_operations,
    canonicalize_snapshots,
    canonicalize_state,
    run_tenderdiff_case,
    tenderdiff_outputs,
)
from app.extraction.instructions import PROMPT_VERSION, prompt_fingerprint
from app.extraction.provider import (
    ExtractionProviderError,
    ExtractionRequest,
    PdfExtractionInput,
)
from app.main import create_app

DATASET_PATH = Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"


def test_sandbox_guard_compares_host_port_and_database_only(monkeypatch):
    with pytest.raises(ValueError, match="evaluation_sandbox_matches_application_database"):
        refuse_shared_database(
            "postgresql://user:one@localhost:5432/tenderdiff",
            "postgresql+psycopg://other:two@127.0.0.1/tenderdiff",
        )
    refuse_shared_database(
        "postgresql://user:one@localhost:5432/tenderdiff_test",
        "postgresql+psycopg://other:two@127.0.0.1/tenderdiff",
    )
    dataset = load_sequence_dataset(DATASET_PATH)
    same_url = "sqlite:///same_database.db"
    monkeypatch.setattr(
        end_to_end_api,
        "get_database_settings",
        lambda: SimpleNamespace(url=same_url),
    )
    with pytest.raises(ValueError, match="evaluation_sandbox_matches_application_database"):
        run_end_to_end(dataset, DATASET_PATH, sandbox_url=same_url)


def test_live_run_records_provider_kinds_without_constructing_openai_clients(tmp_path, monkeypatch):
    dataset = load_sequence_dataset(DATASET_PATH)
    case = dataset.cases[0]
    dataset = dataset.model_copy(update={"cases": (case,)})

    class Provider:
        def __init__(self, provider_kind):
            self.provider_kind = provider_kind

    baseline_provider = Provider("custom-baseline")
    extraction_provider = Provider("custom-extraction")
    prediction_by_method = {
        "llm_only_baseline": MethodCasePrediction(
            case_id=case.case_id,
            method="llm_only_baseline",
            condition="baseline_unassisted",
            execution="completed",
            states=tuple(None for _ in case.documents),
        ),
        "tenderdiff": MethodCasePrediction(
            case_id=case.case_id,
            method="tenderdiff",
            condition="tenderdiff_policy_reviewer",
            execution="completed",
            states=tuple(None for _ in case.documents),
        ),
    }
    monkeypatch.setattr(
        end_to_end_api,
        "get_database_settings",
        lambda: SimpleNamespace(url="sqlite:///application.db"),
    )
    monkeypatch.setattr(
        end_to_end_api,
        "run_baseline_case",
        lambda *_args: (prediction_by_method["llm_only_baseline"], {}),
    )
    monkeypatch.setattr(end_to_end_api, "_page_texts", lambda *_args: {})
    monkeypatch.setattr(
        end_to_end_api,
        "score_case",
        lambda _case, prediction, _texts: {"execution": prediction.execution},
    )
    monkeypatch.setattr(end_to_end_api, "aggregate", lambda *_args: {})
    monkeypatch.setattr(
        end_to_end_api,
        "run_tenderdiff_case",
        lambda _case, _root, **_kwargs: (
            prediction_by_method["tenderdiff"],
            {"extraction_reused": False},
        ),
    )
    artifact = run_end_to_end(
        dataset,
        DATASET_PATH,
        live=True,
        baseline_provider=baseline_provider,
        extraction_provider_factory=lambda: extraction_provider,
        conditions=("tenderdiff_policy_reviewer",),
        sandbox_url="sqlite:///:memory:",
        sandbox_storage_root=tmp_path,
        max_requests=1 + len(case.documents),
    )
    assert artifact["provider_kind"] == {
        "baseline": "custom-baseline",
        "tenderdiff_extraction": "custom-extraction",
    }
    tenderdiff_method = artifact["methods"]["tenderdiff"]
    assert tenderdiff_method["extraction_prompt_version"] == PROMPT_VERSION
    assert tenderdiff_method["extraction_prompt_fingerprints"]["native_pdf"] == prompt_fingerprint(
        "native_pdf"
    )
    limitations = " ".join(artifact["limitations"])
    assert "normalized-scalar-equality-v1" in limitations
    assert "source_matched_text_requires_human_judgment" in limitations
    assert "source presence only, not correctness" in limitations
    assert "policy-reviewer-v2 is a simulated evaluation policy" in limitations
    assert "accepts only supported_unique_evidence originals" in limitations
    assert "no genuine human decisions are recorded" in limitations.lower()
    assert "oracle reviewer" in limitations
    assert "not comparable across policy versions" in limitations
    assert "Eligibility requires value-only evidence quotes" not in limitations


def test_adapter_api_error_preserves_status_and_code():
    class Response:
        status_code = 409
        text = ""

        @staticmethod
        def json():
            return {"error": {"code": "amendment_unresolved", "message": "detail"}}

    class Client:
        @staticmethod
        def post(*_args, **_kwargs):
            return Response()

    with pytest.raises(Exception) as raised:
        _response(Client(), [], "post", "/route")
    assert raised.value.status_code == 409
    assert raised.value.code == "amendment_unresolved"


def test_adapter_rejects_misrouted_reviewer_inputs():
    dataset = load_sequence_dataset(DATASET_PATH)
    case = dataset.cases[0]
    kwargs = {"sandbox_factory": None, "sandbox_storage": None, "provider": None, "run_id": "unit"}
    with pytest.raises(ValueError, match="reviewer_inputs_only_allowed_for_oracle"):
        run_tenderdiff_case(
            case,
            DATASET_PATH.parent,
            condition="tenderdiff_policy_reviewer",
            reviewer_inputs={"case": case},
            **kwargs,
        )
    with pytest.raises(ValueError, match="requires_explicit_ground_truth"):
        run_tenderdiff_case(
            case,
            DATASET_PATH.parent,
            condition="tenderdiff_oracle_reviewer",
            reviewer_inputs={},
            **kwargs,
        )


def test_policy_decisions_do_not_receive_expected_outputs_but_oracle_does():
    dataset = load_sequence_dataset(DATASET_PATH)
    case = dataset.cases[0]
    outputs = [
        policy_original("eligible_for_human_decision", "supported_unique_evidence"),
        policy_proposal(
            status="resolved",
            source_match="unique",
            semantic_status="supported",
            semantic_rule_id="rule",
            intent="update",
            target_description="x",
            candidate_target_ids=("target",),
        ),
    ]
    garbage = case.model_copy(update={"expected_states": (), "expected_operations": ()})
    assert outputs == [
        policy_original("eligible_for_human_decision", "supported_unique_evidence"),
        policy_proposal(
            status="resolved",
            source_match="unique",
            semantic_status="supported",
            semantic_rule_id="rule",
            intent="update",
            target_description="x",
            candidate_target_ids=("target",),
        ),
    ]
    expected_item = case.expected_states[0][0]
    assert oracle_candidate(
        case,
        name=expected_item.key,
        value=expected_item.value,
        document_id=case.documents[0].document_id,
    )
    assert not oracle_candidate(
        garbage,
        name=expected_item.key,
        value=expected_item.value,
        document_id=case.documents[0].document_id,
    )


def test_policy_reviewer_v2_defers_textual_human_review_and_accepts_deterministic():
    textual = policy_original(
        "eligible_for_human_decision", "source_matched_text_requires_human_judgment"
    )
    deterministic = policy_original("eligible_for_human_decision", "supported_unique_evidence")
    assert POLICY_REVIEWER_VERSION == "policy-reviewer-v2"
    assert (textual.decision, textual.rationale) == (
        "defer",
        "Requires human judgment; simulated reviewer defers",
    )
    assert deterministic.decision == "accept"


def test_canonicalizes_state_and_applied_operations_from_api_responses():
    state = {
        "requirements": [
            {
                "name": "Delivery period",
                "value": {"kind": "decimal", "value": "12.500"},
                "evidence_ids": ["e1"],
            }
        ],
        "accepted_facts": [
            {
                "field_name": "Deadline",
                "value": {"kind": "date", "value": "2027-05-14"},
                "evidence_ids": ["e2"],
            }
        ],
    }
    evidence = [
        {"id": "e1", "source_document_id": "s1", "location": {"page": 2}, "quote": "12.5 days"},
        {"id": "e2", "source_document_id": "s2", "location": {"page": 1}, "quote": "Due May 14"},
    ]
    items = canonicalize_state(state, evidence, {"s1": "amendment-1", "s2": "original"})
    assert [(i.collection, i.name, i.value) for i in items] == [
        ("requirement", "Delivery period", "12.500"),
        ("fact", "Deadline", "2027-05-14"),
    ]
    assert items[0].evidence[0].model_dump() == {
        "document_id": "amendment-1",
        "page_number": 2,
        "quote": "12.5 days",
    }
    assert (
        canonicalize_state(
            state,
            [{"id": "e1", "source_document_id": "s1", "location": None, "quote": "12.5 days"}],
            {"s1": "amendment-1"},
        )[0]
        .evidence[0]
        .page_number
        is None
    )
    history = [
        {
            "version": 1,
            "requirements": [
                {"id": "r1", "name": "Units", "value": {"kind": "text", "value": "10"}}
            ],
        },
        {
            "version": 2,
            "requirements": [
                {"id": "r1", "name": "Units", "value": {"kind": "text", "value": "12"}}
            ],
        },
    ]
    applied = [
        {
            "verification_execution_id": "v1",
            "applications": [
                {
                    "operation_kind": "update",
                    "requirement_id": "r1",
                    "resulting_state": {"version": 2},
                }
            ],
        }
    ]
    operations = canonicalize_operations(applied, history, {"v1": "amendment-1"})
    assert [(op.document_id, op.intent, op.name, op.value) for op in operations] == [
        ("amendment-1", "update", "Units", "12")
    ]


def test_scripted_tenderdiff_outputs_are_selected_by_dataset_document_digest():
    dataset = load_sequence_dataset(DATASET_PATH)
    case = next(c for c in dataset.cases if c.case_id == "deadline-shift")
    outputs = tenderdiff_outputs(case, DATASET_PATH.parent)
    assert set(outputs) == {document.sha256 for document in case.documents}
    assert all("document_kind" in output for output in outputs.values())


def test_scripted_extraction_provider_builds_and_extracts_every_committed_fixture():
    dataset = load_sequence_dataset(DATASET_PATH)
    for case in dataset.cases:
        provider = ScriptedExtractionProvider(tenderdiff_outputs(case, DATASET_PATH.parent))
        for document in case.documents:
            source = DATASET_PATH.parent / document.source_path
            content = source.read_bytes()
            request = ExtractionRequest(
                instructions="fixture validation",
                input=PdfExtractionInput(filename=source.name, content=content),
            )
            result = provider.extract(request)
            assert result.output.document_kind == document.kind
            assert result.output == provider.outputs[document.sha256]
        assert provider.calls == len(case.documents)


def test_missing_scripted_entry_fails_without_reading_expected_extraction(tmp_path):
    dataset = load_sequence_dataset(DATASET_PATH)
    case = dataset.cases[0]
    document = case.documents[0].model_copy(
        update={"expected_extraction": {"document_kind": "must_not_be_used"}}
    )
    case = case.model_copy(update={"documents": (document, *case.documents[1:])})
    prediction_dir = tmp_path / "scripted-predictions"
    prediction_dir.mkdir()
    (prediction_dir / "extraction.json").write_text(json.dumps({case.case_id: {}}))
    outputs = tenderdiff_outputs(case, tmp_path)
    provider = ScriptedExtractionProvider(outputs)
    source = DATASET_PATH.parent / document.source_path
    request = ExtractionRequest(
        instructions="fixture validation",
        input=PdfExtractionInput(filename=source.name, content=source.read_bytes()),
    )
    with pytest.raises(ExtractionProviderError, match="scripted_prediction_missing"):
        provider.extract(request)


def test_final_snapshot_canonicalization_preserves_empty_and_unprocessed_values():
    snapshots = [
        {"requirements": [{"name": "Units", "value": {"kind": "text", "value": "10"}}]},
        {},
        None,
    ]
    result = canonicalize_snapshots(snapshots, [], {})
    values = [
        None if items is None else [(item.name, item.value) for item in items] for items in result
    ]
    assert values == [
        [("Units", "10")],
        [],
        None,
    ]


def test_upload_uses_injected_session_factory_and_storage(monkeypatch):
    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def begin(self):
            return self

    class SessionFactory:
        calls = 0

        def __call__(self):
            self.calls += 1
            return Session()

    session_factory = SessionFactory()
    storage = object()
    observed = []

    class IngestionService:
        def __init__(self, session, injected_storage, settings):
            observed.append((session, injected_storage))

        def ingest(self, *args, **kwargs):
            raise DocumentIngestionStorageError("sentinel")

    monkeypatch.setattr(document_api.TenderRepository, "get", lambda *_: object())
    monkeypatch.setattr(document_api, "DocumentIngestionService", IngestionService)
    monkeypatch.setattr(
        document_api,
        "get_session_factory",
        lambda: (_ for _ in ()).throw(AssertionError("default session factory used")),
    )
    monkeypatch.setattr(
        document_api,
        "_storage",
        lambda: (_ for _ in ()).throw(AssertionError("default storage used")),
    )
    app = create_app(
        DocumentAPISettings(enabled=True), session_factory=session_factory, storage=storage
    )
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            f"/api/tenders/{uuid4()}/documents",
            headers={"host": "localhost:8000"},
            files={"file": ("source.pdf", b"%PDF-sentinel", "application/pdf")},
            data={"kind": "original"},
        )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "storage_failure"
    assert session_factory.calls == 2
    assert len(observed) == 1 and observed[0][1] is storage


pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def test_simulated_reviewer_judges_the_deterministic_clue_over_an_earlier_scalar_clue():
    from app.evaluation.reviewers import policy_original
    from app.evaluation.tenderdiff_adapter import _simulated_review_policy

    def check(reason):
        return ({}, {"policy": {"status": "eligible_for_human_decision", "reason": reason}})

    sentence = check("source_matched_scalar_requires_human_judgment")
    value_only = check("supported_unique_evidence")
    policy = _simulated_review_policy([sentence, value_only], value_only)
    assert policy_original(policy["status"], policy["reason"]).decision == "accept"
    # Without a deterministic clue the human-judgment reason is still deferred.
    policy = _simulated_review_policy([sentence], None)
    assert policy_original(policy["status"], policy["reason"]).decision == "defer"
