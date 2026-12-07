import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from threading import BoundedSemaphore, Event
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from test_persistence_integration import _create_verification_case, _verification_record_values
from test_reconciliation_baseline import case as baseline_case
from test_reconciliation_baseline import persist_case
from test_reconciliation_operations import case as amendment_case

from app.api import analysis as analysis_api
from app.api import reconciliation as reconciliation_api
from app.api import router as document_api
from app.api.config import DocumentAPISettings
from app.api.security import DocumentAPIBoundary
from app.db.models import (
    AcceptedFactEvidence,
    AcceptedFactRecord,
    AmendmentAcceptanceRecord,
    AmendmentOperationEvidence,
    AmendmentOperationRecord,
    ChangeEvidence,
    ChangeRecordORM,
    EvidenceSpanRecord,
    ExtractionRunRecord,
    ReconciliationConflictRecord,
    RequirementIdentity,
    RequirementRevision,
    RequirementRevisionEvidence,
    ReviewDecisionRecord,
    ReviewIssueEvidence,
    ReviewIssueRecord,
    SourceDocumentRecord,
    TenderStateChange,
    TenderStateRecord,
    TenderStateRequirement,
    VerificationExecutionRecord,
)
from app.db.repositories import (
    AmendmentRepository,
    DocumentParseRunRepository,
    EvidenceRepository,
    ExtractionRunRepository,
    PersistedReviewDecision,
    PersistedVerificationExecution,
    ReviewDecisionRepository,
    ReviewIssueRepository,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.domain.metadata import MetadataApproval, MetadataChoice, NormalizationChoice
from app.domain.models import (
    DecimalValue,
    DocumentKind,
    EvidenceLocation,
    EvidenceSpan,
    OperationKind,
    ParseRun,
    SourceDocument,
    Tender,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import AmendmentProposal, ProcurementCategory
from app.main import create_app
from app.parsing.config import ParsingConfig
from app.parsing.models import (
    BoundingBox,
    GeometryMapping,
    ParsedDocument,
    ParsedPage,
    ParsedTable,
    ParsedTableCell,
    ParsingStatus,
    TableCellStatus,
    TableExtractionStatus,
)
from app.parsing.pdfplumber_adapter import parser_metadata
from app.parsing.service import DocumentParsingService
from app.reconciliation import (
    AmendmentReviewDecision,
    ApplicationPreconditions,
    BaselineError,
    CoverageStatus,
    DocumentCoverage,
    StateReference,
    build_baseline,
    resolve_amendment_operation,
)
from app.reconciliation.application import _value_sha
from app.reconciliation.operations import OperationResolutionError, proposal_fingerprint
from app.verification import (
    ACCEPTANCE_POLICY_VERSION,
    SOURCE_MATCH_POLICY_VERSION,
    VERIFICATION_IMPLEMENTATION_VERSION,
)
from app.verification.models import (
    EvidenceResolution,
    EvidenceResolutionStatus,
    ParseArtifactReference,
    SemanticStatus,
    SourceMatch,
    SourceMatchStatus,
    TableCellLocation,
    VerifiedLocation,
)
from app.verification.policy import HumanDecisionKind

pytest_plugins = ("test_persistence_integration",)


def _client(monkeypatch, engine, *, raise_server_exceptions=True, capacity=None):
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(reconciliation_api, "get_session_factory", lambda: factory)
    monkeypatch.setattr(analysis_api, "get_session_factory", lambda: factory)
    monkeypatch.setattr(document_api, "get_session_factory", lambda: factory)
    application = create_app(DocumentAPISettings(enabled=True))
    if capacity is not None:
        middleware = next(
            item for item in application.user_middleware if item.cls is DocumentAPIBoundary
        )
        middleware.kwargs["capacity"] = capacity
    return TestClient(
        application,
        client=("127.0.0.1", 50000),
        raise_server_exceptions=raise_server_exceptions,
    )


def _assert_execution_response_matches(actual, expected):
    encoded_expected = jsonable_encoder(expected)
    actual = dict(actual)
    actual_timestamp = actual.pop("recorded_at")
    expected_timestamp = encoded_expected.pop("recorded_at")
    assert actual_timestamp is not None
    assert expected_timestamp is not None
    assert datetime.fromisoformat(
        actual_timestamp.replace("Z", "+00:00")
    ) == datetime.fromisoformat(expected_timestamp.replace("Z", "+00:00"))
    assert actual == encoded_expected


def _verification_results_fixture(engine, *, clue_count=3):
    tender_id, document_id, extraction, parse_run, execution = _create_verification_case(engine)
    artifact = dict(extraction.result_artifact)
    output = dict(artifact["output"])
    candidate = output["requirements"][0]
    output["requirements"] = [candidate] * clue_count
    artifact["output"] = output
    artifact_bytes = canonical_artifact_bytes(artifact)
    config = {
        **extraction.configuration,
        "artifact_sha256": hashlib.sha256(artifact_bytes).hexdigest(),
        "artifact_size_bytes": len(artifact_bytes),
    }
    with Session(engine) as session, session.begin():
        session.execute(
            update(ExtractionRunRecord)
            .where(ExtractionRunRecord.id == extraction.id)
            .values(configuration=config, result_artifact=artifact)
        )
    return (
        tender_id,
        document_id,
        replace(extraction, configuration=config, result_artifact=artifact),
        parse_run,
        execution,
    )


def _inputs_for(execution, *, clue_index=0, extraction=None, parse_run=None):
    inputs = execution.verification.inputs
    extraction = extraction or SimpleNamespace(
        id=inputs.extraction_run_id,
        configuration={"artifact_sha256": inputs.extraction_artifact_sha256},
    )
    parse_run = parse_run or SimpleNamespace(
        id=inputs.parse_artifact.run_id,
        artifact_sha256=inputs.parse_artifact.artifact_sha256,
    )
    return inputs.model_copy(
        update={
            "extraction_run_id": extraction.id,
            "extraction_artifact_sha256": extraction.configuration["artifact_sha256"],
            "candidate": inputs.candidate.model_copy(update={"candidate_index": clue_index}),
            "parse_artifact": ParseArtifactReference(
                run_id=parse_run.id,
                artifact_sha256=parse_run.artifact_sha256,
            ),
        }
    )


def _persist_result(
    engine,
    tender_id,
    execution,
    inputs,
    *,
    current=True,
    source_match=None,
    session=None,
    legacy=False,
):
    verification_version = (
        SOURCE_MATCH_POLICY_VERSION if current else "source-match-and-bounded-semantics-v2"
    )
    implementation_version = (
        VERIFICATION_IMPLEMENTATION_VERSION if current else "trusted-local-verification-v2"
    )
    verification = execution.verification.model_copy(
        update={
            "inputs": inputs,
            "policy_version": verification_version,
            "implementation_version": implementation_version,
            **({"source_match": source_match} if source_match else {}),
        }
    )
    policy_version = ACCEPTANCE_POLICY_VERSION if current else "human-review-readiness-v2"
    policy = execution.policy.model_copy(
        update={
            "inputs": inputs,
            "policy_version": policy_version,
            "verification_policy_version": verification_version,
            "verification_implementation_version": implementation_version,
        }
    )
    result = replace(
        execution,
        id=uuid4(),
        tender_id=tender_id,
        verification=verification,
        policy=policy,
    )
    if legacy:
        values = _verification_record_values(result)
        values.update(record_sequence=None, recorded_at=None)
        if session is not None:
            session.execute(insert(VerificationExecutionRecord).values(**values))
        else:
            with Session(engine) as db_session, db_session.begin():
                db_session.execute(insert(VerificationExecutionRecord).values(**values))
        return replace(result, record_sequence=None, recorded_at=None)
    if session is not None:
        return VerificationExecutionRepository(session).add(result)
    with Session(engine) as db_session, db_session.begin():
        return VerificationExecutionRepository(db_session).add(result)


def _get_verification_results(client, tender_id, extraction, parse_run, **params):
    return client.get(
        f"/api/tenders/{tender_id}/verification-results",
        headers={"host": "localhost:8000"},
        params={
            "extraction_run_id": extraction.id,
            "parse_run_id": parse_run.id,
            **params,
        },
    )


@pytest.mark.integration
def test_verification_results_hides_unknown_and_foreign_extraction_runs(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, _ = _create_verification_case(engine)
    _, _, other_extraction, _, _ = _create_verification_case(engine)
    different_document_id = uuid4()
    different_sha = hashlib.sha256(uuid4().bytes).hexdigest()
    now = datetime.now(UTC)
    different_parse = ParseRun(
        id=uuid4(),
        source_document_id=different_document_id,
        source_sha256=different_sha,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256="e" * 64,
        artifact_size_bytes=1,
        started_at=now,
        finished_at=now,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=different_document_id,
                tender_id=tender_id,
                kind=DocumentKind.AMENDMENT,
                filename="different.pdf",
                content_sha256=different_sha,
            )
        )
        DocumentParseRunRepository(session).add(different_parse)
    with _client(monkeypatch, engine) as client:
        unknown = client.get(
            f"/api/tenders/{tender_id}/verification-results",
            headers={"host": "localhost:8000"},
            params={"extraction_run_id": uuid4(), "parse_run_id": parse_run.id},
        )
        foreign = client.get(
            f"/api/tenders/{tender_id}/verification-results",
            headers={"host": "localhost:8000"},
            params={"extraction_run_id": other_extraction.id, "parse_run_id": parse_run.id},
        )
        mismatched = client.get(
            f"/api/tenders/{tender_id}/verification-results",
            headers={"host": "localhost:8000"},
            params={"extraction_run_id": extraction.id, "parse_run_id": different_parse.id},
        )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "extraction_run_not_found"
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "extraction_run_not_found"
    assert mismatched.status_code == 409
    assert mismatched.json()["error"]["code"] == "provenance_mismatch"


@pytest.mark.integration
def test_verification_results_pages_full_history_and_counts_per_clue(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _verification_results_fixture(engine)
    with Session(engine) as session, session.begin():
        for index in range(55):
            _persist_result(
                engine,
                tender_id,
                base,
                _inputs_for(base, extraction=extraction, parse_run=parse_run),
                current=index % 2 == 0,
                session=session,
            )
            _persist_result(
                engine,
                tender_id,
                base,
                _inputs_for(base, extraction=extraction, parse_run=parse_run),
                current=index % 2 != 0,
                session=session,
            )
        _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=1, extraction=extraction, parse_run=parse_run),
            session=session,
        )
    monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")
    with _client(monkeypatch, engine) as client:
        whole = _get_verification_results(client, tender_id, extraction, parse_run)
        pages = [
            _get_verification_results(
                client, tender_id, extraction, parse_run, limit=1, offset=offset
            )
            for offset in range(3)
        ]
    assert whole.status_code == 200
    body = whole.json()
    assert body["totals"] == {
        "clues": 3,
        "current": 2,
        "unordered": 0,
        "none": 1,
        "reverification_eligible": 1,
    }
    assert body["items"][0]["history"]["total"] == 110
    assert body["items"][0]["history"]["current_version"] == 55
    assert body["items"][0]["history"]["earlier_version"] == 55
    assert body["items"][0]["current_state"] == "current"
    assert body["items"][1]["current_state"] == "current"
    assert body["items"][2]["reverification_reason"] == "not_verified"
    assert [item for page in pages for item in page.json()["items"]] == body["items"]
    assert all(page.json()["totals"] == body["totals"] for page in pages)


@pytest.mark.integration
def test_verification_results_classifies_legacy_histories(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _verification_results_fixture(engine, clue_count=4)
    with Session(engine) as session, session.begin():
        _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=0, extraction=extraction, parse_run=parse_run),
            session=session,
            legacy=True,
        )
        _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=1, extraction=extraction, parse_run=parse_run),
            session=session,
            legacy=True,
        )
        _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=1, extraction=extraction, parse_run=parse_run),
            session=session,
            legacy=True,
        )
        _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=2, extraction=extraction, parse_run=parse_run),
            session=session,
            legacy=True,
        )
        _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=2, extraction=extraction, parse_run=parse_run),
            session=session,
            legacy=True,
        )
        sequenced = _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=2, extraction=extraction, parse_run=parse_run),
            session=session,
        )
        _persist_result(
            engine,
            tender_id,
            base,
            _inputs_for(base, clue_index=3, extraction=extraction, parse_run=parse_run),
            current=False,
            session=session,
            legacy=True,
        )
    monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")
    with _client(monkeypatch, engine) as client:
        response = _get_verification_results(client, tender_id, extraction, parse_run)
    assert response.status_code == 200
    first, second, third, fourth = response.json()["items"]
    assert (first["current_state"], first["current_basis"]) == ("current", "single_result")
    assert second["current_state"] == "unordered"
    assert second["current_execution"] is None
    assert second["reverification_reason"] == "current_policy_unordered"
    assert third["current_state"] == "current"
    assert third["current_basis"] == "recorded_order"
    assert third["current_execution"]["id"] == str(sequenced.id)
    assert third["history"]["unsequenced"] == 2
    assert third["reverification_eligible"] is False
    assert fourth["current_state"] == "none"
    assert fourth["reverification_reason"] == "earlier_policy_only"


@pytest.mark.integration
def test_verification_results_isolates_parse_and_extraction_runs(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _verification_results_fixture(engine)
    other_parse = parse_run.model_copy(update={"id": uuid4(), "artifact_sha256": "f" * 64})
    other_extraction = replace(extraction, id=uuid4())
    with Session(engine) as session, session.begin():
        DocumentParseRunRepository(session).add(other_parse)
        ExtractionRunRepository(session).add(other_extraction)
    _persist_result(
        engine,
        tender_id,
        base,
        _inputs_for(base, extraction=extraction, parse_run=parse_run),
    )
    _persist_result(
        engine,
        tender_id,
        base,
        _inputs_for(base, extraction=other_extraction, parse_run=parse_run),
    )
    monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")
    with _client(monkeypatch, engine) as client:
        original_parse = _get_verification_results(client, tender_id, extraction, parse_run).json()
        other_parse_body = _get_verification_results(
            client, tender_id, extraction, other_parse
        ).json()
        original_extraction = _get_verification_results(
            client, tender_id, extraction, parse_run
        ).json()
        other_extraction_body = _get_verification_results(
            client, tender_id, other_extraction, parse_run
        ).json()
    assert original_parse["items"][0]["current_state"] == "current"
    assert original_parse["items"][0]["history"]["total"] == 1
    assert other_parse_body["items"][0]["current_state"] == "none"
    assert other_parse_body["items"][0]["reverification_reason"] == "not_verified"
    assert other_parse_body["items"][0]["history"]["total"] == 0
    assert original_extraction["items"][0]["current_state"] == "current"
    assert other_extraction_body["items"][0]["current_state"] == "current"
    assert other_extraction_body["items"][0]["history"]["total"] == 1


@pytest.mark.integration
def test_verification_results_keeps_current_policy_ahead_of_later_earlier_policy(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _verification_results_fixture(engine)
    inputs = _inputs_for(base, extraction=extraction, parse_run=parse_run)
    earlier_match = SourceMatch(status=SourceMatchStatus.NOT_MATCHED)
    current_match = SourceMatch(
        status=SourceMatchStatus.UNIQUE,
        locations=(
            VerifiedLocation(
                source_document_id=inputs.source_document_id,
                parse_run_id=parse_run.id,
                parse_artifact_sha256=parse_run.artifact_sha256,
                location=EvidenceLocation(page=1, start_offset=0, end_offset=1),
                geometry_mapping=GeometryMapping.UNAVAILABLE,
            ),
        ),
    )
    selected = _persist_result(
        engine,
        tender_id,
        base,
        inputs,
        source_match=current_match,
    )
    later_earlier = _persist_result(
        engine,
        tender_id,
        base,
        inputs,
        current=False,
        source_match=earlier_match,
    )
    assert later_earlier.record_sequence > selected.record_sequence
    monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")
    with _client(monkeypatch, engine) as client:
        response = _get_verification_results(client, tender_id, extraction, parse_run)
    assert response.status_code == 200
    assert response.json()["items"][0]["current_execution"]["id"] == str(selected.id)
    assert response.json()["items"][0]["history"]["current_version"] == 1
    assert response.json()["items"][0]["history"]["earlier_version"] == 1


@pytest.mark.integration
def test_verification_results_filters_preserve_totals_and_order(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _verification_results_fixture(engine)
    _persist_result(
        engine,
        tender_id,
        base,
        _inputs_for(base, extraction=extraction, parse_run=parse_run),
    )
    monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")
    with _client(monkeypatch, engine) as client:
        all_items = _get_verification_results(client, tender_id, extraction, parse_run).json()
        current = _get_verification_results(
            client, tender_id, extraction, parse_run, current_state="current"
        ).json()
        matched = _get_verification_results(
            client, tender_id, extraction, parse_run, source_match="unassessed"
        ).json()
        eligible = _get_verification_results(
            client, tender_id, extraction, parse_run, reverification_eligible="true"
        ).json()
        repeated = _get_verification_results(client, tender_id, extraction, parse_run).json()
    assert all_items["totals"] == current["totals"] == matched["totals"] == eligible["totals"]
    assert current["total_matching"] == 1
    assert matched["total_matching"] == 1
    assert eligible["total_matching"] == 2
    assert [item["candidate"] for item in all_items["items"]] == [
        item["candidate"] for item in repeated["items"]
    ]


@pytest.mark.integration
def test_verification_results_post_reverification_is_read_only(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _create_verification_case(engine)
    inputs = base.verification.inputs.model_dump(mode="json")
    with _client(monkeypatch, engine) as client:
        first = client.post(
            f"/api/tenders/{tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
            json={"inputs": inputs},
        )
        second = client.post(
            f"/api/tenders/{tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
            json={"inputs": inputs},
        )
        assert first.status_code == second.status_code == 201
        with Session(engine) as session:
            counts_before = (
                session.scalar(select(func.count()).select_from(VerificationExecutionRecord)),
                session.scalar(select(func.count()).select_from(ReviewDecisionRecord)),
            )
        monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")
        result = _get_verification_results(client, tender_id, extraction, parse_run)
        with Session(engine) as session:
            counts_after = (
                session.scalar(select(func.count()).select_from(VerificationExecutionRecord)),
                session.scalar(select(func.count()).select_from(ReviewDecisionRecord)),
            )
    assert result.status_code == 200
    item = result.json()["items"][0]
    assert item["current_execution"]["id"] == second.json()["id"]
    assert second.json()["record_sequence"] > first.json()["record_sequence"]
    assert item["reverification_eligible"] is False
    assert counts_after == counts_before


@pytest.mark.integration
def test_verification_results_keeps_decisions_on_their_original_execution(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _create_verification_case(engine)
    endpoint = f"/api/tenders/{tender_id}/verification-executions"
    with _client(monkeypatch, engine) as client:
        earlier = client.post(
            endpoint,
            headers={"host": "localhost:8000"},
            json={"inputs": base.verification.inputs.model_dump(mode="json")},
        )
        earlier_id = earlier.json()["id"]
        decision = client.post(
            f"{endpoint}/{earlier_id}/decisions",
            headers={"host": "localhost:8000"},
            json={
                "decision": "defer",
                "rationale": "Keep the decision attached to this execution.",
                "decided_at": datetime.now(UTC).isoformat(),
            },
        )
        assert decision.status_code == 201
        decision_path = f"{endpoint}/{earlier_id}/decisions"
        effective_path = f"{endpoint}/{earlier_id}/effective-decision"
        decisions_before = client.get(decision_path, headers={"host": "localhost:8000"}).json()
        effective_before = client.get(effective_path, headers={"host": "localhost:8000"}).json()
        later = client.post(
            endpoint,
            headers={"host": "localhost:8000"},
            json={"inputs": base.verification.inputs.model_dump(mode="json")},
        )
        monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")
        results = _get_verification_results(client, tender_id, extraction, parse_run).json()
        decisions_after = client.get(decision_path, headers={"host": "localhost:8000"}).json()
        effective_after = client.get(effective_path, headers={"host": "localhost:8000"}).json()
    assert later.status_code == 201
    assert results["items"][0]["current_execution"]["id"] == later.json()["id"]
    assert results["items"][0]["history"]["decisions_on_other_executions"] == 1
    assert decisions_after == decisions_before
    assert effective_after == effective_before


@pytest.mark.integration
def test_v2_results_reverification_preserves_decision_history_and_becomes_current(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, _, extraction, parse_run, base = _verification_results_fixture(engine, clue_count=1)
    inputs = _inputs_for(base, extraction=extraction, parse_run=parse_run)
    earlier = _persist_result(engine, tender_id, base, inputs, current=False)
    assert earlier.verification.policy_version == "source-match-and-bounded-semantics-v2"
    assert earlier.verification.implementation_version == "trusted-local-verification-v2"
    endpoint = f"/api/tenders/{tender_id}/verification-executions"
    headers = {"host": "localhost:8000"}
    decision_path = f"{endpoint}/{earlier.id}/decisions"
    effective_path = f"{endpoint}/{earlier.id}/effective-decision"
    monkeypatch.setattr(DocumentParsingService, "load_artifact_bytes", lambda self, run: b"")

    resolved = SimpleNamespace(
        inputs=inputs,
        resolution=EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
        candidate=None,
        normalization=None,
        evidence={"quote": "10 units"},
        page=ParsedPage(page_number=1, text="10 units", status=ParsingStatus.SUCCESS),
        normalization_version=None,
    )
    monkeypatch.setattr(
        reconciliation_api,
        "resolve_evidence",
        lambda selected_inputs, **kwargs: (
            resolved if selected_inputs == inputs else pytest.fail("Unexpected verification inputs")
        ),
    )

    with _client(monkeypatch, engine) as client:
        decision = client.post(
            decision_path,
            headers=headers,
            json={
                "decision": "defer",
                "rationale": "Keep the earlier policy result attached to its execution.",
                "decided_at": datetime.now(UTC).isoformat(),
            },
        )
        assert decision.status_code == 201
        before = _get_verification_results(client, tender_id, extraction, parse_run).json()[
            "items"
        ][0]
        decisions_before = client.get(decision_path, headers=headers).json()
        effective_before = client.get(effective_path, headers=headers).json()

        after_post = client.post(
            endpoint,
            headers=headers,
            json={"inputs": inputs.model_dump(mode="json")},
        )
        assert after_post.status_code == 201
        after = _get_verification_results(client, tender_id, extraction, parse_run).json()["items"][
            0
        ]
        decisions_after = client.get(decision_path, headers=headers).json()
        effective_after = client.get(effective_path, headers=headers).json()

    assert before["current_state"] == "none"
    assert before["reverification_eligible"] is True
    assert before["reverification_reason"] == "earlier_policy_only"
    assert before["history"]["earlier_version"] == 1
    assert before["history"]["decisions_on_other_executions"] == 1
    assert after["current_state"] == "current"
    assert after["current_execution"]["id"] == after_post.json()["id"]
    assert after["history"]["earlier_version"] == 1
    assert after["history"]["decisions_on_other_executions"] == 1
    assert decisions_after == decisions_before
    assert effective_after == effective_before


@pytest.mark.integration
def test_corrupt_stored_verification_returns_sanitized_internal_error(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine, include_parse=False)
    marker = "R4_DISTINCTIVE_CORRUPTION_MARKER"
    with Session(engine) as session, session.begin():
        VerificationExecutionRepository(session).add(execution)
    with Session(engine) as session, session.begin():
        result = session.execute(
            update(VerificationExecutionRecord)
            .where(VerificationExecutionRecord.id == execution.id)
            .values(verification={"corruption": marker})
        )
        assert result.rowcount == 1

    with _client(monkeypatch, engine, raise_server_exceptions=False) as client:
        response = client.post(
            f"/api/tenders/{tender_id}/verification-executions/{execution.id}/decisions",
            headers={"host": "localhost:8000"},
            json={
                "decision": "defer",
                "rationale": "Review stored verification.",
                "decided_at": datetime.now(UTC).isoformat(),
            },
        )
        list_response = client.get(
            f"/api/tenders/{tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
        )

    assert response.status_code == 500
    assert response.json() == {"error": {"code": "internal_error", "message": "Request failed"}}
    assert marker not in response.text
    assert "Persisted verification snapshot is invalid" not in response.text
    assert list_response.status_code == 500
    assert list_response.json() == {
        "error": {"code": "internal_error", "message": "Request failed"}
    }
    assert marker not in list_response.text
    assert "Persisted verification snapshot is invalid" not in list_response.text


def _baseline_write_inventory(session: Session, tender_id: UUID) -> dict[str, tuple[tuple, ...]]:
    models = (
        TenderStateRecord,
        TenderStateRequirement,
        TenderStateChange,
        RequirementIdentity,
        RequirementRevision,
        RequirementRevisionEvidence,
        AmendmentOperationRecord,
        AmendmentOperationEvidence,
        AmendmentAcceptanceRecord,
        ChangeRecordORM,
        ChangeEvidence,
        EvidenceSpanRecord,
        AcceptedFactRecord,
        AcceptedFactEvidence,
        SourceDocumentRecord,
        ExtractionRunRecord,
        VerificationExecutionRecord,
        ReviewDecisionRecord,
        ReconciliationConflictRecord,
        ReviewIssueEvidence,
        ReviewIssueRecord,
    )
    return {
        model.__tablename__: tuple(
            tuple(row)
            for row in session.execute(
                select(*tuple(model.__table__.columns))
                .where(
                    model.tender_id == tender_id
                    if hasattr(model, "tender_id")
                    else model.source_document_id.in_(
                        select(SourceDocumentRecord.id).where(
                            SourceDocumentRecord.tender_id == tender_id
                        )
                    )
                )
                .order_by(*model.__table__.primary_key.columns)
            ).all()
        )
        for model in models
    }


@pytest.mark.integration
def test_verification_review_retrieval_and_cross_tender_rejection(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine, include_parse=False)
    with Session(engine) as session, session.begin():
        other_tender = Tender(id=uuid4(), title="Other tender", created_at=datetime.now(UTC))
        TenderRepository(session).add(other_tender)

    with _client(monkeypatch, engine) as client:
        with Session(engine) as session:
            before_invalid = session.scalar(
                select(func.count())
                .select_from(VerificationExecutionRecord)
                .where(VerificationExecutionRecord.tender_id == tender_id)
            )
        invalid_inputs = execution.verification.inputs.model_dump(mode="json")
        invalid_inputs["source_document_id"] = "not-a-uuid"
        invalid = client.post(
            f"/api/tenders/{tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
            json={"inputs": invalid_inputs},
        )
        assert invalid.status_code == 422
        with Session(engine) as session:
            after_invalid = session.scalar(
                select(func.count())
                .select_from(VerificationExecutionRecord)
                .where(VerificationExecutionRecord.tender_id == tender_id)
            )
        assert after_invalid == before_invalid
        created = client.post(
            f"/api/tenders/{tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
            json={"inputs": execution.verification.inputs.model_dump(mode="json")},
        )
        assert created.status_code == 201
        created_id = created.json()["id"]
        assert created.json()["record_sequence"] is not None
        assert created.json()["recorded_at"] is not None
        with Session(engine) as session:
            stored_execution = VerificationExecutionRepository(session).get(
                tender_id, UUID(created_id)
            )
        _assert_execution_response_matches(created.json(), stored_execution)
        retrieved = client.get(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}",
            headers={"host": "localhost:8000"},
        )
        assert retrieved.status_code == 200
        foreign_application = client.get(
            f"/api/tenders/{other_tender.id}/verification-executions/{execution.id}/amendment-application",
            headers={"host": "localhost:8000"},
        )
        assert foreign_application.status_code == 404
        assert foreign_application.json()["error"]["code"] == "verification_not_found"
        with Session(engine) as session:
            stored_execution = VerificationExecutionRepository(session).get(
                tender_id, UUID(created_id)
            )
        _assert_execution_response_matches(retrieved.json(), stored_execution)
        assert retrieved.json()["verification"]["resolution"]["diagnostic"] == (
            "parse_artifact_required"
        )
        decision = client.post(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}/decisions",
            headers={"host": "localhost:8000"},
            json={
                "decision": "defer",
                "rationale": "Source parse was not selected.",
                "decided_at": "not-a-datetime",
            },
        )
        assert decision.status_code == 422
        unchanged_decisions = client.get(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}/decisions",
            headers={"host": "localhost:8000"},
        )
        assert unchanged_decisions.status_code == 200
        assert unchanged_decisions.json() == []
        decision = client.post(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}/decisions",
            headers={"host": "localhost:8000"},
            json={
                "decision": "defer",
                "rationale": "Source parse was not selected.",
                "decided_at": datetime.now(UTC).isoformat(),
            },
        )
        assert decision.status_code == 201
        with Session(engine) as session:
            stored_decisions = ReviewDecisionRepository(session).history(
                tender_id, UUID(created_id)
            )
        assert decision.json() == jsonable_encoder(stored_decisions[-1])
        history = client.get(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}/decisions",
            headers={"host": "localhost:8000"},
        )
        assert history.status_code == 200
        assert len(history.json()) == 1
        assert history.json() == jsonable_encoder(stored_decisions)
        prior_effective = client.get(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}/effective-decision",
            headers={"host": "localhost:8000"},
        )
        assert prior_effective.status_code == 200
        reverified = client.post(
            f"/api/tenders/{tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
            json={"inputs": execution.verification.inputs.model_dump(mode="json")},
        )
        assert reverified.status_code == 201
        reverified_id = reverified.json()["id"]
        assert reverified_id != created_id
        assert reverified.json()["record_sequence"] > created.json()["record_sequence"]
        assert reverified.json()["recorded_at"] is not None
        new_history = client.get(
            f"/api/tenders/{tender_id}/verification-executions/{reverified_id}/decisions",
            headers={"host": "localhost:8000"},
        )
        assert new_history.status_code == 200
        assert new_history.json() == []
        unchanged_history = client.get(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}/decisions",
            headers={"host": "localhost:8000"},
        )
        assert unchanged_history.status_code == 200
        assert unchanged_history.json() == history.json()
        effective_after_reverification = client.get(
            f"/api/tenders/{tender_id}/verification-executions/{created_id}/effective-decision",
            headers={"host": "localhost:8000"},
        )
        assert effective_after_reverification.json() == prior_effective.json()
        cross_tender = client.post(
            f"/api/tenders/{other_tender.id}/verification-executions",
            headers={"host": "localhost:8000"},
            json={"inputs": execution.verification.inputs.model_dump(mode="json")},
        )
        assert cross_tender.status_code == 409
        assert cross_tender.json()["error"]["code"] == "provenance_mismatch"
        hidden = client.get(
            f"/api/tenders/{other_tender.id}/verification-executions/{created_id}",
            headers={"host": "localhost:8000"},
        )
    assert hidden.status_code == 404


@pytest.mark.integration
def test_evidence_list_is_ordered_deduplicated_and_hides_foreign_tender(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, document_id, _, _, _ = _create_verification_case(engine)
    foreign_id, foreign_document_id, _, _, _ = _create_verification_case(engine)
    evidence_a = EvidenceSpan(
        id=uuid4(),
        tender_id=tender_id,
        source_document_id=document_id,
        quote="  Café — 一\n",
        location=EvidenceLocation(page=2, section="§1", paragraph=3, start_offset=8, end_offset=16),
    )
    evidence_b = EvidenceSpan(
        id=uuid4(),
        tender_id=tender_id,
        source_document_id=document_id,
        quote="second",
        location=EvidenceLocation(page=4),
    )
    foreign = EvidenceSpan(
        id=uuid4(),
        tender_id=foreign_id,
        source_document_id=foreign_document_id,
        quote="FOREIGN_SECRET",
        location=EvidenceLocation(page=1),
    )
    with Session(engine) as session, session.begin():
        repository = EvidenceRepository(session)
        repository.add(evidence_a)
        repository.add(evidence_b)
        repository.add(foreign)
    missing = uuid4()
    with _client(monkeypatch, engine) as client:
        response = client.get(
            f"/api/tenders/{tender_id}/evidence?ids={evidence_b.id}&ids={evidence_a.id}"
            f"&ids={evidence_b.id}&ids={missing}&ids={foreign.id}",
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["evidence"]] == [
        str(evidence_b.id),
        str(evidence_a.id),
    ]
    assert response.json()["evidence"][1] == jsonable_encoder(evidence_a)
    assert response.json()["missing_ids"] == [str(missing), str(foreign.id)]
    assert "FOREIGN_SECRET" not in response.text
    assert str(foreign_document_id) not in response.text


@pytest.mark.integration
def test_evidence_list_accepts_100_ids_and_checks_tender(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, _, _, _ = _create_verification_case(engine)
    ids = [uuid4() for _ in range(100)]
    with _client(monkeypatch, engine) as client:
        accepted = client.get(
            f"/api/tenders/{tender_id}/evidence?" + "&".join(f"ids={item}" for item in ids),
            headers={"host": "localhost:8000"},
        )
        unknown_tender = client.get(
            f"/api/tenders/{uuid4()}/evidence?ids={ids[0]}",
            headers={"host": "localhost:8000"},
        )
    assert accepted.status_code == 200
    assert accepted.json() == {"evidence": [], "missing_ids": [str(item) for item in ids]}
    assert unknown_tender.status_code == 404
    assert unknown_tender.json()["error"]["code"] == "tender_not_found"


@pytest.mark.integration
def test_evidence_and_history_reads_are_read_only_and_not_capacity_gated(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, document_id, _, _, execution = _create_verification_case(engine, include_parse=False)
    evidence = EvidenceSpan(
        id=uuid4(),
        tender_id=tender_id,
        source_document_id=document_id,
        quote="stored evidence",
        location=EvidenceLocation(page=1),
    )
    with Session(engine) as session, session.begin():
        EvidenceRepository(session).add(evidence)
        VerificationExecutionRepository(session).add(execution)
    with Session(engine) as session:
        before = _baseline_write_inventory(session, tender_id)

    app = create_app(DocumentAPISettings(enabled=True))
    middleware = next(item for item in app.user_middleware if item.cls is DocumentAPIBoundary)
    capacity = BoundedSemaphore(1)
    middleware.kwargs["capacity"] = capacity
    assert capacity.acquire(blocking=False)
    try:
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            evidence_response = client.get(
                f"/api/tenders/{tender_id}/evidence?ids={evidence.id}",
                headers={"host": "localhost:8000"},
            )
            history_response = client.get(
                f"/api/tenders/{tender_id}/verification-executions",
                headers={"host": "localhost:8000"},
            )
    finally:
        capacity.release()

    with Session(engine) as session:
        after = _baseline_write_inventory(session, tender_id)
    assert evidence_response.status_code == history_response.status_code == 200
    assert evidence_response.json()["evidence"][0]["id"] == str(evidence.id)
    assert [item["id"] for item in history_response.json()] == [str(execution.id)]
    assert after == before


@pytest.mark.integration
def test_verification_execution_list_filters_orders_pages_and_matches_get(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, _, extraction, _, execution = _create_verification_case(engine, include_parse=False)
    second_run = replace(extraction, id=uuid4())
    second_inputs = execution.verification.inputs.model_copy(
        update={"extraction_run_id": second_run.id}
    )
    second_verification = execution.verification.model_copy(update={"inputs": second_inputs})
    second_policy = execution.policy.model_copy(update={"inputs": second_inputs})
    execution_b = PersistedVerificationExecution(
        uuid4(), tender_id, second_verification, second_policy
    )
    foreign_tender_id, _, _, _, foreign_execution = _create_verification_case(
        engine, include_parse=False
    )
    executions = sorted((execution, execution_b), key=lambda item: item.id)
    with Session(engine) as session, session.begin():
        ExtractionRunRepository(session).add(second_run)
        repository = VerificationExecutionRepository(session)
        for item in executions:
            repository.add(item)
        stored_foreign_execution = repository.add(foreign_execution)
    with _client(monkeypatch, engine) as client:
        base = f"/api/tenders/{tender_id}/verification-executions"
        all_items = client.get(base, headers={"host": "localhost:8000"})
        repeated = client.get(base, headers={"host": "localhost:8000"})
        first = client.get(f"{base}?limit=1", headers={"host": "localhost:8000"})
        second = client.get(f"{base}?limit=1&offset=1", headers={"host": "localhost:8000"})
        filtered = client.get(
            f"{base}?extraction_run_id={execution.verification.inputs.extraction_run_id}",
            headers={"host": "localhost:8000"},
        )
        foreign_run = client.get(
            f"{base}?extraction_run_id={foreign_execution.verification.inputs.extraction_run_id}",
            headers={"host": "localhost:8000"},
        )
        foreign_tender = client.get(
            f"/api/tenders/{foreign_tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
        )
        by_id = client.get(f"{base}/{executions[0].id}", headers={"host": "localhost:8000"})
    assert (
        all_items.status_code
        == first.status_code
        == second.status_code
        == filtered.status_code
        == foreign_run.status_code
        == foreign_tender.status_code
        == 200
    )
    assert [item["id"] for item in all_items.json()] == [str(item.id) for item in executions]
    assert repeated.json() == all_items.json()
    assert first.json() + second.json() == all_items.json()
    assert [item["id"] for item in filtered.json()] == [str(execution.id)]
    assert foreign_run.json() == []
    _assert_execution_response_matches(foreign_tender.json()[0], stored_foreign_execution)
    assert by_id.json() == all_items.json()[0]
    with Session(engine) as session:
        repository = VerificationExecutionRepository(session)
        for actual, item in zip(all_items.json(), executions, strict=True):
            _assert_execution_response_matches(actual, repository.get(tender_id, item.id))


@pytest.mark.integration
def test_verification_execution_list_empty_and_checks_tender(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    tender_id, _, _, _, _ = _create_verification_case(engine, include_parse=False)
    with _client(monkeypatch, engine) as client:
        empty = client.get(
            f"/api/tenders/{tender_id}/verification-executions",
            headers={"host": "localhost:8000"},
        )
        unknown_tender = client.get(
            f"/api/tenders/{uuid4()}/verification-executions",
            headers={"host": "localhost:8000"},
        )
    assert empty.status_code == 200
    assert empty.json() == []
    assert unknown_tender.status_code == 404
    assert unknown_tender.json()["error"]["code"] == "tender_not_found"


@pytest.mark.integration
def test_amendment_reads_reject_unknown_foreign_and_original_executions(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine, include_parse=False)
    foreign_tender_id, _, _, _, foreign_execution = _create_verification_case(
        engine, include_parse=False
    )
    with Session(engine) as session, session.begin():
        VerificationExecutionRepository(session).add(execution)
        VerificationExecutionRepository(session).add(foreign_execution)
    with _client(monkeypatch, engine) as client:
        headers = {"host": "localhost:8000"}
        results = {}
        for route in ("amendment-proposal", "amendment-blockers"):
            prefix = f"/api/tenders/{tender_id}/verification-executions"
            results[(route, "unknown_execution")] = client.get(
                f"{prefix}/{uuid4()}/{route}", headers=headers
            )
            results[(route, "foreign_execution")] = client.get(
                f"{prefix}/{foreign_execution.id}/{route}", headers=headers
            )
            results[(route, "unknown_tender")] = client.get(
                f"/api/tenders/{uuid4()}/verification-executions/{execution.id}/{route}",
                headers=headers,
            )
            results[(route, "original_execution")] = client.get(
                f"{prefix}/{execution.id}/{route}", headers=headers
            )
    for route in ("amendment-proposal", "amendment-blockers"):
        assert results[(route, "unknown_execution")].json()["error"]["code"] == (
            "verification_not_found"
        )
        assert results[(route, "foreign_execution")].json()["error"]["code"] == (
            "verification_not_found"
        )
        assert results[(route, "unknown_tender")].json()["error"]["code"] == "tender_not_found"
        assert results[(route, "original_execution")].json()["error"]["code"] == (
            "amendment_proposal_required"
        )
        assert "source_document_id" not in results[(route, "foreign_execution")].json()


@pytest.mark.integration
def test_non_requirement_metadata_approval_is_rejected_without_writes(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)
    metadata_execution = next(
        item
        for item in executions.values()
        if item.verification.inputs.candidate.collection == "metadata"
    )
    with Session(engine) as session:
        before = _baseline_write_inventory(session, request.tender_id)
    with _client(monkeypatch, engine) as client:
        response = client.post(
            f"/api/tenders/{request.tender_id}/verification-executions/"
            f"{metadata_execution.id}/decisions",
            headers={"host": "localhost:8000"},
            json={
                "decision": "accept",
                "rationale": "Unsupported category approval",
                "decided_at": datetime.now(UTC).isoformat(),
                "metadata_approval": {
                    "category": {"action": "approved", "value": "tender_metadata"}
                },
            },
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "decision_not_allowed"
    with Session(engine) as session:
        assert _baseline_write_inventory(session, request.tender_id) == before
        assert ReviewDecisionRepository(session).history(request.tender_id, metadata_execution.id)


@pytest.mark.integration
def test_baseline_api_persists_accepted_lineage_and_retrieves_state(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)

    with _client(monkeypatch, engine) as client:
        acceptance = request.acceptances[0]
        inconsistent_verification = acceptance.verification.model_copy(
            update={"source_document_id": uuid4()}
        )
        inconsistent_acceptance = acceptance.model_copy(
            update={"verification": inconsistent_verification}
        )
        inconsistent_request = request.model_copy(
            update={"acceptances": (inconsistent_acceptance,)}
        )
        invalid_baseline = client.post(
            f"/api/tenders/{request.tender_id}/baseline",
            headers={"host": "localhost:8000"},
            json={"request": inconsistent_request.model_dump(mode="json")},
        )
        assert invalid_baseline.status_code == 422
        no_baseline = client.get(
            f"/api/tenders/{request.tender_id}/state",
            headers={"host": "localhost:8000"},
        )
        assert no_baseline.status_code == 404
        initialized = client.post(
            f"/api/tenders/{request.tender_id}/baseline",
            headers={"host": "localhost:8000"},
            json={"request": request.model_dump(mode="json")},
        )
        assert initialized.status_code == 201
        assert initialized.json()["status"] == "initialized"
        current = client.get(
            f"/api/tenders/{request.tender_id}/state",
            headers={"host": "localhost:8000"},
        )
        history = client.get(
            f"/api/tenders/{request.tender_id}/history",
            headers={"host": "localhost:8000"},
        )
        assert current.status_code == history.status_code == 200
        assert current.json()["version"] == 1
        assert len(history.json()) == 1
        assert current.json()["requirements"][0]["evidence_ids"]
        with Session(engine) as session:
            stored_state = TenderStateRepository(session).get(request.tender_id)
            stored_history = [stored_state]
        assert current.json() == jsonable_encoder(stored_state)
        assert history.json() == jsonable_encoder(stored_history)
        precise_value = Decimal("12345678901234567890.12345678901234567890")
        with Session(engine) as session, session.begin():
            current_state = TenderStateRepository(session).get(request.tender_id)
            requirement = current_state.requirements[0].model_copy(
                update={"value": DecimalValue(value=precise_value)}
            )
            precise_state = current_state.model_copy(
                update={
                    "id": uuid4(),
                    "version": current_state.version + 1,
                    "requirements": (requirement,),
                }
            )
            TenderStateRepository(session).append(
                precise_state,
                {requirement.id: uuid4()},
                {requirement.id: request.source_document_id},
            )
        precise_response = client.get(
            f"/api/tenders/{request.tender_id}/state",
            headers={"host": "localhost:8000"},
        )
        assert precise_response.status_code == 200
        encoded_decimal = precise_response.json()["requirements"][0]["value"]["value"]
        assert encoded_decimal == str(precise_value)
        assert precise_response.text.count(str(precise_value)) == 1


@pytest.mark.integration
def test_textual_review_acceptance_builds_baseline_with_quote_offsets_and_lineage(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch, textual=True)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)
    with _client(monkeypatch, engine) as client:
        response = client.post(
            f"/api/tenders/{request.tender_id}/baseline",
            headers={"host": "localhost:8000"},
            json={"request": request.model_dump(mode="json")},
        )
        assert response.status_code == 201
        result = response.json()["result"]
        requirement = result["state"]["requirements"][0]
        assert requirement["value"] == {
            "kind": "text",
            "value": "Supplier will provide a staffed help desk",
        }
        lineage = next(
            item for item in result["lineage"] if item["candidate"]["collection"] == "requirements"
        )
        evidence = next(item for item in result["evidence"] if item["id"] == lineage["evidence_id"])
        assert evidence["quote"] == "Supplier will provide a staffed help desk"
        assert (evidence["location"]["start_offset"], evidence["location"]["end_offset"]) == (
            0,
            len(evidence["quote"]),
        )
        accepted = next(
            item
            for item in request.acceptances
            if item.verification.candidate.collection == "requirements"
        )
        assert lineage["verification_id"] == str(accepted.verification_id)
        assert lineage["decision_id"] == str(accepted.decision_id)


@pytest.mark.integration
def test_baseline_rejects_superseded_acceptance_without_authoritative_writes(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch, second=False)
    monkeypatch.undo()
    selected = request.acceptances[0]
    original_decision = decisions[selected.decision_id]
    decisions[selected.decision_id] = PersistedReviewDecision(
        id=original_decision.id,
        tender_id=original_decision.tender_id,
        source_document_id=original_decision.source_document_id,
        verification_execution_id=original_decision.verification_execution_id,
        decision=original_decision.decision.model_copy(
            update={
                "metadata_approval": MetadataApproval(
                    category=MetadataChoice(
                        action="approved",
                        value=ProcurementCategory.MANDATORY_REQUIREMENT,
                    ),
                    normalized=NormalizationChoice(action="unknown"),
                )
            }
        ),
    )
    persist_case(engine, request, source, run, executions, decisions)
    with Session(engine) as session, session.begin():
        accepted = ReviewDecisionRepository(session).get(request.tender_id, selected.decision_id)
        assert accepted.decision.metadata_approval is not None
        assert accepted.decision.metadata_approval.category.value == (
            ProcurementCategory.MANDATORY_REQUIREMENT
        )
        ReviewDecisionRepository(session).append(
            request.tender_id,
            selected.verification_id,
            accepted.decision.model_copy(
                update={
                    "decision": HumanDecisionKind.REJECT,
                    "metadata_approval": None,
                }
            ),
        )
    with Session(engine) as session:
        before_request_inventory = _baseline_write_inventory(session, request.tender_id)
    with _client(monkeypatch, engine) as client:
        response = client.post(
            f"/api/tenders/{request.tender_id}/baseline",
            headers={"host": "localhost:8000"},
            json={"request": request.model_dump(mode="json")},
        )
    assert response.status_code == 409
    with Session(engine) as session:
        assert _baseline_write_inventory(session, request.tender_id) == before_request_inventory
        assert (
            session.scalar(
                select(func.count())
                .select_from(TenderStateRecord)
                .where(TenderStateRecord.tender_id == request.tender_id)
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(RequirementRevision)
                .where(RequirementRevision.tender_id == request.tender_id)
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(EvidenceSpanRecord)
                .where(EvidenceSpanRecord.tender_id == request.tender_id)
            )
            == 0
        )
        assert (
            len(
                ReviewDecisionRepository(session).history(
                    request.tender_id, selected.verification_id
                )
            )
            == 2
        )


@pytest.mark.integration
def test_scalar_human_judgment_accept_establishes_baseline_without_claiming_support(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(
        monkeypatch, second=False, scalar=True
    )
    monkeypatch.undo()
    selected = request.acceptances[0]
    execution = executions[selected.verification_id]
    assert execution.policy.policy_version == "human-review-readiness-v3"
    assert execution.policy.reason == "source_matched_scalar_requires_human_judgment"
    persist_case(engine, request, source, run, executions, decisions)
    base = f"/api/tenders/{request.tender_id}"
    with _client(monkeypatch, engine) as client:
        initialized = client.post(
            f"{base}/baseline",
            headers={"host": "localhost:8000"},
            json={"request": request.model_dump(mode="json")},
        )
    assert initialized.status_code == 201
    result = initialized.json()["result"]
    (requirement,) = result["state"]["requirements"]
    assert requirement["name"] == "deadline"
    lineage = next(
        item for item in result["lineage"] if item["candidate"]["collection"] == "requirements"
    )
    assert lineage["decision_id"] == str(selected.decision_id)
    with Session(engine) as session:
        stored = VerificationExecutionRepository(session).get(
            request.tender_id, selected.verification_id
        )
        # Acceptance records human judgment; the stored assessment is never upgraded.
        assert stored.verification.semantic.status == SemanticStatus.UNSUPPORTED
        assert stored.policy.reason == "source_matched_scalar_requires_human_judgment"


@pytest.mark.integration
def test_textual_accept_reject_accept_rebuilds_baseline_from_latest_decision(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(
        monkeypatch, second=False, textual=True
    )
    monkeypatch.undo()
    selected = request.acceptances[0]
    original = decisions[selected.decision_id].decision
    assert executions[selected.verification_id].policy.reason == (
        "source_matched_text_requires_human_judgment"
    )
    persist_case(engine, request, source, run, executions, decisions)
    headers = {"host": "localhost:8000"}
    base = f"/api/tenders/{request.tender_id}"
    with _client(monkeypatch, engine) as client:
        reject = client.post(
            f"{base}/verification-executions/{selected.verification_id}/decisions",
            headers=headers,
            json={
                "decision": "reject",
                "rationale": "The textual evidence needs a different review outcome.",
                "decided_at": datetime.now(UTC).isoformat(),
            },
        )
        assert reject.status_code == 201
        with Session(engine) as session:
            before_inventory = _baseline_write_inventory(session, request.tender_id)
        before = client.post(
            f"{base}/baseline",
            headers=headers,
            json={"request": request.model_dump(mode="json")},
        )
        assert before.status_code == 409
        assert before.json()["error"]["code"] == "baseline_unavailable"
        with Session(engine) as session:
            assert _baseline_write_inventory(session, request.tender_id) == before_inventory
            for model in (TenderStateRecord, RequirementRevision, EvidenceSpanRecord):
                assert not before_inventory[model.__tablename__]

        accepted = client.post(
            f"{base}/verification-executions/{selected.verification_id}/decisions",
            headers=headers,
            json={
                "decision": "accept",
                "rationale": "Reviewed the textual requirement against the source.",
                "decided_at": datetime.now(UTC).isoformat(),
            },
        )
        assert accepted.status_code == 201
        new_request = request.model_copy(
            update={
                "acceptances": (
                    selected.model_copy(update={"decision_id": UUID(accepted.json()["id"])}),
                )
            }
        )
        initialized = client.post(
            f"{base}/baseline",
            headers=headers,
            json={"request": new_request.model_dump(mode="json")},
        )
        assert initialized.status_code == 201
        result = initialized.json()["result"]
        lineage = next(
            item for item in result["lineage"] if item["candidate"]["collection"] == "requirements"
        )
        assert lineage["decision_id"] == accepted.json()["id"]
        history = client.get(
            f"{base}/verification-executions/{selected.verification_id}/decisions",
            headers=headers,
        )
        assert history.status_code == 200
        rows = history.json()
        assert [row["decision"]["decision"] for row in rows] == ["accept", "reject", "accept"]
        assert rows[0]["decision"] == original.model_dump(mode="json")

    with Session(engine) as session:
        assert _baseline_write_inventory(session, request.tender_id) != before_inventory


@pytest.mark.integration
def test_later_rejection_preserves_existing_baseline_replay(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch, second=False)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)
    selected = request.acceptances[0]

    with _client(monkeypatch, engine) as client:
        headers = {"host": "localhost:8000"}
        path = f"/api/tenders/{request.tender_id}/baseline"
        initialized = client.post(
            path, headers=headers, json={"request": request.model_dump(mode="json")}
        )
        assert initialized.status_code == 201
        original_state = client.get(f"/api/tenders/{request.tender_id}/state", headers=headers)
        original_history = client.get(f"/api/tenders/{request.tender_id}/history", headers=headers)
        assert original_state.status_code == original_history.status_code == 200

        with Session(engine) as session, session.begin():
            accepted = ReviewDecisionRepository(session).get(
                request.tender_id, selected.decision_id
            )
            ReviewDecisionRepository(session).append(
                request.tender_id,
                selected.verification_id,
                accepted.decision.model_copy(update={"decision": HumanDecisionKind.REJECT}),
            )

        replayed_state = client.get(f"/api/tenders/{request.tender_id}/state", headers=headers)
        replayed_history = client.get(f"/api/tenders/{request.tender_id}/history", headers=headers)
        assert replayed_state.status_code == replayed_history.status_code == 200
        assert replayed_state.json() == original_state.json()
        assert replayed_history.json() == original_history.json()

        retry = client.post(
            path, headers=headers, json={"request": request.model_dump(mode="json")}
        )
        assert retry.status_code == 409
        assert client.get(f"/api/tenders/{request.tender_id}/state", headers=headers).json() == (
            original_state.json()
        )
        assert (
            client.get(f"/api/tenders/{request.tender_id}/history", headers=headers).json()
            == original_history.json()
        )


@pytest.mark.integration
def test_decision_append_serializes_with_baseline_authorization(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch, second=False)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)
    selected = request.acceptances[0]
    accepted = decisions[selected.decision_id]
    locked = Event()
    release = Event()

    def append_rejection():
        with Session(engine) as session, session.begin():
            ReviewDecisionRepository(session).append(
                request.tender_id,
                selected.verification_id,
                accepted.decision.model_copy(update={"decision": HumanDecisionKind.REJECT}),
            )
            locked.set()
            assert release.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as executor:
        writer = executor.submit(append_rejection)
        assert locked.wait(timeout=5)
        try:
            with Session(engine) as session, session.begin():
                session.execute(select(func.set_config("lock_timeout", "200ms", True)))
                with pytest.raises(OperationalError):
                    build_baseline(session, request)
        finally:
            release.set()
        writer.result(timeout=5)

    with Session(engine) as session:
        with pytest.raises(BaselineError, match="acceptance_invalid"):
            build_baseline(session, request)


@pytest.mark.integration
def test_baseline_api_requires_reviewed_conflict_selection(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch, conflict=True)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)

    with _client(monkeypatch, engine) as client:
        headers = {"host": "localhost:8000"}
        path = f"/api/tenders/{request.tender_id}/baseline"
        body = {"request": request.model_dump(mode="json")}
        conflict_response = client.post(path, headers=headers, json=body)
        assert conflict_response.status_code == 201
        assert conflict_response.json()["status"] == "conflict"
        conflict = conflict_response.json()["conflicts"][0]
        selected_input_id = conflict["inputs"][0]["input_id"]
        with Session(engine) as session:
            expected_issues = ReviewIssueRepository(session).list_unresolved(request.tender_id)
            expected_sources = SourceDocumentRepository(session).list_for_tender(
                request.tender_id, limit=100, offset=0
            )
        assert expected_issues
        issues = client.get(f"/api/tenders/{request.tender_id}/issues", headers=headers)
        assert issues.status_code == 200
        assert issues.json() == jsonable_encoder(expected_issues)
        coverage = client.get(f"/api/tenders/{request.tender_id}/coverage", headers=headers)
        assert coverage.status_code == 200
        assert coverage.json() == jsonable_encoder(
            tuple(
                DocumentCoverage(
                    source_document_id=source.id,
                    status=CoverageStatus.UNKNOWN,
                    reason="explicit_processing_selection_required",
                )
                for source in expected_sources
            )
        )
        # Idempotency requires the identical review payload, including its timestamp.
        review_payload = {
            "conflict_id": conflict["identity"],
            "action": "accept",
            "selected_input_id": selected_input_id,
            "rationale": "Reviewed the selected source evidence.",
            "decided_at": datetime.now(UTC).isoformat(),
        }
        resolution = client.post(
            f"/api/tenders/{request.tender_id}/conflicts/{conflict['identity']}/decisions",
            headers=headers,
            json={"review": review_payload},
        )
        assert resolution.status_code == 200
        assert resolution.json() == {"status": "recorded"}
        assert client.post(
            f"/api/tenders/{request.tender_id}/conflicts/{conflict['identity']}/decisions",
            headers=headers,
            json={"review": review_payload},
        ).json() == {"status": "already_recorded"}
        unresolved = client.get(f"/api/tenders/{request.tender_id}/conflicts", headers=headers)
        assert unresolved.status_code == 200
        assert unresolved.json()[0]["status"] == "resolved"
        with Session(engine) as session:
            conflict_row = session.get(ReconciliationConflictRecord, conflict["identity"])
            expected_conflict = {
                "id": conflict_row.id,
                "kind": conflict_row.kind,
                "status": conflict_row.status,
                "snapshot": conflict_row.snapshot,
            }
        assert unresolved.json() == [expected_conflict]

        initialized = client.post(
            path,
            headers=headers,
            json={
                "request": request.model_dump(mode="json"),
                "conflict_ids": [conflict["identity"]],
            },
        )
        assert initialized.status_code == 201
        assert initialized.json()["status"] == "initialized"
        state = client.get(f"/api/tenders/{request.tender_id}/state", headers=headers)
        assert state.status_code == 200
        assert len(state.json()["requirements"]) == 1
        assert state.json()["requirements"][0]["value"]["value"] == "June 1"


def _persist_amendment_api_case(engine, case):
    decision, baseline, sources, requirement, run, execution = case
    parse_ref = decision.verification_inputs.parse_artifact
    parse = ParseRun(
        id=parse_ref.run_id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256=parse_ref.artifact_sha256,
        artifact_size_bytes=1,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=decision.tender_id, title="Isolated amendment", created_at=datetime.now(UTC))
        )
        for source in sources:
            SourceDocumentRepository(session).add(source)
        EvidenceRepository(session).add(
            EvidenceSpan(
                id=requirement.evidence_ids[0],
                tender_id=decision.tender_id,
                source_document_id=sources[0].id,
                quote="Original deadline",
                location=EvidenceLocation(page=1),
            )
        )
        TenderStateRepository(session).append(
            baseline,
            {requirement.id: requirement.evidence_ids[0]},
            {requirement.id: sources[0].id},
        )
        ExtractionRunRepository(session).add(run)
        DocumentParseRunRepository(session).add(parse)
        VerificationExecutionRepository(session).add(execution)
    return decision, baseline, sources


@pytest.mark.integration
def test_tampered_server_precondition_returns_conflict_without_appending_state(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    decision, baseline, sources = _persist_amendment_api_case(
        engine, amendment_case(monkeypatch, records=True)
    )
    expected = StateReference(
        id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
    )
    headers = {"host": "localhost:8000"}
    base = f"/api/tenders/{decision.tender_id}"
    with _client(monkeypatch, engine, raise_server_exceptions=False) as client:
        initial_status = client.get(
            f"{base}/verification-executions/{decision.verification_execution_id}/amendment-application",
            headers=headers,
        )
        assert initial_status.status_code == 200
        assert initial_status.json() == {
            "verification_execution_id": str(decision.verification_execution_id),
            "status": "not_applied",
            "reason_code": None,
            "applications": [],
        }
        # B3 is a read-only lookup and must not consume the document processing slot.
        capacity = BoundedSemaphore(1)
        assert capacity.acquire(blocking=False)
        with _client(monkeypatch, engine, capacity=capacity) as capacity_client:
            held_status = capacity_client.get(
                f"{base}/verification-executions/{decision.verification_execution_id}/amendment-application",
                headers=headers,
            )
        capacity.release()
        assert held_status.status_code == 200
        disabled = TestClient(
            create_app(DocumentAPISettings(enabled=False)),
            client=("127.0.0.1", 50000),
        ).get(
            f"{base}/verification-executions/{decision.verification_execution_id}/amendment-application",
            headers=headers,
        )
        assert disabled.status_code == 404
        resolved = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": expected.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": decision.model_dump(mode="json"),
            },
        )
        assert resolved.status_code == 200
        preconditions = ApplicationPreconditions.model_validate_json(
            json.dumps(resolved.json()["preconditions"])
        )
        target = preconditions.target.model_copy(
            update={
                "current_value_sha256": (
                    ("0" if preconditions.target.current_value_sha256[0] != "0" else "1")
                    + preconditions.target.current_value_sha256[1:]
                )
            }
        )
        tampered = preconditions.model_copy(update={"target": target})
        state_before = client.get(f"{base}/state", headers=headers)
        assert state_before.status_code == 200
        with Session(engine) as session:
            state_count_before = session.scalar(
                select(func.count())
                .select_from(TenderStateRecord)
                .where(TenderStateRecord.tender_id == decision.tender_id)
            )
        response = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": expected.model_dump(mode="json"),
                "decisions": [decision.model_dump(mode="json")],
                "preconditions": [tampered.model_dump(mode="json")],
            },
        )
        assert response.status_code == 409
        assert response.json()["status"] == "precondition_failed"
        assert response.json()["reason_code"] == "target_value_mismatch"
        conflict_id = response.json()["conflict_ids"][0]
        state_after = client.get(f"{base}/state", headers=headers)
        assert state_after.json() == state_before.json()
        with Session(engine) as session:
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(TenderStateRecord)
                    .where(TenderStateRecord.tender_id == decision.tender_id)
                )
                == state_count_before
            )
            assert session.get(ReconciliationConflictRecord, conflict_id) is not None


@pytest.mark.integration
def test_amendment_api_conflict_rollback_apply_stale_and_history(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    decision, baseline, sources, requirement, run, execution = amendment_case(
        monkeypatch, records=True
    )
    monkeypatch.undo()
    parse_ref = decision.verification_inputs.parse_artifact
    parse = ParseRun(
        id=parse_ref.run_id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256=parse_ref.artifact_sha256,
        artifact_size_bytes=1,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=decision.tender_id, title="API amendment", created_at=datetime.now(UTC))
        )
        for source in sources:
            SourceDocumentRepository(session).add(source)
        EvidenceRepository(session).add(
            EvidenceSpan(
                id=requirement.evidence_ids[0],
                tender_id=decision.tender_id,
                source_document_id=sources[0].id,
                quote="Original deadline",
                location=EvidenceLocation(page=1),
            )
        )
        TenderStateRepository(session).append(
            baseline,
            {requirement.id: requirement.evidence_ids[0]},
            {requirement.id: sources[0].id},
        )
        ExtractionRunRepository(session).add(run)
        DocumentParseRunRepository(session).add(parse)
        VerificationExecutionRepository(session).add(execution)
    expected = StateReference(
        id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
    )
    with Session(engine) as session:
        revision_id = TenderStateRepository(session).revision_map(decision.tender_id, baseline.id)[
            requirement.id
        ]

    capacity = BoundedSemaphore(1)
    assert capacity.acquire(blocking=False)
    with Session(engine) as session:
        before_reads = _baseline_write_inventory(session, decision.tender_id)
    with _client(monkeypatch, engine, raise_server_exceptions=False, capacity=capacity) as client:
        base = f"/api/tenders/{decision.tender_id}"
        headers = {"host": "localhost:8000"}
        resolve_body = {
            "prior_state": expected.model_dump(mode="json"),
            "source_document_ids": [str(item.id) for item in sources],
            "decision": decision.model_dump(mode="json"),
        }
        proposal_response = client.get(
            f"{base}/verification-executions/{execution.id}/amendment-proposal",
            headers=headers,
        )
        blockers_response = client.get(
            f"{base}/verification-executions/{execution.id}/amendment-blockers",
            headers=headers,
        )
        assert proposal_response.status_code == 200
        assert proposal_response.json()["proposal_sha256"] == decision.proposal_sha256
        assert proposal_response.json()["proposal_sha256"] == proposal_fingerprint(
            AmendmentProposal.model_validate_json(json.dumps(proposal_response.json()["proposal"]))
        )
        assert proposal_response.json()["verification_inputs"] == (
            decision.verification_inputs.model_dump(mode="json")
        )
        assert blockers_response.status_code == 200
        assert blockers_response.json()["status"] == "clear"
        assert blockers_response.json()["blocking_decision_ids"] == []
        mismatched_decision = decision.model_copy(
            update={"source_document_id": uuid4()}
        ).model_dump(mode="json")
        invalid_resolution = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={**resolve_body, "decision": mismatched_decision},
        )
        assert invalid_resolution.status_code == 422
        assert invalid_resolution.json()["error"]["code"] == "validation_error"
        resolved = client.post(f"{base}/amendments/resolve", headers=headers, json=resolve_body)
        assert resolved.status_code == 200
        assert resolved.json()["status"] == "resolved"
        with Session(engine) as session:
            expected_resolved = resolve_amendment_operation(
                session,
                decision=decision,
                prior_state=baseline,
                sources=tuple(sources),
            )
        assert {
            key: value for key, value in resolved.json().items() if key != "preconditions"
        } == jsonable_encoder(expected_resolved)
        assert resolved.json()["preconditions"]["target"]["revision_id"] == str(revision_id)
        assert resolved.json()["preconditions"]["target"]["current_value_sha256"] == _value_sha(
            requirement.value
        )
        wrong_fingerprint = decision.model_copy(
            update={
                "proposal_sha256": (
                    ("0" if decision.proposal_sha256[0] != "0" else "1")
                    + decision.proposal_sha256[1:]
                )
            }
        )
        with Session(engine) as session, pytest.raises(OperationResolutionError) as mismatch:
            resolve_amendment_operation(
                session,
                decision=wrong_fingerprint,
                prior_state=baseline,
                sources=tuple(sources),
            )
        assert mismatch.value.code == "proposal_fingerprint_mismatch"
        with monkeypatch.context() as patch:
            patch.setattr(
                reconciliation_api,
                "load_amendment_proposal",
                lambda *_args, **_kwargs: (_ for _ in ()).throw(
                    OperationResolutionError("proposal_unavailable")
                ),
            )
            unavailable = client.get(
                f"{base}/verification-executions/{execution.id}/amendment-proposal",
                headers=headers,
            )
            assert unavailable.status_code == 409
            assert unavailable.json()["error"]["code"] == "amendment_proposal_unavailable"
        if expected_resolved.accepted:
            auth = expected_resolved.accepted.authorization.model_dump(mode="json")
            assert "superseded_review_decision_ids" not in auth
        unresolved_decision = AmendmentReviewDecision.model_validate_json(
            json.dumps(
                decision.model_dump(mode="json")
                | {
                    "decision": "defer",
                    "selected_target_id": None,
                    "approved_addition_name": None,
                    "metadata_approval": None,
                    "version": "amendment-review-v1",
                }
            )
        )
        unresolved_body = {**resolve_body, "decision": unresolved_decision.model_dump(mode="json")}
        unresolved_response = client.post(
            f"{base}/amendments/resolve", headers=headers, json=unresolved_body
        )
        assert unresolved_response.status_code == 200
        with Session(engine) as session:
            expected_unresolved = resolve_amendment_operation(
                session,
                decision=unresolved_decision,
                prior_state=baseline,
                sources=tuple(sources),
            )
        assert expected_unresolved.issue is not None
        assert {
            key: value
            for key, value in unresolved_response.json().items()
            if key != "preconditions"
        } == jsonable_encoder(expected_unresolved)
        assert unresolved_response.json()["preconditions"] is None
        with Session(engine) as session:
            assert _baseline_write_inventory(session, decision.tender_id) == before_reads
        accepted = resolved.json()["accepted"]
        precondition = ApplicationPreconditions.model_validate_json(
            json.dumps(resolved.json()["preconditions"])
        )
        apply_body = {
            "expected": expected.model_dump(mode="json"),
            "decisions": [decision.model_dump(mode="json")],
            "preconditions": [precondition.model_dump(mode="json")],
        }
        original_append = TenderStateRepository.append

        def fail_append(*args, **kwargs):
            raise RuntimeError("injected state append failure")

        monkeypatch.setattr(TenderStateRepository, "append", fail_append)
        rolled_back = client.post(f"{base}/amendments/apply", headers=headers, json=apply_body)
        monkeypatch.setattr(TenderStateRepository, "append", original_append)
        assert rolled_back.status_code == 500, rolled_back.text
        with Session(engine) as session:
            assert TenderStateRepository(session).get(decision.tender_id) == baseline
            assert (
                AmendmentRepository(session).get_operation(
                    decision.tender_id, accepted["operation"]["id"]
                )
                is None
            )

        applied = client.post(f"{base}/amendments/apply", headers=headers, json=apply_body)
        assert applied.status_code == 200
        assert applied.json()["status"] == "applied"
        replay = client.post(f"{base}/amendments/apply", headers=headers, json=apply_body)
        assert replay.status_code == 200
        assert replay.json()["status"] == "already_applied"
        current = client.get(f"{base}/state", headers=headers)
        history = client.get(f"{base}/history", headers=headers)
        assert current.status_code == history.status_code == 200
        assert current.json()["version"] == 2
        assert [item["version"] for item in history.json()] == [1, 2]

        with Session(engine) as session, session.begin():
            applied_state = TenderStateRepository(session).get(decision.tender_id)
            assert applied_state is not None
            revision_ids = dict(
                session.execute(
                    select(
                        TenderStateRequirement.requirement_id,
                        TenderStateRequirement.revision_id,
                    ).where(TenderStateRequirement.state_id == applied_state.id)
                ).all()
            )
            TenderStateRepository(session).append(
                applied_state.model_copy(
                    update={"id": uuid4(), "version": 3, "applied_change_ids": ()}
                ),
                revision_ids,
            )
        later_state = client.get(f"{base}/state", headers=headers)
        assert later_state.status_code == 200 and later_state.json()["version"] == 3
        exact_replay = client.post(f"{base}/amendments/apply", headers=headers, json=apply_body)
        assert exact_replay.status_code == 200
        assert exact_replay.json()["status"] == "already_applied"
        assert client.get(f"{base}/state", headers=headers).json() == later_state.json()

        stale_decision = decision.model_copy(update={"id": uuid4()})
        stale_body = {**apply_body, "decisions": [stale_decision.model_dump(mode="json")]}
        stale = client.post(f"{base}/amendments/apply", headers=headers, json=stale_body)
        assert stale.status_code == 409
        assert stale.json()["status"] == "stale_state"
        with Session(engine) as session, session.begin():
            session.execute(
                update(ExtractionRunRecord)
                .where(ExtractionRunRecord.id == run.id)
                .values(configuration={**run.configuration, "artifact_sha256": "f" * 64})
            )
        try:
            tampered_proposal = client.get(
                f"{base}/verification-executions/{execution.id}/amendment-proposal",
                headers=headers,
            )
            assert tampered_proposal.status_code == 500
            assert tampered_proposal.json()["error"]["code"] == "internal_error"
            with Session(engine) as session, pytest.raises(OperationResolutionError) as invalid_run:
                resolve_amendment_operation(
                    session,
                    decision=decision,
                    prior_state=baseline,
                    sources=tuple(sources),
                )
            assert invalid_run.value.code == "extraction_artifact_mismatch"
        finally:
            with Session(engine) as session, session.begin():
                session.execute(
                    update(ExtractionRunRecord)
                    .where(ExtractionRunRecord.id == run.id)
                    .values(configuration=run.configuration)
                )

        duplicate_decision, duplicate_baseline, _ = _persist_amendment_api_case(
            engine, amendment_case(monkeypatch, records=True)
        )
        duplicate = duplicate_decision.model_copy(update={"id": uuid4()})
        conflict = client.post(
            f"/api/tenders/{duplicate_decision.tender_id}/amendments/apply",
            headers=headers,
            json={
                "expected": StateReference(
                    id=duplicate_baseline.id,
                    version=duplicate_baseline.version,
                    as_of_order=duplicate_baseline.as_of_order,
                ).model_dump(mode="json"),
                "decisions": [
                    duplicate_decision.model_dump(mode="json"),
                    duplicate.model_dump(mode="json"),
                ],
                "preconditions": [],
            },
        )
        assert conflict.status_code == 409
        assert conflict.json()["status"] == "conflict"
        capacity.release()


@pytest.mark.integration
def test_new_decision_cannot_reapply_same_add_proposal(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    case = amendment_case(
        monkeypatch, intent=OperationKind.ADD, target=False, previous=None, records=True
    )
    monkeypatch.undo()
    decision, baseline, sources = _persist_amendment_api_case(engine, case)
    run = case[-2]
    execution = case[-1]
    expected = StateReference(
        id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
    )
    base = f"/api/tenders/{decision.tender_id}"
    headers = {"host": "localhost:8000"}
    with _client(monkeypatch, engine, raise_server_exceptions=False) as client:
        resolved = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": expected.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": decision.model_dump(mode="json"),
            },
        )
        assert resolved.status_code == 200 and resolved.json()["preconditions"] is not None
        first_body = {
            "expected": expected.model_dump(mode="json"),
            "decisions": [decision.model_dump(mode="json")],
            "preconditions": [resolved.json()["preconditions"]],
        }
        first = client.post(f"{base}/amendments/apply", headers=headers, json=first_body)
        assert first.status_code == 200 and first.json()["status"] == "applied"
        with Session(engine) as session:
            before_application_read = _baseline_write_inventory(session, decision.tender_id)
        application_status = client.get(
            f"{base}/verification-executions/{decision.verification_execution_id}/amendment-application",
            headers=headers,
        )
        assert application_status.status_code == 200
        assert application_status.json()["status"] == "applied"
        assert application_status.json()["applications"][0]["decision_id"] == str(decision.id)
        with Session(engine) as session:
            assert _baseline_write_inventory(session, decision.tender_id) == before_application_read
        second_execution_id = uuid4()
        with Session(engine) as session, session.begin():
            VerificationExecutionRepository(session).add(
                PersistedVerificationExecution(
                    second_execution_id,
                    execution.tender_id,
                    execution.verification,
                    execution.policy,
                )
            )
        before_state = client.get(f"{base}/state", headers=headers).json()
        current = StateReference.model_validate_json(
            json.dumps({key: before_state[key] for key in ("id", "version", "as_of_order")})
        )
        parse_variant_id = uuid4()
        parse_variant_sha = "e" * 64
        parse_variant_inputs = decision.verification_inputs.model_copy(
            update={
                "parse_artifact": decision.verification_inputs.parse_artifact.model_copy(
                    update={"run_id": parse_variant_id, "artifact_sha256": parse_variant_sha}
                )
            }
        )
        parse_variant_execution_id = uuid4()
        parse_variant_location = execution.verification.source_match.locations[0].model_copy(
            update={"parse_run_id": parse_variant_id, "parse_artifact_sha256": parse_variant_sha}
        )
        parse_variant_verification = execution.verification.model_copy(
            update={
                "inputs": parse_variant_inputs,
                "source_match": execution.verification.source_match.model_copy(
                    update={"locations": (parse_variant_location,)}
                ),
            }
        )
        assert (
            parse_variant_verification.inputs.source_document_id,
            parse_variant_verification.source_match.locations[0].source_document_id,
            parse_variant_verification.inputs.parse_artifact.run_id,
            parse_variant_verification.source_match.locations[0].parse_run_id,
            parse_variant_verification.inputs.parse_artifact.artifact_sha256,
            parse_variant_verification.source_match.locations[0].parse_artifact_sha256,
        ) == (
            decision.source_document_id,
            decision.source_document_id,
            parse_variant_id,
            parse_variant_id,
            parse_variant_sha,
            parse_variant_sha,
        )
        with Session(engine) as session, session.begin():
            DocumentParseRunRepository(session).add(
                ParseRun(
                    id=parse_variant_id,
                    source_document_id=decision.source_document_id,
                    source_sha256=decision.source_sha256,
                    metadata=parser_metadata(ParsingConfig()),
                    outcome=ParsingStatus.SUCCESS,
                    artifact_sha256=parse_variant_sha,
                    artifact_size_bytes=1,
                    started_at=run.started_at,
                    finished_at=run.finished_at,
                )
            )
            VerificationExecutionRepository(session).add(
                PersistedVerificationExecution(
                    parse_variant_execution_id,
                    execution.tender_id,
                    parse_variant_verification,
                    execution.policy.model_copy(update={"inputs": parse_variant_inputs}),
                )
            )
        parse_variant_status = client.get(
            f"{base}/verification-executions/{parse_variant_execution_id}/amendment-application",
            headers=headers,
        )
        assert parse_variant_status.status_code == 200
        assert parse_variant_status.json()["status"] == "applied"
        assert parse_variant_status.json()["applications"][0]["decision_id"] == str(decision.id)
        parse_variant_decision = decision.model_copy(
            update={
                "id": uuid4(),
                "verification_execution_id": parse_variant_execution_id,
                "verification_inputs": parse_variant_inputs,
                "prior_state": current,
            }
        )
        with Session(engine) as session:
            before_parse_variant_apply = _baseline_write_inventory(session, decision.tender_id)
        parse_variant_apply = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": current.model_dump(mode="json"),
                "decisions": [parse_variant_decision.model_dump(mode="json")],
                "preconditions": [],
            },
        )
        assert parse_variant_apply.status_code == 409
        assert parse_variant_apply.json()["reason_code"] == "proposal_already_applied"
        with Session(engine) as session:
            assert (
                _baseline_write_inventory(session, decision.tender_id) == before_parse_variant_apply
            )

        source_y = sources[1].model_copy(
            update={
                "id": uuid4(),
                "filename": "amendment-y.pdf",
                "content_sha256": "d" * 64,
                "amendment_order": 2,
            }
        )
        artifact_y = json.loads(json.dumps(run.result_artifact))
        artifact_y["normalization"]["source_document_id"] = str(source_y.id)
        artifact_y["normalization"]["source_sha256"] = source_y.content_sha256
        content_y = canonical_artifact_bytes(artifact_y)
        digest_y = hashlib.sha256(content_y).hexdigest()
        run_y = replace(
            run,
            id=uuid4(),
            source_document_id=source_y.id,
            source_sha256=source_y.content_sha256,
            configuration={
                **run.configuration,
                "artifact_sha256": digest_y,
                "artifact_size_bytes": len(content_y),
            },
            result_artifact=artifact_y,
        )
        parse_y_id = uuid4()
        parse_y_sha = "f" * 64
        inputs_y = decision.verification_inputs.model_copy(
            update={
                "extraction_run_id": run_y.id,
                "extraction_artifact_sha256": digest_y,
                "source_document_id": source_y.id,
                "source_sha256": source_y.content_sha256,
                "parse_artifact": decision.verification_inputs.parse_artifact.model_copy(
                    update={"run_id": parse_y_id, "artifact_sha256": parse_y_sha}
                ),
            }
        )
        location_y = execution.verification.source_match.locations[0].model_copy(
            update={
                "source_document_id": source_y.id,
                "parse_run_id": parse_y_id,
                "parse_artifact_sha256": parse_y_sha,
            }
        )
        verification_y = execution.verification.model_copy(
            update={
                "inputs": inputs_y,
                "source_match": execution.verification.source_match.model_copy(
                    update={"locations": (location_y,)}
                ),
            }
        )
        execution_y_id = uuid4()
        with Session(engine) as session, session.begin():
            SourceDocumentRepository(session).add(source_y)
            ExtractionRunRepository(session).add(run_y)
            DocumentParseRunRepository(session).add(
                ParseRun(
                    id=parse_y_id,
                    source_document_id=source_y.id,
                    source_sha256=source_y.content_sha256,
                    metadata=parser_metadata(ParsingConfig()),
                    outcome=ParsingStatus.SUCCESS,
                    artifact_sha256=parse_y_sha,
                    artifact_size_bytes=1,
                    started_at=run_y.started_at,
                    finished_at=run_y.finished_at,
                )
            )
            VerificationExecutionRepository(session).add(
                PersistedVerificationExecution(
                    execution_y_id,
                    execution.tender_id,
                    verification_y,
                    execution.policy.model_copy(update={"inputs": inputs_y}),
                )
            )
        status_y = client.get(
            f"{base}/verification-executions/{execution_y_id}/amendment-application",
            headers=headers,
        )
        assert status_y.status_code == 200
        assert status_y.json() == {
            "verification_execution_id": str(execution_y_id),
            "status": "not_applied",
            "reason_code": None,
            "applications": [],
        }
        redecided = decision.model_copy(update={"id": uuid4(), "prior_state": current})
        re_resolved = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": current.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": redecided.model_dump(mode="json"),
            },
        )
        assert re_resolved.status_code == 200
        assert re_resolved.json()["preconditions"] is not None
        with Session(engine) as session:
            before = _baseline_write_inventory(session, decision.tender_id)
        second = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": current.model_dump(mode="json"),
                "decisions": [redecided.model_dump(mode="json")],
                "preconditions": [re_resolved.json()["preconditions"]],
            },
        )
        assert second.status_code == 409, second.text
        assert second.json()["status"] == "conflict"
        assert second.json()["reason_code"] == "proposal_already_applied"
        assert second.json()["operation_ids"] == []
        assert client.get(f"{base}/state", headers=headers).json() == before_state
        with Session(engine) as session:
            assert _baseline_write_inventory(session, decision.tender_id) == before
            state = TenderStateRepository(session).get(decision.tender_id)
        assert state is not None and len(state.requirements) == len(baseline.requirements) + 1
        second_execution_decision = decision.model_copy(
            update={
                "id": uuid4(),
                "verification_execution_id": second_execution_id,
                "prior_state": current,
            }
        )
        second_execution_resolved = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": current.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": second_execution_decision.model_dump(mode="json"),
            },
        )
        assert second_execution_resolved.status_code == 200
        assert second_execution_resolved.json()["preconditions"] is not None
        second_execution_apply = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": current.model_dump(mode="json"),
                "decisions": [second_execution_decision.model_dump(mode="json")],
                "preconditions": [second_execution_resolved.json()["preconditions"]],
            },
        )
        assert second_execution_apply.status_code == 409
        assert second_execution_apply.json()["reason_code"] == "proposal_already_applied"
        run_b = replace(run, id=uuid4())
        inputs_b = decision.verification_inputs.model_copy(update={"extraction_run_id": run_b.id})
        execution_b_id = uuid4()
        verification_b = execution.verification.model_copy(update={"inputs": inputs_b})
        policy_b = execution.policy.model_copy(update={"inputs": inputs_b})
        with Session(engine) as session, session.begin():
            ExtractionRunRepository(session).add(run_b)
            VerificationExecutionRepository(session).add(
                PersistedVerificationExecution(
                    execution_b_id, execution.tender_id, verification_b, policy_b
                )
            )
        ambiguous_status = client.get(
            f"{base}/verification-executions/{execution_b_id}/amendment-application",
            headers=headers,
        )
        assert ambiguous_status.status_code == 200
        assert ambiguous_status.json()["status"] == "ambiguous"
        assert ambiguous_status.json()["reason_code"] == "application_identity_ambiguous"
        decision_b = decision.model_copy(
            update={
                "id": uuid4(),
                "verification_execution_id": execution_b_id,
                "verification_inputs": inputs_b,
                "prior_state": current,
            }
        )
        resolved_b = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": current.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": decision_b.model_dump(mode="json"),
            },
        )
        assert resolved_b.status_code == 200 and resolved_b.json()["preconditions"] is not None
        with Session(engine) as session:
            before_ambiguous_apply = _baseline_write_inventory(session, decision.tender_id)
        blocked_b = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": current.model_dump(mode="json"),
                "decisions": [decision_b.model_dump(mode="json")],
                "preconditions": [resolved_b.json()["preconditions"]],
            },
        )
        assert blocked_b.status_code == 409
        assert blocked_b.json()["reason_code"] == "application_identity_ambiguous"
        with Session(engine) as session:
            assert _baseline_write_inventory(session, decision.tender_id) == before_ambiguous_apply
        with Session(engine) as session, session.begin():
            session.execute(
                update(AmendmentAcceptanceRecord)
                .where(AmendmentAcceptanceRecord.decision_id == decision.id)
                .values(decision_snapshot={"corruption": "integrity-test"})
            )
        corrupted_read = client.get(
            f"{base}/verification-executions/{decision.verification_execution_id}/amendment-application",
            headers=headers,
        )
        assert corrupted_read.status_code == 500
        assert corrupted_read.json() == {
            "error": {"code": "internal_error", "message": "Request failed"}
        }
        assert "integrity-test" not in corrupted_read.text
        with Session(engine) as session:
            before_corrupt_apply = _baseline_write_inventory(session, decision.tender_id)
        corrupted_apply = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": current.model_dump(mode="json"),
                "decisions": [redecided.model_dump(mode="json")],
                "preconditions": [re_resolved.json()["preconditions"]],
            },
        )
        assert corrupted_apply.status_code == 500
        assert corrupted_apply.json() == {
            "error": {"code": "internal_error", "message": "Request failed"}
        }
        with Session(engine) as session:
            assert _baseline_write_inventory(session, decision.tender_id) == before_corrupt_apply


@pytest.mark.integration
def test_concurrent_new_decisions_apply_one_add_proposal_once(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    case = amendment_case(
        monkeypatch, intent=OperationKind.ADD, target=False, previous=None, records=True
    )
    monkeypatch.undo()
    decision, baseline, sources = _persist_amendment_api_case(engine, case)
    expected = StateReference(id=baseline.id, version=baseline.version, as_of_order=0)
    headers = {"host": "localhost:8000"}
    base = f"/api/tenders/{decision.tender_id}"
    decisions = [decision, decision.model_copy(update={"id": uuid4()})]
    with _client(monkeypatch, engine) as client:
        bodies = []
        for selected in decisions:
            resolved = client.post(
                f"{base}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": expected.model_dump(mode="json"),
                    "source_document_ids": [str(item.id) for item in sources],
                    "decision": selected.model_dump(mode="json"),
                },
            )
            assert resolved.status_code == 200
            bodies.append(
                {
                    "expected": expected.model_dump(mode="json"),
                    "decisions": [selected.model_dump(mode="json")],
                    "preconditions": [resolved.json()["preconditions"]],
                }
            )
        start = Event()

        def apply(body):
            assert start.wait(timeout=5)
            return client.post(f"{base}/amendments/apply", headers=headers, json=body)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(apply, body) for body in bodies]
            start.set()
            responses = [future.result(timeout=15) for future in futures]
    applied_count = sum(
        response.status_code == 200 and response.json()["status"] == "applied"
        for response in responses
    )
    assert applied_count == 1
    assert all(response.status_code in {200, 409} for response in responses)
    with Session(engine) as session:
        state = TenderStateRepository(session).get(decision.tender_id)
        versions = session.scalars(
            select(TenderStateRecord.version).where(
                TenderStateRecord.tender_id == decision.tender_id
            )
        ).all()
        assert versions == [1, 2]
        assert state is not None and len(state.requirements) == len(baseline.requirements) + 1


@pytest.mark.integration
def test_update_with_null_previous_value_cannot_be_reapplied(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    case = amendment_case(monkeypatch, intent=OperationKind.UPDATE, previous=None, records=True)
    monkeypatch.undo()
    decision, baseline, sources = _persist_amendment_api_case(engine, case)
    headers = {"host": "localhost:8000"}
    base = f"/api/tenders/{decision.tender_id}"
    with _client(monkeypatch, engine) as client:
        expected = StateReference(id=baseline.id, version=1, as_of_order=0)
        resolved = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": expected.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": decision.model_dump(mode="json"),
            },
        )
        assert resolved.status_code == 200
        first_body = {
            "expected": expected.model_dump(mode="json"),
            "decisions": [decision.model_dump(mode="json")],
            "preconditions": [resolved.json()["preconditions"]],
        }
        applied = client.post(f"{base}/amendments/apply", headers=headers, json=first_body)
        assert applied.status_code == 200 and applied.json()["status"] == "applied"
        current_data = client.get(f"{base}/state", headers=headers).json()
        current = StateReference(
            id=UUID(current_data["id"]),
            version=current_data["version"],
            as_of_order=current_data["as_of_order"],
        )
        replay = decision.model_copy(update={"id": uuid4(), "prior_state": current})
        resolved_replay = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": current.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": replay.model_dump(mode="json"),
            },
        )
        assert resolved_replay.status_code == 200
        with Session(engine) as session:
            before = _baseline_write_inventory(session, decision.tender_id)
        blocked = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": current.model_dump(mode="json"),
                "decisions": [replay.model_dump(mode="json")],
                "preconditions": [resolved_replay.json()["preconditions"]],
            },
        )
        assert blocked.status_code == 409
        assert blocked.json()["reason_code"] == "proposal_already_applied"
        assert client.get(f"{base}/state", headers=headers).json() == current_data
        with Session(engine) as session:
            assert _baseline_write_inventory(session, decision.tender_id) == before


@pytest.mark.integration
def test_distinct_candidates_in_one_run_apply_and_report_separately(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    decision, baseline, sources, requirement, run, execution = amendment_case(
        monkeypatch, intent=OperationKind.ADD, target=False, previous=None, records=True
    )
    artifact = json.loads(json.dumps(run.result_artifact))
    artifact["output"]["proposals"].append(artifact["output"]["proposals"][0])
    content = canonical_artifact_bytes(artifact)
    digest = hashlib.sha256(content).hexdigest()
    run = replace(
        run,
        result_artifact=artifact,
        configuration={
            **run.configuration,
            "artifact_sha256": digest,
            "artifact_size_bytes": len(content),
        },
    )
    first_inputs = decision.verification_inputs.model_copy(
        update={"extraction_artifact_sha256": digest}
    )
    first_execution = replace(
        execution,
        verification=execution.verification.model_copy(update={"inputs": first_inputs}),
        policy=execution.policy.model_copy(update={"inputs": first_inputs}),
    )
    first_decision = decision.model_copy(
        update={"verification_inputs": first_inputs, "verification_execution_id": execution.id}
    )
    monkeypatch.undo()
    decision, baseline, sources = _persist_amendment_api_case(
        engine, (first_decision, baseline, sources, requirement, run, first_execution)
    )
    second_inputs = first_inputs.model_copy(
        update={"candidate": first_inputs.candidate.model_copy(update={"candidate_index": 1})}
    )
    second_execution_id = uuid4()
    second_execution = replace(
        first_execution,
        id=second_execution_id,
        verification=first_execution.verification.model_copy(update={"inputs": second_inputs}),
        policy=first_execution.policy.model_copy(update={"inputs": second_inputs}),
    )
    second_decision = first_decision.model_copy(
        update={
            "id": uuid4(),
            "verification_execution_id": second_execution_id,
            "verification_inputs": second_inputs,
        }
    )
    with Session(engine) as session, session.begin():
        VerificationExecutionRepository(session).add(second_execution)

    headers = {"host": "localhost:8000"}
    base = f"/api/tenders/{decision.tender_id}"
    with _client(monkeypatch, engine) as client:
        for original_decision in (first_decision, second_decision):
            state_data = client.get(f"{base}/state", headers=headers).json()
            expected = StateReference(
                id=UUID(state_data["id"]),
                version=state_data["version"],
                as_of_order=state_data["as_of_order"],
            )
            selected = original_decision.model_copy(update={"prior_state": expected})
            resolved = client.post(
                f"{base}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": expected.model_dump(mode="json"),
                    "source_document_ids": [str(item.id) for item in sources],
                    "decision": selected.model_dump(mode="json"),
                },
            )
            assert resolved.status_code == 200 and resolved.json()["preconditions"] is not None
            applied = client.post(
                f"{base}/amendments/apply",
                headers=headers,
                json={
                    "expected": expected.model_dump(mode="json"),
                    "decisions": [selected.model_dump(mode="json")],
                    "preconditions": [resolved.json()["preconditions"]],
                },
            )
            assert applied.status_code == 200 and applied.json()["status"] == "applied"

        for selected in (first_decision, second_decision):
            status = client.get(
                f"{base}/verification-executions/{selected.verification_execution_id}/amendment-application",
                headers=headers,
            )
            assert status.status_code == 200 and status.json()["status"] == "applied"
            assert [item["decision_id"] for item in status.json()["applications"]] == [
                str(selected.id)
            ]


@pytest.mark.integration
def test_identical_add_proposal_text_from_distinct_amendment_sources_applies(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    persisted = []
    for _ in range(2):
        amendment = amendment_case(
            monkeypatch, intent=OperationKind.ADD, target=False, previous=None, records=True
        )
        monkeypatch.undo()
        persisted.append(_persist_amendment_api_case(engine, amendment))

    headers = {"host": "localhost:8000"}
    with _client(monkeypatch, engine) as client:
        for decision, baseline, sources in persisted:
            expected = StateReference(
                id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
            )
            base = f"/api/tenders/{decision.tender_id}"
            resolved = client.post(
                f"{base}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": expected.model_dump(mode="json"),
                    "source_document_ids": [str(item.id) for item in sources],
                    "decision": decision.model_dump(mode="json"),
                },
            )
            assert resolved.status_code == 200 and resolved.json()["preconditions"] is not None
            applied = client.post(
                f"{base}/amendments/apply",
                headers=headers,
                json={
                    "expected": expected.model_dump(mode="json"),
                    "decisions": [decision.model_dump(mode="json")],
                    "preconditions": [resolved.json()["preconditions"]],
                },
            )
            assert applied.status_code == 200 and applied.json()["status"] == "applied"


@pytest.mark.integration
def test_application_lookup_fails_closed_on_source_digest_mismatch(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    case = amendment_case(
        monkeypatch, intent=OperationKind.ADD, target=False, previous=None, records=True
    )
    monkeypatch.undo()
    decision, baseline, sources = _persist_amendment_api_case(engine, case)
    expected = StateReference(
        id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
    )
    headers = {"host": "localhost:8000"}
    with _client(monkeypatch, engine) as client:
        resolved = client.post(
            f"/api/tenders/{decision.tender_id}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": expected.model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": decision.model_dump(mode="json"),
            },
        )
        assert resolved.status_code == 200
        applied = client.post(
            f"/api/tenders/{decision.tender_id}/amendments/apply",
            headers=headers,
            json={
                "expected": expected.model_dump(mode="json"),
                "decisions": [decision.model_dump(mode="json")],
                "preconditions": [resolved.json()["preconditions"]],
            },
        )
        assert applied.status_code == 200

    with Session(engine) as session:
        repository = AmendmentRepository(session)
        assert (
            repository.proposal_applications(
                decision.tender_id, decision.verification_inputs
            ).status
            == "applied"
        )
        changed_digest = decision.verification_inputs.model_copy(update={"source_sha256": "f" * 64})
        assert (
            repository.proposal_applications(decision.tender_id, changed_digest).status
            == "ambiguous"
        )


@pytest.mark.integration
def test_effective_decision_read_tracks_latest_and_scopes_tender(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = baseline_case(monkeypatch, second=False)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)
    selected = request.acceptances[0]
    accepted = decisions[selected.decision_id]
    tender_id = request.tender_id
    other_tender_id, _, _, _, other_execution = _create_verification_case(
        engine, include_parse=False
    )
    none_tender_id, _, _, _, none_execution = _create_verification_case(engine, include_parse=False)
    with Session(engine) as session, session.begin():
        VerificationExecutionRepository(session).add(other_execution)
        VerificationExecutionRepository(session).add(none_execution)

    with _client(monkeypatch, engine) as client:
        headers = {"host": "localhost:8000"}
        path = (
            f"/api/tenders/{tender_id}/verification-executions/"
            f"{selected.verification_id}/effective-decision"
        )
        accepted_response = client.get(path, headers=headers)
        with Session(engine) as session, session.begin():
            ReviewDecisionRepository(session).append(
                tender_id,
                selected.verification_id,
                accepted.decision.model_copy(update={"decision": HumanDecisionKind.DEFER}),
            )
        deferred_response = client.get(path, headers=headers)
        none_response = client.get(
            f"/api/tenders/{none_tender_id}/verification-executions/"
            f"{none_execution.id}/effective-decision",
            headers=headers,
        )
        foreign_response = client.get(
            f"/api/tenders/{tender_id}/verification-executions/"
            f"{other_execution.id}/effective-decision",
            headers=headers,
        )
        missing_response = client.get(
            f"/api/tenders/{uuid4()}/verification-executions/"
            f"{selected.verification_id}/effective-decision",
            headers=headers,
        )

    assert accepted_response.status_code == 200
    assert accepted_response.json()["status"] == "effective"
    assert accepted_response.json()["decision"]["decision"]["decision"] == "accept"
    assert deferred_response.status_code == 200
    assert deferred_response.json()["status"] == "effective"
    assert deferred_response.json()["decision"]["decision"]["decision"] == "defer"
    assert none_response.status_code == 200
    assert none_response.json()["status"] == "none"
    assert foreign_response.status_code == 404
    assert foreign_response.json()["error"]["code"] == "verification_not_found"
    assert missing_response.status_code == 404
    assert missing_response.json()["error"]["code"] == "tender_not_found"

    with Session(engine) as session, session.begin():
        session.execute(
            update(ReviewDecisionRecord)
            .where(
                ReviewDecisionRecord.tender_id == tender_id,
                ReviewDecisionRecord.verification_execution_id == selected.verification_id,
            )
            .values(decision_order=None)
        )
    with _client(monkeypatch, engine) as client:
        ambiguous = client.get(path, headers={"host": "localhost:8000"})
    assert ambiguous.status_code == 200
    assert ambiguous.json()["status"] == "ambiguous"
    assert ambiguous.json()["decision"] is None


@pytest.mark.integration
def test_evidence_excerpts_place_quotes_in_parsed_text_and_hide_foreign_tender(
    migrated_schema, monkeypatch
):
    from app.parsing.models import ParsedDocument, ParsedPage
    from app.parsing.service import DocumentParsingService

    engine, _ = migrated_schema
    tender_id, document_id, _, _, _ = _create_verification_case(engine)
    foreign_id, foreign_document_id, _, _, _ = _create_verification_case(engine)
    text = "Section 4.2\nSubmit no later than 12:00 ACST.\nLate bids are rejected."
    located = EvidenceSpan(
        tender_id=tender_id,
        source_document_id=document_id,
        quote="12:00 ACST",
        location=EvidenceLocation(page=1),
    )
    off_page = EvidenceSpan(
        tender_id=tender_id,
        source_document_id=document_id,
        quote="12:00 ACST",
        location=EvidenceLocation(page=9),
    )
    other_page_cell = EvidenceSpan(
        tender_id=tender_id,
        source_document_id=document_id,
        quote="CELL_ONLY_QUOTE",
        location=EvidenceLocation(page=1),
    )
    foreign = EvidenceSpan(
        tender_id=foreign_id,
        source_document_id=foreign_document_id,
        quote="FOREIGN_SECRET",
        location=EvidenceLocation(page=1),
    )
    with Session(engine) as session, session.begin():
        repository = EvidenceRepository(session)
        for item in (located, off_page, other_page_cell, foreign):
            repository.add(item)

    def load_artifact(self, run):
        return ParsedDocument(
            source_sha256=run.source_sha256,
            metadata=run.metadata,
            status=ParsingStatus.SUCCESS,
            pages=(
                ParsedPage(page_number=1, text=text, status=ParsingStatus.SUCCESS),
                ParsedPage(
                    page_number=2,
                    text="Other page",
                    status=ParsingStatus.SUCCESS,
                    tables=(
                        ParsedTable(
                            page_number=2,
                            table_index=0,
                            bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                            row_count=1,
                            column_count=1,
                            cells=(
                                ParsedTableCell(
                                    row_index=0,
                                    column_index=0,
                                    text="CELL_ONLY_QUOTE",
                                    bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                                    status=TableCellStatus.TEXT,
                                ),
                            ),
                        ),
                    ),
                    table_extraction_status=TableExtractionStatus.SUCCESS,
                ),
            ),
        )

    monkeypatch.setattr(DocumentParsingService, "load_artifact", load_artifact)
    with _client(monkeypatch, engine) as client:
        response = client.get(
            f"/api/tenders/{tender_id}/evidence/excerpts?ids={located.id}"
            f"&ids={off_page.id}&ids={other_page_cell.id}&ids={foreign.id}",
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 200
    body = response.json()
    first, second, third = body["items"]
    assert first["filename"] == "verification.pdf"
    assert first["document_kind"] == "original"
    assert first["excerpt"]["status"] == "unique_text_match"
    excerpt = first["excerpt"]
    assert excerpt["text"][excerpt["quote_start"] : excerpt["quote_end"]] == "12:00 ACST"
    assert second["excerpt"] == {
        "status": "page_unavailable",
        "text": None,
        "quote_start": None,
        "quote_end": None,
        "truncated_before": False,
        "truncated_after": False,
    }
    assert third["excerpt"]["status"] == "quote_not_found"
    assert "table_cell" not in third["excerpt"]
    assert body["missing_ids"] == [str(foreign.id)]
    assert "FOREIGN_SECRET" not in response.text


@pytest.mark.integration
def test_baseline_table_cell_excerpt_is_relocated_without_read_writes(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    request, source, extraction, executions, decisions = baseline_case(
        monkeypatch, textual=True, table_cell_evidence=True
    )
    monkeypatch.undo()
    persist_case(engine, request, source, extraction, executions, decisions)
    evidence_quote = "Supplier will provide a staffed help desk"
    cell_text = "Supplier will provide a staffed\nhelp desk"

    def load_artifact(self, run):
        return ParsedDocument(
            source_sha256=run.source_sha256,
            metadata=run.metadata,
            status=ParsingStatus.SUCCESS,
            pages=(
                ParsedPage(
                    page_number=1,
                    text="Other page content",
                    status=ParsingStatus.SUCCESS,
                    tables=(
                        ParsedTable(
                            page_number=1,
                            table_index=0,
                            bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                            row_count=2,
                            column_count=3,
                            cells=tuple(
                                ParsedTableCell(
                                    row_index=row,
                                    column_index=column,
                                    text=cell_text if (row, column) == (1, 2) else "",
                                    bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                                    status=(
                                        TableCellStatus.TEXT
                                        if (row, column) == (1, 2)
                                        else TableCellStatus.EMPTY
                                    ),
                                )
                                for row in range(2)
                                for column in range(3)
                            ),
                        ),
                    ),
                    table_extraction_status=TableExtractionStatus.SUCCESS,
                ),
            ),
        )

    monkeypatch.setattr(DocumentParsingService, "load_artifact", load_artifact)
    with _client(monkeypatch, engine) as client:
        baseline = client.post(
            f"/api/tenders/{request.tender_id}/baseline",
            headers={"host": "localhost:8000"},
            json={"request": request.model_dump(mode="json")},
        )
        assert baseline.status_code == 201
        evidence_id = next(
            item["id"]
            for item in baseline.json()["result"]["evidence"]
            if item["quote"] == evidence_quote
        )
        with Session(engine) as session:
            before = _baseline_write_inventory(session, request.tender_id)
        response = client.get(
            f"/api/tenders/{request.tender_id}/evidence/excerpts?ids={evidence_id}",
            headers={"host": "localhost:8000"},
        )
        with Session(engine) as session:
            after = _baseline_write_inventory(session, request.tender_id)
    assert response.status_code == 200
    result = response.json()["items"][0]
    assert result["excerpt"]["status"] == "table_cell_match"
    assert result["excerpt"]["table_cell"] == {
        "table_index": 0,
        "row_index": 1,
        "column_index": 2,
        "basis": "relocated",
    }
    excerpt = result["excerpt"]
    assert excerpt["text"][excerpt["quote_start"] : excerpt["quote_end"]] == cell_text
    assert before == after


@pytest.mark.integration
def test_amendment_table_excerpt_uses_accepted_verification_parse_run(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    decision, baseline, sources, requirement, extraction, execution = amendment_case(
        monkeypatch, records=True
    )
    quote = "Deadline now June"
    location = VerifiedLocation(
        source_document_id=decision.source_document_id,
        parse_run_id=execution.verification.inputs.parse_artifact.run_id,
        parse_artifact_sha256=execution.verification.inputs.parse_artifact.artifact_sha256,
        location=EvidenceLocation(page=1),
        geometry_mapping=GeometryMapping.UNAVAILABLE,
        representation="table_cell",
        table_cell=TableCellLocation(
            table_index=0,
            row_index=0,
            column_index=0,
            start_offset=0,
            end_offset=len(quote),
            cell_bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
        ),
    )
    verification = execution.verification.model_copy(
        update={
            "source_match": execution.verification.source_match.model_copy(
                update={"locations": (location,)}
            )
        }
    )
    execution = replace(execution, verification=verification)
    monkeypatch.undo()
    decision, baseline, sources = _persist_amendment_api_case(
        engine, (decision, baseline, sources, requirement, extraction, execution)
    )

    mismatched_cell = False

    def load_artifact(self, run):
        cell_text = (
            "different verified cell text"
            if mismatched_cell and run.id == location.parse_run_id
            else quote
            if run.id == location.parse_run_id
            else "newer parse does not contain quote"
        )
        return ParsedDocument(
            source_sha256=run.source_sha256,
            metadata=run.metadata,
            status=ParsingStatus.SUCCESS,
            pages=(
                ParsedPage(
                    page_number=1,
                    text="newer flattened text" if run.id != location.parse_run_id else "old page",
                    status=ParsingStatus.SUCCESS,
                    tables=(
                        ParsedTable(
                            page_number=1,
                            table_index=0,
                            bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                            row_count=1,
                            column_count=1,
                            cells=(
                                ParsedTableCell(
                                    row_index=0,
                                    column_index=0,
                                    text=cell_text,
                                    bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                                    status=TableCellStatus.TEXT,
                                ),
                            ),
                        ),
                    ),
                    table_extraction_status=TableExtractionStatus.SUCCESS,
                ),
            ),
        )

    monkeypatch.setattr(DocumentParsingService, "load_artifact", load_artifact)
    headers = {"host": "localhost:8000"}
    base = f"/api/tenders/{decision.tender_id}"
    with _client(monkeypatch, engine) as client:
        resolved = client.post(
            f"{base}/amendments/resolve",
            headers=headers,
            json={
                "prior_state": StateReference(
                    id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
                ).model_dump(mode="json"),
                "source_document_ids": [str(item.id) for item in sources],
                "decision": decision.model_dump(mode="json"),
            },
        )
        assert resolved.status_code == 200
        applied = client.post(
            f"{base}/amendments/apply",
            headers=headers,
            json={
                "expected": StateReference(
                    id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
                ).model_dump(mode="json"),
                "decisions": [decision.model_dump(mode="json")],
                "preconditions": [resolved.json()["preconditions"]],
            },
        )
        assert applied.status_code == 200
        with Session(engine) as session, session.begin():
            newer = ParseRun(
                id=uuid4(),
                source_document_id=decision.source_document_id,
                source_sha256=decision.source_sha256,
                metadata=parser_metadata(ParsingConfig()),
                outcome=ParsingStatus.SUCCESS,
                artifact_sha256="d" * 64,
                artifact_size_bytes=1,
                started_at=extraction.started_at.replace(year=2027),
                finished_at=extraction.finished_at.replace(year=2027),
            )
            DocumentParseRunRepository(session).add(newer)
            evidence_id = session.scalar(
                select(AmendmentOperationEvidence.evidence_id).where(
                    AmendmentOperationEvidence.tender_id == decision.tender_id
                )
            )
        excerpt_url = f"{base}/evidence/excerpts?ids={evidence_id}"
        response = client.get(excerpt_url, headers=headers)
        original_get = DocumentParseRunRepository.get
        with monkeypatch.context() as patch:
            patch.setattr(
                DocumentParseRunRepository,
                "get",
                lambda repository, run_id: (
                    None if run_id == location.parse_run_id else original_get(repository, run_id)
                ),
            )
            missing_run = client.get(excerpt_url, headers=headers)
        with monkeypatch.context() as patch:

            def mismatched_sha_get(repository, run_id):
                value = original_get(repository, run_id)
                return (
                    value.model_copy(update={"artifact_sha256": "e" * 64})
                    if run_id == location.parse_run_id and value is not None
                    else value
                )

            patch.setattr(DocumentParseRunRepository, "get", mismatched_sha_get)
            mismatched_sha = client.get(excerpt_url, headers=headers)
        mismatched_cell = True
        cell_mismatch = client.get(excerpt_url, headers=headers)
        second_location = location.model_copy(
            update={"table_cell": location.table_cell.model_copy(update={"column_index": 1})}
        )
        inconsistent_verification = verification.model_copy(
            update={
                "source_match": verification.source_match.model_copy(
                    update={
                        "status": SourceMatchStatus.AMBIGUOUS,
                        "locations": (location, second_location),
                    }
                )
            }
        )
        with Session(engine) as session, session.begin():
            session.execute(
                update(VerificationExecutionRecord)
                .where(VerificationExecutionRecord.id == execution.id)
                .values(verification=inconsistent_verification.model_dump(mode="json"))
            )
        inconsistent_lineage = client.get(excerpt_url, headers=headers)
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["parse_run_id"] == str(location.parse_run_id)
    assert item["excerpt"]["table_cell"]["basis"] == "verification_lineage"
    for conservative in (missing_run, mismatched_sha, cell_mismatch, inconsistent_lineage):
        assert conservative.status_code == 200
        assert conservative.json()["items"][0]["excerpt"]["status"] == "lineage_unavailable"
    assert missing_run.json()["items"][0]["parse_run_id"] is None
    assert mismatched_sha.json()["items"][0]["parse_run_id"] is None


@pytest.mark.integration
def test_evidence_excerpts_report_missing_parse_and_share_the_capacity_gate(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id, document_id, _, _, _ = _create_verification_case(engine, include_parse=False)
    evidence = EvidenceSpan(
        tender_id=tender_id,
        source_document_id=document_id,
        quote="10 units",
        location=EvidenceLocation(page=1),
    )
    with Session(engine) as session, session.begin():
        EvidenceRepository(session).add(evidence)
    url = f"/api/tenders/{tender_id}/evidence/excerpts?ids={evidence.id}"
    with _client(monkeypatch, engine) as client:
        response = client.get(url, headers={"host": "localhost:8000"})
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["excerpt"]["status"] == "parse_unavailable"
    assert item["parse_run_id"] is None

    capacity = BoundedSemaphore(1)
    assert capacity.acquire(blocking=False)
    try:
        with _client(monkeypatch, engine, capacity=capacity) as client:
            busy = client.get(url, headers={"host": "localhost:8000"})
    finally:
        capacity.release()
    assert busy.status_code == 503
    assert busy.json()["error"]["code"] == "processing_capacity_exhausted"


@pytest.mark.integration
def test_latest_parse_run_with_artifact_skips_failed_and_older_runs(migrated_schema):
    from datetime import timedelta

    engine, _ = migrated_schema
    _, document_id, _, _, _ = _create_verification_case(engine)
    with Session(engine) as session:
        repository = DocumentParseRunRepository(session)
        (seeded,) = repository.history(document_id)
    later = seeded.started_at + timedelta(minutes=1)
    newer = seeded.model_copy(
        update={
            "id": uuid4(),
            "started_at": later,
            "finished_at": later,
            "artifact_sha256": "e" * 64,
        }
    )
    failed_at = later + timedelta(minutes=1)
    failed = seeded.model_copy(
        update={
            "id": uuid4(),
            "outcome": ParsingStatus.FAILED,
            "artifact_sha256": None,
            "artifact_size_bytes": None,
            "failure_code": "parser_error",
            "started_at": failed_at,
            "finished_at": failed_at,
        }
    )
    with Session(engine) as session, session.begin():
        DocumentParseRunRepository(session).add(newer)
        DocumentParseRunRepository(session).add(failed)
    with Session(engine) as session:
        assert DocumentParseRunRepository(session).latest_with_artifact(document_id).id == newer.id
