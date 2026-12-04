from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, date, datetime
from threading import Barrier, Event
from time import monotonic
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker
from test_analysis_api_integration import _apply_seed_second_decision, _seed_case
from test_reconciliation_operations import case as amendment_case

from app.api import analysis as analysis_api
from app.api import reconciliation as reconciliation_api
from app.api import router as api_router
from app.api.config import DocumentAPISettings
from app.db.models import (
    AmendmentAcceptanceRecord,
    AmendmentOperationRecord,
    ChangeRecordORM,
    ExtractionRunRecord,
    SourceDocumentRecord,
    TenderRecord,
    TenderStateRecord,
    VerificationExecutionRecord,
)
from app.db.repositories import (
    DocumentParseRunRepository,
    DocumentRegistrationConflict,
    EvidenceRepository,
    ExtractionRunRepository,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.documents.storage import LocalBlobStorage
from app.domain.models import (
    DocumentKind,
    EvidenceLocation,
    EvidenceSpan,
    ParseRun,
    SourceDocument,
    Tender,
    TenderState,
)
from app.main import create_app
from app.parsing.config import ParsingConfig
from app.parsing.models import ParsingStatus
from app.parsing.pdfplumber_adapter import parser_metadata
from app.reconciliation.application import BatchStatus, apply_amendment
from app.reconciliation.models import ApplicationPreconditions, TargetExpectation
from app.reconciliation.operations import (
    OperationResolutionStatus,
    resolve_amendment_operation,
)

pytest_plugins = ("test_persistence_integration",)


def _wait_for_tender_lock_wait(engine, *, minimum=1):
    deadline = monotonic() + 10
    statement = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE wait_event_type = 'Lock' AND query ILIKE '%tenders.id%' "
        "AND query ILIKE '%FOR UPDATE%'"
    )
    while monotonic() < deadline:
        with engine.connect() as connection:
            waiting = connection.scalar(statement)
        if waiting >= minimum:
            return
        Event().wait(0.05)
    pytest.fail(f"Expected at least {minimum} confirmation(s) waiting on the tender lock")


def _wait_for_tender_key_share_lock_wait(engine):
    deadline = monotonic() + 10
    statement = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE wait_event_type = 'Lock' AND query ILIKE '%tenders%' "
        "AND query ILIKE '%KEY SHARE%'"
    )
    while monotonic() < deadline:
        with engine.connect() as connection:
            if connection.scalar(statement):
                return
        Event().wait(0.05)
    pytest.fail("Expected registration to wait on the tender key-share lock")


def _client(monkeypatch, engine):
    _bind_factory(monkeypatch, engine)
    return TestClient(create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000))


def _bind_factory(monkeypatch, engine):
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(api_router, "get_session_factory", lambda: factory)
    monkeypatch.setattr(analysis_api, "get_session_factory", lambda: factory)
    monkeypatch.setattr(reconciliation_api, "get_session_factory", lambda: factory)


def _new_client():
    return TestClient(create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000))


def _tender_and_document(engine, *, kind=DocumentKind.AMENDMENT):
    tender = Tender(id=uuid4(), title="Ordering test", created_at=datetime.now(UTC))
    document = SourceDocument(
        id=uuid4(),
        tender_id=tender.id,
        kind=kind,
        filename="amendment.pdf",
        content_sha256=uuid4().hex + uuid4().hex,
        published_at=date(2026, 1, 1),
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(tender)
        SourceDocumentRepository(session).add(document)
    return tender, document


def _seed_unapplied_amendment(monkeypatch, engine, *, order=None):
    decision, baseline, sources, requirement, run, execution = amendment_case(
        monkeypatch, order=order, records=True
    )
    monkeypatch.undo()
    tender = Tender(id=decision.tender_id, title="Ordering workflow", created_at=datetime.now(UTC))
    original, amendment = sources
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(tender)
        SourceDocumentRepository(session).add(original)
        SourceDocumentRepository(session).add(amendment)
        EvidenceRepository(session).add(
            EvidenceSpan(
                id=requirement.evidence_ids[0],
                tender_id=decision.tender_id,
                source_document_id=original.id,
                quote="Original deadline",
                location=EvidenceLocation(page=1),
            )
        )
        TenderStateRepository(session).append(
            baseline,
            {requirement.id: requirement.evidence_ids[0]},
            {requirement.id: original.id},
        )
        ExtractionRunRepository(session).add(run)
        parse_ref = decision.verification_inputs.parse_artifact
        assert parse_ref is not None
        DocumentParseRunRepository(session).add(
            ParseRun(
                id=parse_ref.run_id,
                source_document_id=amendment.id,
                source_sha256=amendment.content_sha256,
                metadata=parser_metadata(ParsingConfig()),
                outcome=ParsingStatus.SUCCESS,
                artifact_sha256=parse_ref.artifact_sha256,
                artifact_size_bytes=1,
                started_at=run.started_at,
                finished_at=run.finished_at,
            )
        )
        VerificationExecutionRepository(session).add(execution)
    return tender, amendment, baseline, requirement, decision, run, execution


def _workflow_counts(session, tender_id):
    return tuple(
        session.scalar(select(func.count()).select_from(model).where(model.tender_id == tender_id))
        for model in (
            SourceDocumentRecord,
            TenderStateRecord,
            ChangeRecordORM,
            AmendmentOperationRecord,
            AmendmentAcceptanceRecord,
        )
    )


def _source_snapshot(session, tender_id, document_id):
    row = session.scalar(
        select(SourceDocumentRecord).where(
            SourceDocumentRecord.tender_id == tender_id,
            SourceDocumentRecord.id == document_id,
        )
    )
    assert row is not None
    xmin = session.scalar(
        text("SELECT xmin::text FROM source_documents WHERE id = :document_id"),
        {"document_id": document_id},
    )
    return (
        row.id,
        row.tender_id,
        row.kind,
        row.filename,
        row.content_sha256,
        row.published_at,
        row.amendment_order,
        xmin,
    )


def _record_snapshot(session, model, record_id):
    row = session.get(model, record_id)
    assert row is not None
    return tuple(getattr(row, column.key) for column in model.__table__.columns)


def _persisted_inline_decision(session, tender_id, decision):
    prior = TenderStateRepository(session).get(tender_id, decision.prior_state.version)
    assert prior is not None
    resolution = resolve_amendment_operation(
        session,
        decision=decision,
        prior_state=prior,
        sources=SourceDocumentRepository(session).list_for_tender(tender_id, limit=100),
    )
    assert resolution.accepted is not None, resolution.reason
    revision_id = TenderStateRepository(session).revision_map(tender_id, prior.id)[
        resolution.accepted.operation.target_requirement_id
    ]
    return resolution, ApplicationPreconditions(
        prior_state=decision.prior_state,
        operation_id=resolution.accepted.operation.id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        operation_sha256=resolution.accepted.operation_sha256,
        target=TargetExpectation(
            requirement_id=resolution.accepted.operation.target_requirement_id,
            revision_id=revision_id,
        ),
    )


@pytest.mark.integration
def test_amendment_order_confirmation_is_immutable_and_idempotent(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, document = _tender_and_document(engine)
    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{tender.id}/documents/{document.id}/amendment-order"
        first = client.put(url, json={"amendment_order": 1}, headers={"host": "localhost:8000"})
        with Session(engine) as session:
            confirmed_snapshot = _source_snapshot(session, tender.id, document.id)
        repeated = client.put(url, json={"amendment_order": 1}, headers={"host": "localhost:8000"})
        changed = client.put(url, json={"amendment_order": 2}, headers={"host": "localhost:8000"})

    assert first.status_code == repeated.status_code == 200
    assert first.json()["id"] == str(document.id)
    assert first.json()["content_sha256"] == document.content_sha256
    assert first.json()["filename"] == document.filename
    assert first.json()["published_at"] == "2026-01-01"
    assert first.json()["amendment_order"] == 1
    assert repeated.json() == first.json()
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "amendment_order_already_confirmed"
    with Session(engine) as session:
        assert _source_snapshot(session, tender.id, document.id) == confirmed_snapshot
        assert _workflow_counts(session, tender.id) == (1, 0, 0, 0, 0)


@pytest.mark.integration
def test_amendment_order_rejections_leave_document_unordered(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, document = _tender_and_document(engine)
    original_tender, original = _tender_and_document(engine, kind=DocumentKind.ORIGINAL)
    other_tender = Tender(id=uuid4(), title="Other tender", created_at=datetime.now(UTC))
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(other_tender)

    with _client(monkeypatch, engine) as client:
        with Session(engine) as session:
            before = {
                tender.id: _workflow_counts(session, tender.id),
                original_tender.id: _workflow_counts(session, original_tender.id),
                other_tender.id: _workflow_counts(session, other_tender.id),
            }
            source_before = {
                (tender.id, document.id): _source_snapshot(session, tender.id, document.id),
                (original_tender.id, original.id): _source_snapshot(
                    session, original_tender.id, original.id
                ),
            }
        headers = {"host": "localhost:8000"}
        not_amendment = client.put(
            f"/api/tenders/{original_tender.id}/documents/{original.id}/amendment-order",
            json={"amendment_order": 1},
            headers=headers,
        )
        with Session(engine) as session:
            assert _workflow_counts(session, original_tender.id) == before[original_tender.id]
            assert (
                _source_snapshot(session, original_tender.id, original.id)
                == source_before[(original_tender.id, original.id)]
            )
        wrong_tender = client.put(
            f"/api/tenders/{other_tender.id}/documents/{document.id}/amendment-order",
            json={"amendment_order": 1},
            headers=headers,
        )
        with Session(engine) as session:
            assert _workflow_counts(session, other_tender.id) == before[other_tender.id]
            assert _workflow_counts(session, tender.id) == before[tender.id]
            assert (
                _source_snapshot(session, tender.id, document.id)
                == source_before[(tender.id, document.id)]
            )
        missing_tender = client.put(
            f"/api/tenders/{uuid4()}/documents/{document.id}/amendment-order",
            json={"amendment_order": 1},
            headers=headers,
        )
        with Session(engine) as session:
            assert _workflow_counts(session, original_tender.id) == before[original_tender.id]
            assert _workflow_counts(session, other_tender.id) == before[other_tender.id]
            assert _workflow_counts(session, tender.id) == before[tender.id]
            assert (
                _source_snapshot(session, tender.id, document.id)
                == source_before[(tender.id, document.id)]
            )
            assert (
                _source_snapshot(session, original_tender.id, original.id)
                == source_before[(original_tender.id, original.id)]
            )

    assert not_amendment.status_code == 409
    assert not_amendment.json()["error"]["code"] == "document_not_amendment"
    assert wrong_tender.status_code == 404
    assert wrong_tender.json()["error"]["code"] == "document_not_found"
    assert missing_tender.status_code == 404
    assert missing_tender.json()["error"]["code"] == "tender_not_found"
    with Session(engine) as session:
        assert SourceDocumentRepository(session).get(tender.id, document.id).amendment_order is None
        assert {
            tender.id: _workflow_counts(session, tender.id),
            original_tender.id: _workflow_counts(session, original_tender.id),
            other_tender.id: _workflow_counts(session, other_tender.id),
        } == before


@pytest.mark.integration
def test_taken_amendment_order_is_conflict(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, occupied = _tender_and_document(engine)
    unordered = SourceDocument(
        id=uuid4(),
        tender_id=tender.id,
        kind=DocumentKind.AMENDMENT,
        filename="later.pdf",
        content_sha256=uuid4().hex + uuid4().hex,
        published_at=None,
        amendment_order=None,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).confirm_amendment_order(tender.id, occupied.id, 2)
        SourceDocumentRepository(session).add(unordered)
    with _client(monkeypatch, engine) as client:
        with Session(engine) as session:
            before = _workflow_counts(session, tender.id)
        response = client.put(
            f"/api/tenders/{tender.id}/documents/{unordered.id}/amendment-order",
            json={"amendment_order": 2},
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "amendment_order_taken"
    with Session(engine) as session:
        assert _workflow_counts(session, tender.id) == before
        assert (
            SourceDocumentRepository(session).get(tender.id, unordered.id).amendment_order is None
        )


@pytest.mark.integration
def test_order_at_or_before_applied_history_is_rejected(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, document = _tender_and_document(engine)
    with Session(engine) as session, session.begin():
        TenderStateRepository(session).append(
            TenderState(tender_id=tender.id, version=1, as_of_order=1, requirements=()), {}
        )
    with Session(engine) as session:
        history_before = TenderStateRepository(session).get(tender.id).model_dump_json()
    with _client(monkeypatch, engine) as client:
        with Session(engine) as session:
            before = _workflow_counts(session, tender.id)
        response = client.put(
            f"/api/tenders/{tender.id}/documents/{document.id}/amendment-order",
            json={"amendment_order": 1},
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "amendment_order_precedes_applied_history"
    with Session(engine) as session:
        assert _workflow_counts(session, tender.id) == before
        assert SourceDocumentRepository(session).get(tender.id, document.id).amendment_order is None
        assert TenderStateRepository(session).get(tender.id).model_dump_json() == history_before


@pytest.mark.integration
def test_unordered_amendment_apply_then_confirm_reuses_same_review_inputs(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, document, baseline, requirement, decision, run, execution = _seed_unapplied_amendment(
        monkeypatch, engine
    )
    before_document = (
        document.id,
        document.content_sha256,
        document.filename,
        document.kind,
        document.published_at,
    )
    with Session(engine) as session:
        run_before = _record_snapshot(session, ExtractionRunRecord, run.id)
        execution_before = _record_snapshot(session, VerificationExecutionRecord, execution.id)
    with Session(engine) as session:
        before = _workflow_counts(session, tender.id)
        prior = TenderStateRepository(session).get(tender.id)
        assert prior is not None
        unresolved = resolve_amendment_operation(
            session,
            decision=decision,
            prior_state=prior,
            sources=SourceDocumentRepository(session).list_for_tender(tender.id, limit=100),
        )
    with Session(engine) as session:
        blocked = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(),
        )
        assert _workflow_counts(session, tender.id) == before
    assert unresolved.status == OperationResolutionStatus.UNRESOLVED_ORDER
    assert unresolved.reason == "amendment_order_unresolved"
    assert blocked.status == BatchStatus.UNRESOLVED
    assert blocked.reason_code == "amendment_order_not_next"

    with _client(monkeypatch, engine) as client:
        response = client.put(
            f"/api/tenders/{tender.id}/documents/{document.id}/amendment-order",
            json={"amendment_order": 1},
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 200, response.text
    assert decision.verification_inputs.extraction_run_id == run.id
    assert decision.verification_execution_id == execution.id
    confirmed = response.json()
    assert (
        confirmed["id"],
        confirmed["content_sha256"],
        confirmed["filename"],
        confirmed["kind"],
        confirmed["published_at"],
    ) == (
        str(before_document[0]),
        before_document[1],
        before_document[2],
        before_document[3].value,
        before_document[4].isoformat() if before_document[4] else None,
    )
    with Session(engine) as session:
        assert _record_snapshot(session, ExtractionRunRecord, run.id) == run_before
        assert (
            _record_snapshot(session, VerificationExecutionRecord, execution.id) == execution_before
        )
        assert VerificationExecutionRepository(session).get(tender.id, execution.id) is not None
        resolution, precondition = _persisted_inline_decision(session, tender.id, decision)
    with Session(engine) as session:
        applied = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
        assert resolution.accepted is not None
    assert applied.status == BatchStatus.APPLIED, applied.reason_code
    assert applied.resulting_state is not None and applied.resulting_state.as_of_order == 1
    assert applied.resulting_state.version == baseline.version + 1
    with Session(engine) as session:
        accepted = session.scalar(
            select(AmendmentAcceptanceRecord).where(
                AmendmentAcceptanceRecord.tender_id == tender.id,
                AmendmentAcceptanceRecord.decision_id == decision.id,
            )
        )
        assert accepted is not None
        assert accepted.verification_execution_id == execution.id
        assert accepted.source_document_id == document.id
        assert accepted.operation_id == resolution.accepted.operation.id
        state = TenderStateRepository(session).get(tender.id)
        assert state is not None and state.as_of_order == 1
        assert state.requirements[0].id == requirement.id


@pytest.mark.integration
def test_apply_order_two_stays_blocked_while_order_one_is_missing(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, document, _, _, decision, _, _ = _seed_unapplied_amendment(monkeypatch, engine, order=2)
    with Session(engine) as session:
        before = _workflow_counts(session, tender.id)
        prior = TenderStateRepository(session).get(tender.id)
        assert prior is not None
        resolution = resolve_amendment_operation(
            session,
            decision=decision,
            prior_state=prior,
            sources=SourceDocumentRepository(session).list_for_tender(tender.id, limit=100),
        )
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(),
        )
        assert _workflow_counts(session, tender.id) == before
        assert SourceDocumentRepository(session).get(tender.id, document.id).amendment_order == 2
    assert resolution.status == OperationResolutionStatus.UNRESOLVED_ORDER
    assert result.status == BatchStatus.UNRESOLVED
    assert result.reason_code == "amendment_order_not_next"


@pytest.mark.integration
def test_historical_analysis_bytes_do_not_change_after_later_order_confirmation(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    _apply_seed_second_decision(engine, data)
    later = SourceDocument(
        id=uuid4(),
        tender_id=data["tender_id"],
        kind=DocumentKind.AMENDMENT,
        filename="later-unordered.pdf",
        content_sha256=uuid4().hex + uuid4().hex,
        published_at=None,
        amendment_order=None,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).add(later)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(api_router, "get_session_factory", lambda: factory)
    monkeypatch.setattr(analysis_api, "get_session_factory", lambda: factory)
    body = {
        "baseline_state_id": str(data["baseline"].id),
        "target_state_id": str(data["target_two"].id),
    }
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        headers = {"host": "localhost:8000"}
        before = client.post(
            f"/api/tenders/{data['tender_id']}/analysis", headers=headers, json=body
        )
        assert before.status_code == 200, before.text
        confirmation = client.put(
            f"/api/tenders/{data['tender_id']}/documents/{later.id}/amendment-order",
            headers=headers,
            json={"amendment_order": 2},
        )
        assert confirmation.status_code == 200, confirmation.text
        after = client.post(
            f"/api/tenders/{data['tender_id']}/analysis", headers=headers, json=body
        )
    assert after.status_code == 200, after.text
    before_body, after_body = before.json(), after.json()
    for field in (
        "findings",
        "applied_revision_events",
        "historical_issue_coverage",
        "historical_document_coverage",
        "baseline_state_id",
        "baseline_version",
        "target_state_id",
        "target_version",
        "finding_scope",
        "proposal_selection",
    ):
        assert before_body[field] == after_body[field]
    before_current = {item["source_document_id"]: item for item in before_body["current_coverage"]}
    after_current = {item["source_document_id"]: item for item in after_body["current_coverage"]}
    assert before_current[str(later.id)]["reason"] == "amendment_order_missing"
    assert after_current[str(later.id)]["reason"] == "unprocessed"

    before_summary = deepcopy(before_body["summary"])
    after_summary = deepcopy(after_body["summary"])
    assert before_summary["coverage"]["reasons"] == [
        "unknown:amendment_order_missing",
        "unknown:unprocessed",
    ]
    assert after_summary["coverage"]["reasons"] == ["unknown:unprocessed"]
    del before_summary["coverage"]["reasons"]
    del after_summary["coverage"]["reasons"]
    del before_summary["reference"]["summary_id"]
    del after_summary["reference"]["summary_id"]
    assert before_summary == after_summary
    before_body["summary"] = before_summary
    after_body["summary"] = after_summary
    before_body["current_coverage"] = [
        {**item, "reason": "unprocessed"} if item["source_document_id"] == str(later.id) else item
        for item in before_body["current_coverage"]
    ]
    assert before_body == after_body


@pytest.mark.integration
def test_confirmed_order_race_between_two_amendments_has_one_winner(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    _bind_factory(monkeypatch, engine)
    tender, first = _tender_and_document(engine)
    second = SourceDocument(
        id=uuid4(),
        tender_id=tender.id,
        kind=DocumentKind.AMENDMENT,
        filename="second.pdf",
        content_sha256=uuid4().hex + uuid4().hex,
        published_at=None,
        amendment_order=None,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).add(second)
    headers = {"host": "localhost:8000"}
    start = Barrier(3)

    def put(document):
        start.wait(timeout=10)
        with _new_client() as client:
            return client.put(
                f"/api/tenders/{tender.id}/documents/{document.id}/amendment-order",
                json={"amendment_order": 2},
                headers=headers,
            )

    pool = ThreadPoolExecutor(max_workers=2)
    try:
        with Session(engine) as lock_session, lock_session.begin():
            before = _workflow_counts(lock_session, tender.id)
            lock_session.execute(
                select(TenderRecord.id).where(TenderRecord.id == tender.id).with_for_update()
            ).scalar_one()
            futures = (pool.submit(put, first), pool.submit(put, second))
            start.wait(timeout=10)
            _wait_for_tender_lock_wait(engine, minimum=2)
        responses = [future.result(timeout=15) for future in futures]
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    assert sorted(response.status_code for response in responses) == [200, 409]
    loser = next(response for response in responses if response.status_code == 409)
    assert loser.json()["error"]["code"] == "amendment_order_taken"
    with Session(engine) as session:
        assert _workflow_counts(session, tender.id) == before
        orders = {
            row.id: row.amendment_order
            for row in session.scalars(
                select(SourceDocumentRecord).where(SourceDocumentRecord.tender_id == tender.id)
            )
        }
        assert len(orders) == 2
        for document, response in zip((first, second), responses, strict=True):
            assert orders[document.id] == (2 if response.status_code == 200 else None)


@pytest.mark.integration
def test_confirmation_and_explicit_order_registration_conflict_atomically(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    _bind_factory(monkeypatch, engine)
    tender, unordered = _tender_and_document(engine)
    registration = SourceDocument(
        id=uuid4(),
        tender_id=tender.id,
        kind=DocumentKind.AMENDMENT,
        filename="concurrent-registration.pdf",
        content_sha256=uuid4().hex + uuid4().hex,
        published_at=None,
        amendment_order=4,
    )

    def confirm_order():
        with _new_client() as client:
            return client.put(
                f"/api/tenders/{tender.id}/documents/{unordered.id}/amendment-order",
                json={"amendment_order": 4},
                headers={"host": "localhost:8000"},
            )

    registered, commit_registration = Event(), Event()
    confirmation_update_entered, release_confirmation = Event(), Event()
    original_confirm = SourceDocumentRepository.confirm_amendment_order

    def pause_before_update(repository, *args, **kwargs):
        confirmation_update_entered.set()
        assert release_confirmation.wait(timeout=15)
        return original_confirm(repository, *args, **kwargs)

    monkeypatch.setattr(SourceDocumentRepository, "confirm_amendment_order", pause_before_update)

    def hold_registration():
        with Session(engine) as session, session.begin():
            SourceDocumentRepository(session).register(registration)
            registered.set()
            assert commit_registration.wait(timeout=15)

    def register_conflicting_order():
        with Session(engine) as session, session.begin():
            SourceDocumentRepository(session).register(competing)

    pool = ThreadPoolExecutor(max_workers=2)
    try:
        # Ordering A: the uncommitted registration's FK lock makes confirmation wait.
        registration_future = pool.submit(hold_registration)
        assert registered.wait(timeout=10)
        confirmation_future = pool.submit(confirm_order)
        _wait_for_tender_lock_wait(engine)
        commit_registration.set()
        registration_future.result(timeout=15)
        confirmation = confirmation_future.result(timeout=15)
    finally:
        commit_registration.set()
        release_confirmation.set()
        pool.shutdown(wait=True, cancel_futures=True)
    assert confirmation.status_code == 409
    assert confirmation.json()["error"]["code"] == "amendment_order_taken"
    with Session(engine) as session:
        counts = _workflow_counts(session, tender.id)
        assert counts[1:] == (0, 0, 0, 0)
        assert counts[0] == 2
        unordered_after = SourceDocumentRepository(session).get(tender.id, unordered.id)
        registered_after = SourceDocumentRepository(session).get(tender.id, registration.id)
        assert unordered_after is not None and unordered_after.amendment_order is None
        assert registered_after is not None and registered_after.amendment_order == 4

    # Ordering B: confirmation owns FOR UPDATE first, so registration's FK check waits.
    competing = registration.model_copy(
        update={
            "id": uuid4(),
            "filename": "competing-registration.pdf",
            "content_sha256": uuid4().hex + uuid4().hex,
            "amendment_order": 6,
        }
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).confirm_amendment_order(tender.id, unordered.id, 5)
    confirmation_update_entered.clear()
    release_confirmation.clear()
    second_target = SourceDocument(
        id=uuid4(),
        tender_id=tender.id,
        kind=DocumentKind.AMENDMENT,
        filename="second-unordered.pdf",
        content_sha256=uuid4().hex + uuid4().hex,
        published_at=None,
        amendment_order=None,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).add(second_target)

    def confirm_second():
        with _new_client() as client:
            return client.put(
                f"/api/tenders/{tender.id}/documents/{second_target.id}/amendment-order",
                json={"amendment_order": 6},
                headers={"host": "localhost:8000"},
            )

    pool = ThreadPoolExecutor(max_workers=2)
    try:
        confirmation_future = pool.submit(confirm_second)
        assert confirmation_update_entered.wait(timeout=10)
        registration_future = pool.submit(register_conflicting_order)
        _wait_for_tender_key_share_lock_wait(engine)
        release_confirmation.set()
        confirmation = confirmation_future.result(timeout=15)
        with pytest.raises(DocumentRegistrationConflict):
            registration_future.result(timeout=15)
    finally:
        release_confirmation.set()
        pool.shutdown(wait=True, cancel_futures=True)
    assert confirmation.status_code == 200, confirmation.text
    with Session(engine) as session:
        counts = _workflow_counts(session, tender.id)
        assert counts == (3, 0, 0, 0, 0)
        confirmed_after = SourceDocumentRepository(session).get(tender.id, second_target.id)
        assert confirmed_after is not None and confirmed_after.amendment_order == 6
        assert SourceDocumentRepository(session).get(tender.id, competing.id) is None


@pytest.mark.integration
def test_confirmation_waits_for_locked_state_advance_before_chronology_check(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, document, baseline, _, _, _, _ = _seed_unapplied_amendment(monkeypatch, engine)
    writer_locked, writer_release, request_entered = Event(), Event(), Event()
    app_client = _client(monkeypatch, engine)
    original_confirm = api_router.confirm_amendment_order

    def tracked_confirm(*args, **kwargs):
        request_entered.set()
        return original_confirm(*args, **kwargs)

    monkeypatch.setattr(api_router, "confirm_amendment_order", tracked_confirm)

    def advance_state():
        with Session(engine) as session, session.begin():
            session.execute(
                select(TenderRecord.id).where(TenderRecord.id == tender.id).with_for_update()
            ).scalar_one()
            writer_locked.set()
            assert writer_release.wait(timeout=20)
            TenderStateRepository(session).append(
                TenderState(
                    tender_id=tender.id,
                    version=baseline.version + 1,
                    as_of_order=1,
                    requirements=baseline.requirements,
                ),
                TenderStateRepository(session).revision_map(tender.id, baseline.id),
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        writer = pool.submit(advance_state)
        assert writer_locked.wait(timeout=10)
        confirmation = pool.submit(
            app_client.put,
            f"/api/tenders/{tender.id}/documents/{document.id}/amendment-order",
            json={"amendment_order": 1},
            headers={"host": "localhost:8000"},
        )
        try:
            assert request_entered.wait(timeout=10)
            _wait_for_tender_lock_wait(engine)
        finally:
            writer_release.set()
        writer.result(timeout=20)
        with Session(engine) as session:
            after_advance = _workflow_counts(session, tender.id)
        response = confirmation.result(timeout=15)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "amendment_order_precedes_applied_history"
    with Session(engine) as session:
        assert _workflow_counts(session, tender.id) == after_advance
        assert TenderStateRepository(session).get(tender.id).as_of_order == 1
        assert SourceDocumentRepository(session).get(tender.id, document.id).amendment_order is None


@pytest.mark.integration
def test_confirmed_order_reupload_metadata_contract_and_atomicity(
    migrated_schema, monkeypatch, tmp_path, pdf_factory
):
    engine, _ = migrated_schema
    tender = Tender(id=uuid4(), title="Re-upload test", created_at=datetime.now(UTC))
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(tender)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(api_router, "get_session_factory", lambda: factory)
    monkeypatch.setattr(reconciliation_api, "get_session_factory", lambda: factory)
    monkeypatch.setattr(api_router, "_storage", lambda: LocalBlobStorage(tmp_path))
    content = pdf_factory()
    headers = {"host": "localhost:8000"}
    path = f"/api/tenders/{tender.id}/documents"
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        first = client.post(
            path,
            headers=headers,
            files={"file": ("amendment.pdf", content, "application/pdf")},
            data={"kind": "amendment"},
        )
        assert first.status_code == 201, first.text
        assert first.json()["amendment_order"] is None
        document_id = first.json()["id"]
        confirmed = client.put(
            f"{path}/{document_id}/amendment-order",
            headers=headers,
            json={"amendment_order": 1},
        )
        reused = client.post(
            path,
            headers=headers,
            files={"file": ("amendment.pdf", content, "application/pdf")},
            data={"kind": "amendment", "amendment_order": "1"},
        )
        no_order = client.post(
            path,
            headers=headers,
            files={"file": ("amendment.pdf", content, "application/pdf")},
            data={"kind": "amendment"},
        )
    assert confirmed.status_code == 200, confirmed.text
    assert reused.status_code == 200, reused.text
    assert reused.json()["id"] == document_id
    assert reused.json()["amendment_order"] == 1
    assert no_order.status_code == 409
    assert no_order.json()["error"]["code"] == "document_conflict"
    with Session(engine) as session:
        assert _workflow_counts(session, tender.id) == (1, 0, 0, 0, 0)


@pytest.mark.integration
def test_rejected_confirmations_preserve_all_workflow_row_counts(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, doc_a = _tender_and_document(engine)
    doc_b = SourceDocument(
        id=uuid4(),
        tender_id=tender.id,
        kind=DocumentKind.AMENDMENT,
        filename="other.pdf",
        content_sha256=uuid4().hex + uuid4().hex,
        published_at=None,
        amendment_order=None,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).add(doc_b)
        SourceDocumentRepository(session).confirm_amendment_order(tender.id, doc_a.id, 2)
    with _client(monkeypatch, engine) as client:
        with Session(engine) as session:
            before = _workflow_counts(session, tender.id)
        response = client.put(
            f"/api/tenders/{tender.id}/documents/{doc_b.id}/amendment-order",
            json={"amendment_order": 2},
            headers={"host": "localhost:8000"},
        )
        with Session(engine) as session:
            assert _workflow_counts(session, tender.id) == before
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "amendment_order_taken"
