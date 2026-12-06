import hashlib
import json
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.config import DocumentAPISettings
from app.extraction.artifacts import canonical_artifact_bytes
from app.main import create_app


def _row(artifact):
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=uuid4(),
        mode="end_to_end",
        dataset_id="dataset",
        dataset_version="1",
        dataset_fingerprint="a" * 64,
        status="completed",
        provider_kind="scripted_fake",
        protocol_version="p1",
        scoring_version="s1",
        git_revision=None,
        git_dirty=None,
        created_at=now,
        finished_at=now,
        artifact=artifact,
        artifact_sha256="b" * 64,
        rescored_from_run_id=None,
    )


def test_read_only_evaluation_routes_filter_records_and_mark_expected_unavailable(
    monkeypatch, tmp_path
):
    run_id = uuid4()
    artifact = {
        "records": [
            {
                "case_id": "case-1",
                "method": "tenderdiff",
                "condition": "policy",
                "execution": {"status": "completed"},
                "prediction": {"states": []},
                "score": {
                    "operations": {"precision": {"numerator": 0, "denominator": 0, "value": None}}
                },
                "raw_provider_output": "secret",
                "settings": {"api_key": "secret"},
                "redaction": {"quotes": "redacted", "reason": "provenance_unresolved"},
            }
        ],
        "dataset_provenance": [],
        "aggregates": {},
        "dataset": {"id": "dataset", "version": "1", "fingerprint": "a" * 64},
        "conditions": {},
        "selected_cases": [],
    }
    row = _row(artifact)
    row.id = run_id

    class Repository:
        def __init__(self, _session):
            pass

        def get(self, _run_id):
            return row if _run_id == run_id else None

        def list(self, *args, **kwargs):
            return []

    monkeypatch.setattr("app.api.evaluations.EvaluationRunRepository", Repository)
    app = create_app(
        DocumentAPISettings(enabled=True, evaluation_datasets_root=tmp_path),
        session_factory=lambda: nullcontext(object()),
    )
    with TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost") as client:
        url = f"/api/evaluations/runs/{run_id}"
        run_detail = client.get(url)
        assert run_detail.status_code == 200
        null_metric = run_detail.json()["run"]["cases"][0]["methods"][0]["metrics"][
            "operations.precision"
        ]
        assert null_metric == {"numerator": 0, "denominator": 0, "value": None}
        assert client.get("/api/evaluations/datasets").json()["datasets"] == []
        assert client.get("/api/evaluations/runs").json()["runs"] == []
        detail = client.get(f"{url}/cases/case-1")
        assert detail.status_code == 200
        payload = detail.json()
        assert payload["expected"] == {"status": "unavailable", "reason": "dataset_unavailable"}
        assert payload["records"][0]["redaction"]["quotes"] == "redacted"
        assert "raw_provider_output" not in payload["records"][0]
        assert "settings" not in payload["records"][0]
        assert client.get(f"{url}/cases/missing").status_code == 404
        assert client.get(f"/api/evaluations/runs/{uuid4()}").status_code == 404
        monkeypatch.setattr("app.api.evaluations._find_dataset", lambda *args: (None, True))
        assert client.get(f"{url}/cases/case-1").json()["expected"] == {
            "status": "unavailable",
            "reason": "fingerprint_mismatch",
        }
        row.artifact_sha256 = hashlib.sha256(canonical_artifact_bytes(artifact)).hexdigest()
        exported = client.get(f"{url}/export")
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("application/json")
        assert exported.headers["content-disposition"].endswith(f'evaluation-{run_id}.json"')
        assert json.loads(exported.content)["export"]["artifact_sha256"] == row.artifact_sha256
        for method in ("post", "put", "delete"):
            assert getattr(client, method)("/api/evaluations/datasets").status_code == 405


def test_dataset_listing_reports_bad_manifests_without_details(tmp_path):
    from app.api.evaluations import _dataset_summaries

    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "dataset.json").write_text("not json")
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    legacy_manifest = Path(__file__).parents[1] / "evaluation" / "synthetic-v1" / "dataset.json"
    (legacy / "dataset.json").write_bytes(legacy_manifest.read_bytes())
    response = _dataset_summaries(tmp_path)
    assert response.datasets == []
    assert [item.model_dump() for item in response.invalid] == [
        {"path_relative_to_root": "bad/dataset.json", "error_code": "invalid_manifest"},
        {
            "path_relative_to_root": "legacy/dataset.json",
            "error_code": "unsupported_schema_version",
        },
    ]


def test_run_detail_preserves_diagnostic_applicability_nulls_and_unknown_status(
    monkeypatch, tmp_path
):
    run_id = uuid4()
    review_burden = {"numerator": 2, "denominator": 3, "value": 2 / 3}
    false_positive_acceptance = {"numerator": 1, "denominator": 4, "value": 0.25}
    counts = {"routing": {"accepted": 2}, "decision": {"deferred": 1}}
    artifact = {
        "records": [
            {
                "case_id": "case-1",
                "method": "llm_only_baseline",
                "condition": "baseline_unassisted",
                "execution": {"status": "completed"},
                "score": {"candidate_diagnostics": "not_applicable"},
            },
            {
                "case_id": "case-1",
                "method": "tenderdiff",
                "condition": "policy",
                "execution": {"status": "completed"},
                "score": {
                    "candidate_diagnostics": {
                        "counts": counts,
                        "review_burden": review_burden,
                        "unnecessary_deferral": None,
                        "false_positive_acceptance": false_positive_acceptance,
                    }
                },
            },
            {
                "case_id": "case-1",
                "method": "unknown-method",
                "condition": "unknown-condition",
                "execution": {"status": "unexpected"},
                "score": {},
            },
        ],
        "dataset_provenance": [],
        "aggregates": {},
    }
    row = _row(artifact)
    row.id = run_id

    class Repository:
        def __init__(self, _session):
            pass

        def get(self, _run_id):
            return row if _run_id == run_id else None

    monkeypatch.setattr("app.api.evaluations.EvaluationRunRepository", Repository)
    app = create_app(
        DocumentAPISettings(enabled=True, evaluation_datasets_root=tmp_path),
        session_factory=lambda: nullcontext(object()),
    )
    with TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost") as client:
        detail = client.get(f"/api/evaluations/runs/{run_id}").json()["run"]["cases"][0]
        methods = {item["method"]: item for item in detail["methods"]}
        baseline_metrics = methods["llm_only_baseline"]["metrics"]
        assert baseline_metrics["candidate_diagnostics.review_burden"] == "not_applicable"
        assert baseline_metrics["candidate_diagnostics.unnecessary_deferral"] == "not_applicable"
        assert (
            baseline_metrics["candidate_diagnostics.false_positive_acceptance"] == "not_applicable"
        )
        tenderdiff_metrics = methods["tenderdiff"]["metrics"]
        assert tenderdiff_metrics["candidate_diagnostics.review_burden"] == review_burden
        assert tenderdiff_metrics["candidate_diagnostics.unnecessary_deferral"] is None
        assert (
            tenderdiff_metrics["candidate_diagnostics.false_positive_acceptance"]
            == false_positive_acceptance
        )
        assert methods["unknown-method"]["execution"] == "unknown"
        case = client.get(f"/api/evaluations/runs/{run_id}/cases/case-1").json()
        diagnostic_score = next(
            record["score"] for record in case["records"] if record["method"] == "tenderdiff"
        )["candidate_diagnostics"]
        assert diagnostic_score["counts"] == counts


def _case_detail_response(monkeypatch, tmp_path, *, mode, cohort, provenance):
    from types import SimpleNamespace

    case_id = "case-1"
    quotes = {
        "state": "STATE_QUOTE_STANDIN",
        "table": "TABLE_CONTEXT_STANDIN",
        "extraction": "EXTRACTION_QUOTE_STANDIN",
        "extraction_table": "EXTRACTION_TABLE_CONTEXT_STANDIN",
        "target": "TARGET_QUOTE_STANDIN",
    }

    class ExpectedState:
        def model_dump(self, *, mode):
            return {
                "key": "requirement",
                "category": "eligibility",
                "value": "a value",
                "evidence": [{"quote": quotes["state"], "table_context": quotes["table"]}],
            }

    extraction = {
        "requirements": [
            {
                "name": "requirement",
                "evidence": [
                    {
                        "quote": quotes["extraction"],
                        "table_context": quotes["extraction_table"],
                        "target_quote": quotes["target"],
                    }
                ],
            }
        ]
    }
    case = SimpleNamespace(
        case_id=case_id,
        cohort=cohort,
        provenance=provenance,
        documents=(SimpleNamespace(document_id="doc-1", expected_extraction=extraction),),
        expected_states=((ExpectedState(),),),
        expected_operations=(),
        expected_issues=(),
    )
    dataset = SimpleNamespace(dataset_id="ds", dataset_version="1", cases=(case,))
    root = tmp_path / "datasets"
    root.mkdir()
    (root / "dataset.json").write_text("{}")
    fingerprint = "c" * 64
    monkeypatch.setattr("app.api.evaluations.load_sequence_dataset", lambda _path: dataset)
    monkeypatch.setattr("app.api.evaluations.dataset_fingerprint", lambda _dataset: fingerprint)
    run_id = uuid4()
    artifact = {
        "records": [
            {
                "case_id": case_id,
                "method": "tenderdiff",
                "condition": "policy",
                "execution": {"status": "completed"},
                "prediction": {},
            }
        ],
        "dataset_provenance": [],
        "aggregates": {},
    }
    row = _row(artifact)
    row.id = run_id
    row.mode = mode
    row.dataset_id = dataset.dataset_id
    row.dataset_version = dataset.dataset_version
    row.dataset_fingerprint = fingerprint

    class Repository:
        def __init__(self, _session):
            pass

        def get(self, _run_id):
            return row if _run_id == run_id else None

    monkeypatch.setattr("app.api.evaluations.EvaluationRunRepository", Repository)
    app = create_app(
        DocumentAPISettings(enabled=True, evaluation_datasets_root=root),
        session_factory=lambda: nullcontext(object()),
    )
    with TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost") as client:
        response = client.get(f"/api/evaluations/runs/{run_id}/cases/{case_id}")
    return response, quotes


@pytest.mark.parametrize("mode", ("end_to_end", "extraction"))
@pytest.mark.parametrize("permission", (False, None))
def test_case_endpoint_redacts_unpermitted_real_world_expected_quotes(
    monkeypatch, tmp_path, mode, permission
):
    provenance = {} if permission is None else {"quote_redistribution_permitted": permission}
    response, quotes = _case_detail_response(
        monkeypatch,
        tmp_path,
        mode=mode,
        cohort="real_world",
        provenance=provenance,
    )
    assert response.status_code == 200
    body = response.text
    expected = response.json()["expected"]
    assert "[redacted]" in body
    assert expected["redaction"] == {
        "quotes": "redacted",
        "reason": "quote_redistribution_not_permitted",
    }
    relevant_quotes = (
        (quotes["state"], quotes["table"])
        if mode == "end_to_end"
        else (quotes["extraction"], quotes["extraction_table"], quotes["target"])
    )
    assert all(quote not in body for quote in relevant_quotes)


@pytest.mark.parametrize(
    ("cohort", "provenance"),
    (
        ("real_world", {"quote_redistribution_permitted": True}),
        ("synthetic_regression", {}),
    ),
)
def test_case_endpoint_keeps_permitted_and_synthetic_expected_quotes(
    monkeypatch, tmp_path, cohort, provenance
):
    response, quotes = _case_detail_response(
        monkeypatch,
        tmp_path,
        mode="end_to_end",
        cohort=cohort,
        provenance=provenance,
    )
    assert response.status_code == 200
    expected = response.json()["expected"]
    assert quotes["state"] in response.text
    assert quotes["table"] in response.text
    assert "redaction" not in expected


def test_redact_expected_outputs_does_not_mutate_input():
    from types import SimpleNamespace

    from app.evaluation.redaction import redact_expected_outputs

    expected = {"states": [{"evidence": [{"quote": "STANDIN_QUOTE"}]}]}
    case = SimpleNamespace(cohort="real_world", provenance={})
    redacted = redact_expected_outputs(expected, case)
    assert expected["states"][0]["evidence"][0]["quote"] == "STANDIN_QUOTE"
    assert expected == {"states": [{"evidence": [{"quote": "STANDIN_QUOTE"}]}]}
    assert redacted["states"][0]["evidence"][0]["quote"] == "[redacted]"
    assert redacted["redaction"]["reason"] == "quote_redistribution_not_permitted"


@pytest.mark.integration
def test_persisted_mode_a_and_end_to_end_api_reads_are_read_only(
    migrated_schema, monkeypatch, tmp_path
):
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session, sessionmaker

    from app.db.models import EvaluationRunRecord
    from app.db.repositories import EvaluationRunRepository
    from app.evaluation import end_to_end as end_to_end_api
    from app.evaluation.datasets import load_sequence_dataset
    from app.evaluation.end_to_end import run_end_to_end
    from app.evaluation.extraction_mode import run_extraction_mode

    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    dataset = load_sequence_dataset(dataset_path)
    engine, _ = migrated_schema
    monkeypatch.setattr(
        end_to_end_api,
        "get_database_settings",
        lambda: SimpleNamespace(url="postgresql://app:unused@localhost:5432/different_app_db"),
    )
    extraction = run_extraction_mode(
        dataset, dataset_path, strategies=("native_pdf",), case_ids=("deadline-shift",)
    )
    end_to_end = run_end_to_end(
        dataset,
        dataset_path,
        case_ids=("deadline-shift",),
        conditions=("tenderdiff_policy_reviewer",),
        sandbox_url=engine.url.render_as_string(hide_password=False),
        sandbox_storage_root=tmp_path,
    )
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    with factory.begin() as session:
        EvaluationRunRepository(session).add(extraction)
        EvaluationRunRepository(session).add(end_to_end)

    app = create_app(
        DocumentAPISettings(enabled=True, evaluation_datasets_root=dataset_path.parent.parent),
        session_factory=factory,
    )
    with Session(engine) as session:
        before = session.scalar(select(func.count()).select_from(EvaluationRunRecord))
    with TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost") as client:
        assert any(
            item["id"] == dataset.dataset_id
            for item in client.get("/api/evaluations/datasets").json()["datasets"]
        )
        assert client.get("/api/evaluations/runs?mode=extraction").json()["runs"]
        for artifact in (extraction, end_to_end):
            run_id = artifact["run_id"]
            run_url = f"/api/evaluations/runs/{run_id}"
            detail = client.get(run_url)
            assert detail.status_code == 200
            assert detail.json()["run"]["status"] == "completed"
            case = client.get(f"{run_url}/cases/deadline-shift")
            assert case.status_code == 200
            assert case.json()["expected"]["status"] == "available"
            case_record = case.json()["records"][0]
            assert case_record["outcomes"]["status"] == "available"
            outcome_text = json.dumps(case_record["outcomes"])
            assert '"quote"' not in outcome_text
            if artifact["mode"] == "end_to_end":
                assert case_record["outcomes"]["documents"]
                assert "issues" in case_record["outcomes"]
            else:
                assert case_record["outcomes"]["expected_items"]
                assert case_record["outcomes"]["predicted_items"] is not None
            exported = client.get(f"{run_url}/export")
            assert exported.status_code == 200
            digest = next(
                row["artifact_sha256"]
                for row in client.get("/api/evaluations/runs").json()["runs"]
                if row["id"] == run_id
            )
            assert json.loads(exported.content)["export"]["artifact_sha256"] == digest
            assert all(
                metric["value"] is None
                for method in detail.json()["run"]["cases"][0]["methods"]
                for metric in method["metrics"].values()
                if isinstance(metric, dict) and metric["value"] is None
            )
    with Session(engine) as session:
        after = session.scalar(select(func.count()).select_from(EvaluationRunRecord))
    assert after == before


def test_case_outcomes_unavailable_reasons_and_score_integrity():
    from types import SimpleNamespace

    from app.api.evaluations import _case_outcomes
    from app.evaluation.datasets import load_sequence_dataset
    from app.evaluation.extraction_mode import run_extraction_mode
    from app.evaluation.predictions import MethodCasePrediction, PredictedItem
    from app.evaluation.scoring import SCORING_VERSION, score_case

    dataset = load_sequence_dataset(
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    case = dataset.cases[0]
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="llm_only_baseline",
        condition="baseline_unassisted",
        execution="completed",
        states=tuple(
            tuple(PredictedItem(name=item.key, value=item.value, status="stated") for item in state)
            for state in case.expected_states
        ),
    )
    score = score_case(case, prediction, {})
    run = SimpleNamespace(mode="end_to_end", scoring_version=SCORING_VERSION)
    record = {
        "prediction": prediction.model_dump(mode="json"),
        "outcome": "succeeded",
        "score": score,
    }

    def get(row=record, c=case, same=False, r=run):
        return _case_outcomes(r, row, c, same, dataset)

    available = get()
    assert available["status"] == "available"
    assert '"quote"' not in json.dumps(available)
    assert get(c=None)["reason"] == "dataset_unavailable"
    assert get(c=None, same=True)["reason"] == "fingerprint_mismatch"
    assert (
        get(r=SimpleNamespace(mode="end_to_end", scoring_version="old"))["reason"]
        == "scoring_version_mismatch"
    )
    assert get(row={**record, "prediction": None})["reason"] == "prediction_unavailable"
    assert get(row={**record, "score": None})["reason"] == "prediction_unavailable"
    assert get(row={**record, "prediction": {"bad": True}})["reason"] == "prediction_unparseable"
    assert get(row={**record, "score": {}})["reason"] == "score_mismatch"
    assert (
        get(row={**record, "outcome": "failed", "prediction": None})["reason"]
        == "prediction_unavailable"
    )
    extraction_artifact = run_extraction_mode(
        dataset,
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json",
        strategies=("native_pdf",),
        case_ids=(case.case_id,),
    )
    extraction_record = extraction_artifact["records"][0]
    extraction_outcomes = _case_outcomes(
        SimpleNamespace(mode="extraction", scoring_version=SCORING_VERSION),
        extraction_record,
        case,
        False,
        dataset,
    )
    assert extraction_outcomes["status"] == "available"
    assert extraction_outcomes["expected_items"]
    assert '"quote"' not in json.dumps(extraction_outcomes)
    extraction_run = SimpleNamespace(mode="extraction", scoring_version=SCORING_VERSION)
    assert (
        _case_outcomes(
            extraction_run,
            {**extraction_record, "outcome": "failed"},
            case,
            False,
            dataset,
        )["reason"]
        == "prediction_unavailable"
    )
    assert (
        _case_outcomes(
            extraction_run,
            {**extraction_record, "source_document": None},
            case,
            False,
            dataset,
        )["reason"]
        == "prediction_unavailable"
    )
