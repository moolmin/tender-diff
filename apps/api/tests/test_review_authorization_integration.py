"""PostgreSQL coverage for explicit amendment review supersession."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from threading import Barrier, Event
from time import monotonic
from uuid import uuid4

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_amendment_ordering_integration import (
    _client,
    _persisted_inline_decision,
    _seed_unapplied_amendment,
    _workflow_counts,
)
from test_analysis_api_integration import _seed_case
from test_reconciliation_workflow_integration import _tender_write_inventory

from app.api import reconciliation as reconciliation_api
from app.api.config import DocumentAPISettings
from app.db.models import (
    AmendmentAcceptanceRecord,
    ReconciliationConflictRecord,
    RequirementRevision,
    ReviewDecisionRecord,
)
from app.db.repositories import (
    ExtractionRunRepository,
    PersistedDataIntegrityError,
    PersistedVerificationExecution,
    ReviewDecisionRepository,
    SourceDocumentRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import AmendmentDocumentExtraction
from app.main import create_app
from app.reconciliation.application import BatchStatus, apply_amendment
from app.reconciliation.models import ApplicationPreconditions, superseded_operation_fingerprint
from app.reconciliation.operations import (
    AmendmentReviewDecision,
    proposal_fingerprint,
    resolve_amendment_operation,
)
from app.verification.policy import HumanDecisionKind, HumanReviewDecision

pytest_plugins = ("test_persistence_integration",)


def _stored_decision(session, tender_id, execution, kind):
    review = HumanReviewDecision(
        decision=kind,
        rationale="Stored review decision",
        decided_at=datetime.now(UTC),
        policy=execution.policy,
        verification=execution.verification,
    )
    return ReviewDecisionRepository(session).append(tender_id, execution.id, review)


def _counts(session, tender_id):
    return _workflow_counts(session, tender_id) + (
        session.scalar(
            select(func.count())
            .select_from(ReconciliationConflictRecord)
            .where(ReconciliationConflictRecord.tender_id == tender_id)
        ),
    )


def _ready(session, tender_id, decision):
    resolution, precondition = _persisted_inline_decision(session, tender_id, decision)
    assert resolution.accepted is not None
    precondition = ApplicationPreconditions.model_validate_json(
        json.dumps(
            precondition.model_dump(mode="json")
            | {"operation_version": resolution.accepted.operation_version}
        )
    )
    return resolution, precondition


def _superseding(decision, *ids):
    return AmendmentReviewDecision.model_validate_json(
        json.dumps(
            decision.model_dump(mode="json")
            | {"supersedes_review_decision_ids": [str(item) for item in sorted(ids)]}
        )
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "kind",
    [
        pytest.param(HumanDecisionKind.REJECT, id="B1"),
        pytest.param(HumanDecisionKind.DEFER, id="B2"),
    ],
)
def test_stored_blocker_blocks_inline_accept_without_writes(monkeypatch, migrated_schema, kind):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        review_id = _stored_decision(session, tender.id, execution, kind)
    with Session(engine) as session:
        before = _counts(session, tender.id)
        stored = session.get(ReviewDecisionRecord, review_id)
        snapshot = (stored.decision, stored.decision_order)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, decision)
    with _client(monkeypatch, engine) as client:
        response = client.post(
            f"/api/tenders/{tender.id}/amendments/apply",
            headers={"host": "localhost:8000"},
            json={
                "expected": decision.prior_state.model_dump(mode="json"),
                "decisions": [decision.model_dump(mode="json")],
                "preconditions": [precondition.model_dump(mode="json")],
            },
        )
    assert response.status_code == 409
    assert response.json()["reason_code"] == "review_decision_blocks_acceptance"
    with Session(engine) as session:
        assert _counts(session, tender.id) == before
        stored = session.get(ReviewDecisionRecord, review_id)
        assert (stored.decision, stored.decision_order) == snapshot


@pytest.mark.integration
def test_explicit_supersession_persists_v3_fingerprint_and_keeps_history(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        review_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    with Session(engine) as session:
        stored = session.get(ReviewDecisionRecord, review_id)
        stored_snapshot = (stored.decision, stored.decision_order)
    decision = _superseding(decision, review_id)
    with Session(engine) as session:
        resolution, precondition = _ready(session, tender.id, decision)
    assert resolution.accepted is not None
    assert resolution.accepted.operation_version == "3"
    assert resolution.accepted.operation_sha256 == superseded_operation_fingerprint(
        resolution.accepted.operation,
        resolution.accepted.metadata,
        resolution.accepted.authorization,
    )
    v1_precondition = ApplicationPreconditions.model_validate_json(
        json.dumps(precondition.model_dump(mode="json") | {"operation_version": "1"})
    )
    with Session(engine) as session:
        mismatch = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(v1_precondition,),
        )
    assert mismatch.status == BatchStatus.PRECONDITION_FAILED
    assert mismatch.reason_code == "operation_identity_mismatch"
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert result.status == BatchStatus.APPLIED
    with Session(engine) as session:
        acceptance = session.scalar(
            select(AmendmentAcceptanceRecord).where(
                AmendmentAcceptanceRecord.tender_id == tender.id,
                AmendmentAcceptanceRecord.decision_id == decision.id,
            )
        )
        assert acceptance is not None
        assert acceptance.decision_snapshot["supersedes_review_decision_ids"] == [str(review_id)]
        assert acceptance.operation_sha256 == resolution.accepted.operation_sha256
        row = session.get(ReviewDecisionRecord, review_id)
        assert row is not None and (row.decision, row.decision_order) == stored_snapshot


@pytest.mark.integration
def test_resolve_endpoint_preserves_empty_and_superseding_authorization_json(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session:
        sources = SourceDocumentRepository(session).list_for_tender(tender.id)
    headers = {"host": "localhost:8000"}
    path = f"/api/tenders/{tender.id}/amendments/resolve"
    body = {
        "prior_state": decision.prior_state.model_dump(mode="json"),
        "source_document_ids": [str(source.id) for source in sources],
        "decision": decision.model_dump(mode="json"),
    }
    with _client(monkeypatch, engine) as client:
        ordinary = client.post(path, headers=headers, json=body)
        assert ordinary.status_code == 200
        with Session(engine) as session:
            prior_state = TenderStateRepository(session).get(tender.id)
            expected = resolve_amendment_operation(
                session, decision=decision, prior_state=prior_state, sources=tuple(sources)
            )
        assert {
            key: value for key, value in ordinary.json().items() if key != "preconditions"
        } == jsonable_encoder(expected)
        assert ordinary.json()["preconditions"] is not None
        authorization = ordinary.json()["accepted"]["authorization"]
        assert "superseded_review_decision_ids" not in authorization

        with Session(engine) as session, session.begin():
            blocker_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
        superseding = _superseding(decision, blocker_id)
        superseding_body = {**body, "decision": superseding.model_dump(mode="json")}
        response = client.post(path, headers=headers, json=superseding_body)
        assert response.status_code == 200
        with Session(engine) as session:
            prior_state = TenderStateRepository(session).get(tender.id)
            expected_superseding = resolve_amendment_operation(
                session,
                decision=superseding,
                prior_state=prior_state,
                sources=tuple(sources),
            )
        assert {
            key: value for key, value in response.json().items() if key != "preconditions"
        } == jsonable_encoder(expected_superseding)
        assert response.json()["preconditions"]["operation_version"] == "3"
        auth_ids = response.json()["accepted"]["authorization"]["superseded_review_decision_ids"]
        assert auth_ids == [str(blocker_id)]


@pytest.mark.integration
def test_stale_supersession_fails_but_current_effective_blocker_applies(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with _client(monkeypatch, engine) as client:
        initial_blockers = client.get(
            f"/api/tenders/{tender.id}/verification-executions/{execution.id}/amendment-blockers",
            headers={"host": "localhost:8000"},
        )
    assert initial_blockers.json()["status"] == "clear"
    with Session(engine) as session, session.begin():
        first = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
        second = _stored_decision(session, tender.id, execution, HumanDecisionKind.DEFER)
    stale = _superseding(decision, first)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, stale)
    with Session(engine) as session:
        before = _counts(session, tender.id)
    with Session(engine) as session:
        mismatch = apply_amendment(
            session,
            tender_id=tender.id,
            expected=stale.prior_state,
            decisions=(stale,),
            preconditions=(precondition,),
        )
    assert mismatch.reason_code == "review_supersession_mismatch"
    with _client(monkeypatch, engine) as client:
        refreshed_blockers = client.get(
            f"/api/tenders/{tender.id}/verification-executions/{execution.id}/amendment-blockers",
            headers={"host": "localhost:8000"},
        )
    assert refreshed_blockers.json()["blocking_decision_ids"] == [str(second)]
    with Session(engine) as session:
        assert _counts(session, tender.id) == before
    current = AmendmentReviewDecision.model_validate_json(
        json.dumps(
            decision.model_dump(mode="json")
            | {"id": str(uuid4()), "supersedes_review_decision_ids": [str(second)]}
        )
    )
    with Session(engine) as session:
        _, current_precondition = _ready(session, tender.id, current)
    with Session(engine) as session:
        applied = apply_amendment(
            session,
            tender_id=tender.id,
            expected=current.prior_state,
            decisions=(current,),
            preconditions=(current_precondition,),
        )
    assert applied.status == BatchStatus.APPLIED


@pytest.mark.integration
def test_supersession_without_blocker_is_unnecessary_and_ordinary_accept_still_applies(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, _ = _seed_unapplied_amendment(monkeypatch, engine, order=1)
    unnecessary = _superseding(decision, uuid4())
    with Session(engine) as session:
        _, supplied = _ready(session, tender.id, unnecessary)
    with Session(engine) as session:
        before = _counts(session, tender.id)
    with Session(engine) as session:
        rejected = apply_amendment(
            session,
            tender_id=tender.id,
            expected=unnecessary.prior_state,
            decisions=(unnecessary,),
            preconditions=(supplied,),
        )
    assert rejected.reason_code == "review_supersession_unnecessary"
    with Session(engine) as session:
        assert _counts(session, tender.id) == before
        _, precondition = _ready(session, tender.id, decision)
    with Session(engine) as session:
        applied = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert applied.status == BatchStatus.APPLIED


@pytest.mark.integration
def test_foreign_tender_decision_is_unnecessary_without_local_blocker(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender_x, _, _, _, _, _, execution_x = _seed_unapplied_amendment(monkeypatch, engine, order=1)
    tender_y, _, _, _, decision_y, _, _ = _seed_unapplied_amendment(monkeypatch, engine, order=1)
    with Session(engine) as session, session.begin():
        foreign_id = _stored_decision(session, tender_x.id, execution_x, HumanDecisionKind.REJECT)
    decision = _superseding(decision_y, foreign_id)
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=tender_y.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(),
        )
    assert result.reason_code == "review_supersession_unnecessary"


@pytest.mark.integration
def test_other_candidate_decision_is_unnecessary_when_accept_has_no_local_blocker(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    with Session(engine) as session, session.begin():
        other_candidate_id = _stored_decision(
            session, data["tender_id"], data["execution"], HumanDecisionKind.REJECT
        )
    with _client(monkeypatch, engine) as client:
        blockers = client.get(
            f"/api/tenders/{data['tender_id']}/verification-executions/"
            f"{data['decision_two'].verification_execution_id}/amendment-blockers",
            headers={"host": "localhost:8000"},
        )
        decision = data["decision_two"]
        preview = client.post(
            f"/api/tenders/{data['tender_id']}/amendments/resolve",
            headers={"host": "localhost:8000"},
            json={
                "prior_state": data["target_two"].model_dump(mode="json"),
                "source_document_ids": [str(source.id) for source in data["sources"]],
                "decision": decision.model_dump(mode="json"),
            },
        )
    assert blockers.status_code == 200
    assert blockers.json()["status"] == "clear"
    assert preview.status_code == 200
    assert preview.json()["status"] == "resolved"
    assert preview.json()["preconditions"]["target"] is None
    decision = _superseding(data["decision_two"], other_candidate_id)
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=data["tender_id"],
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(),
        )
    assert result.reason_code == "review_supersession_unnecessary"


@pytest.mark.integration
def test_other_candidate_decision_mismatches_a_local_blocker(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    with Session(engine) as session:
        same_tender_other_candidate = VerificationExecutionRepository(session).list_for_inputs(
            data["tender_id"], data["decision_two"].verification_inputs
        )[0]
    with Session(engine) as session, session.begin():
        foreign_to_candidate = _stored_decision(
            session, data["tender_id"], data["execution"], HumanDecisionKind.REJECT
        )
        local_blocker = _stored_decision(
            session,
            data["tender_id"],
            same_tender_other_candidate,
            HumanDecisionKind.DEFER,
        )
    assert local_blocker != foreign_to_candidate
    decision = _superseding(data["decision_two"], foreign_to_candidate)
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=data["tender_id"],
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(),
        )
    assert result.reason_code == "review_supersession_mismatch"


@pytest.mark.integration
def test_foreign_tender_decision_mismatches_a_local_blocker(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender_x, _, _, _, _, _, execution_x = _seed_unapplied_amendment(monkeypatch, engine, order=1)
    tender_y, _, _, _, decision_y, _, execution_y = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        foreign_id = _stored_decision(session, tender_x.id, execution_x, HumanDecisionKind.REJECT)
        _stored_decision(session, tender_y.id, execution_y, HumanDecisionKind.DEFER)
    decision = _superseding(decision_y, foreign_id)
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=tender_y.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(),
        )
    assert result.reason_code == "review_supersession_mismatch"


@pytest.mark.integration
def test_identical_verification_inputs_share_blocker_across_executions(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    second_execution = PersistedVerificationExecution(
        id=uuid4(),
        tender_id=tender.id,
        verification=execution.verification,
        policy=execution.policy,
    )
    with Session(engine) as session, session.begin():
        VerificationExecutionRepository(session).add(second_execution)
        blocker_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
        second_blocker_id = _stored_decision(
            session, tender.id, second_execution, HumanDecisionKind.DEFER
        )
    with _client(monkeypatch, engine) as client:
        response = client.get(
            f"/api/tenders/{tender.id}/verification-executions/{second_execution.id}/"
            "amendment-blockers",
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 200
    assert response.json()["status"] == "blocked"
    expected_blockers = [str(item) for item in sorted((blocker_id, second_blocker_id))]
    assert response.json()["blocking_decision_ids"] == expected_blockers
    assert [item["id"] for item in response.json()["blocking_decisions"]] == expected_blockers
    bound_to_second = AmendmentReviewDecision.model_validate_json(
        json.dumps(
            decision.model_dump(mode="json")
            | {"verification_execution_id": str(second_execution.id)}
        )
    )
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, bound_to_second)
    with Session(engine) as session:
        blocked = apply_amendment(
            session,
            tender_id=tender.id,
            expected=bound_to_second.prior_state,
            decisions=(bound_to_second,),
            preconditions=(precondition,),
        )
    assert blocked.reason_code == "review_decision_blocks_acceptance"
    decision = _superseding(bound_to_second, blocker_id, second_blocker_id)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, decision)
    with Session(engine) as session:
        applied = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert applied.status == BatchStatus.APPLIED
    with _client(monkeypatch, engine) as client:
        historical = client.get(
            f"/api/tenders/{tender.id}/verification-executions/{second_execution.id}/"
            "amendment-blockers",
            headers={"host": "localhost:8000"},
        )
    assert historical.status_code == 200
    assert historical.json()["blocking_decision_ids"] == expected_blockers


@pytest.mark.integration
def test_legacy_unordered_history_is_ambiguous_until_new_ordered_decision(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        legacy_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    with Session(engine) as session, session.begin():
        session.execute(
            update(ReviewDecisionRecord)
            .where(ReviewDecisionRecord.id == legacy_id)
            .values(decision_order=None)
        )
    with _client(monkeypatch, engine) as client:
        ambiguous = client.get(
            f"/api/tenders/{tender.id}/verification-executions/{execution.id}/amendment-blockers",
            headers={"host": "localhost:8000"},
        )
    assert ambiguous.status_code == 200
    assert ambiguous.json() == {
        "verification_execution_id": str(execution.id),
        "status": "ambiguous",
        "reason_code": "review_history_ambiguous",
        "blocking_decision_ids": None,
        "blocking_decisions": None,
    }
    for candidate in (decision, _superseding(decision, legacy_id)):
        with Session(engine) as session:
            _, precondition = _ready(session, tender.id, candidate)
        with Session(engine) as session:
            result = apply_amendment(
                session,
                tender_id=tender.id,
                expected=candidate.prior_state,
                decisions=(candidate,),
                preconditions=(precondition,),
            )
        assert result.reason_code == "review_history_ambiguous"
    with Session(engine) as session, session.begin():
        ordered_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.DEFER)
    decision = _superseding(decision, ordered_id)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, decision)
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert result.status == BatchStatus.APPLIED


@pytest.mark.integration
def test_corrupt_stored_review_decision_surfaces_as_integrity_failure(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        stored_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    with Session(engine) as session, session.begin():
        session.execute(
            update(ReviewDecisionRecord)
            .where(ReviewDecisionRecord.id == stored_id)
            .values(decision={"decision": "not-a-decision"})
        )
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(reconciliation_api, "get_session_factory", lambda: factory)
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)),
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as client:
        corrupted = client.get(
            f"/api/tenders/{tender.id}/verification-executions/{execution.id}/amendment-blockers",
            headers={"host": "localhost:8000"},
        )
    assert corrupted.status_code == 500
    assert corrupted.json() == {"error": {"code": "internal_error", "message": "Request failed"}}
    candidate = _superseding(decision, stored_id)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, candidate)
        before = _counts(session, tender.id)
    with Session(engine) as session, pytest.raises(PersistedDataIntegrityError):
        apply_amendment(
            session,
            tender_id=tender.id,
            expected=candidate.prior_state,
            decisions=(candidate,),
            preconditions=(precondition,),
        )
    with Session(engine) as session:
        assert _counts(session, tender.id) == before


@pytest.mark.integration
def test_reapplication_stays_idempotent_after_later_review_decision(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        blocker_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    decision = _superseding(decision, blocker_id)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, decision)
    with Session(engine) as session:
        applied = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert applied.status == BatchStatus.APPLIED
    with Session(engine) as session:
        repeated = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert repeated.status == BatchStatus.ALREADY_APPLIED
    assert repeated.reason_code == "decision_in_history"
    with Session(engine) as session:
        stale = apply_amendment(
            session,
            tender_id=tender.id,
            expected=applied.resulting_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    # The operation remains bound to its original prior state.
    assert stale.status == BatchStatus.UNRESOLVED
    assert stale.reason_code == "stale_prior_state"
    with Session(engine) as session, session.begin():
        _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    with Session(engine) as session:
        before = _counts(session, tender.id)
    with Session(engine) as session:
        repeated = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert repeated.status == BatchStatus.ALREADY_APPLIED
    with Session(engine) as session:
        assert _counts(session, tender.id) == before


@pytest.mark.integration
def test_concurrent_identical_amendment_applications_append_one_version(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, _ = _seed_unapplied_amendment(monkeypatch, engine, order=1)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, decision)
    barrier = Barrier(2)

    def apply_once():
        barrier.wait(timeout=10)
        with Session(engine) as session:
            return apply_amendment(
                session,
                tender_id=tender.id,
                expected=decision.prior_state,
                decisions=(decision,),
                preconditions=(precondition,),
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(apply_once), pool.submit(apply_once)]
        outcomes = [item.result(timeout=20) for item in results]
    assert sorted(item.status for item in outcomes) == sorted(
        (BatchStatus.APPLIED, BatchStatus.ALREADY_APPLIED)
    )
    with Session(engine) as session:
        assert TenderStateRepository(session).get(tender.id).version == 2


@pytest.mark.integration
def test_historical_analysis_is_unchanged_by_later_review_decision(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    tender, _, baseline, _, decision, run, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, decision)
    with Session(engine) as session:
        applied = apply_amendment(
            session,
            tender_id=tender.id,
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert applied.resulting_state is not None
    payload = {
        "baseline_state_id": str(baseline.id),
        "target_state_id": str(applied.resulting_state.id),
        "proposal_artifact_run_ids": [str(run.id)],
    }
    with _client(monkeypatch, engine) as client:
        before = client.post(
            f"/api/tenders/{tender.id}/analysis",
            headers={"host": "localhost:8000"},
            json=payload,
        )
    assert before.status_code == 200, before.text
    with Session(engine) as session, session.begin():
        _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    with _client(monkeypatch, engine) as client:
        after = client.post(
            f"/api/tenders/{tender.id}/analysis",
            headers={"host": "localhost:8000"},
            json=payload,
        )
    assert after.status_code == 200, after.text
    assert after.json() == before.json()


@pytest.mark.integration
def test_superseding_metadata_operation_preserves_metadata_and_still_requires_it(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, requirement, decision, run, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        blocker_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    metadata_decision = AmendmentReviewDecision.model_validate_json(
        json.dumps(
            decision.model_dump(mode="json")
            | {
                "version": "amendment-review-v2",
                "metadata_approval": {
                    "category": {"action": "unknown"},
                    "normalized": {"action": "unknown"},
                },
                "supersedes_review_decision_ids": [str(blocker_id)],
            }
        )
    )
    with Session(engine) as session:
        resolution, precondition = _ready(session, tender.id, metadata_decision)
    assert resolution.accepted is not None
    assert resolution.accepted.operation_version == "3"
    assert resolution.accepted.metadata is not None
    with Session(engine) as session:
        applied = apply_amendment(
            session,
            tender_id=tender.id,
            expected=metadata_decision.prior_state,
            decisions=(metadata_decision,),
            preconditions=(precondition,),
        )
    assert applied.status == BatchStatus.APPLIED
    with Session(engine) as session:
        revisions = TenderStateRepository(session).revision_map(
            tender.id, applied.resulting_state.id
        )
        revision = session.get(RequirementRevision, revisions[requirement.id])
        assert revision is not None and revision.approved_metadata is not None
        current = TenderStateRepository(session).get(tender.id)
        assert current is not None
    proposal = AmendmentDocumentExtraction.model_validate_json(
        canonical_artifact_bytes(run.result_artifact["output"])
    ).proposals[0]
    next_proposal = proposal.model_copy(
        update={
            "previous_value": "June",
            "proposed_value": "July",
        }
    )
    artifact = {
        **run.result_artifact,
        "output": AmendmentDocumentExtraction(proposals=(next_proposal,)).model_dump(mode="json"),
    }
    artifact_bytes = canonical_artifact_bytes(artifact)
    digest = sha256(artifact_bytes).hexdigest()
    next_run = replace(
        run,
        id=uuid4(),
        result_artifact=artifact,
        configuration={
            **run.configuration,
            "artifact_sha256": digest,
            "artifact_size_bytes": len(artifact_bytes),
        },
    )
    next_inputs = execution.verification.inputs.model_copy(
        update={"extraction_run_id": next_run.id, "extraction_artifact_sha256": digest}
    )
    next_execution = PersistedVerificationExecution(
        id=uuid4(),
        tender_id=tender.id,
        verification=execution.verification.model_copy(update={"inputs": next_inputs}),
        policy=execution.policy.model_copy(update={"inputs": next_inputs}),
    )
    with Session(engine) as session, session.begin():
        ExtractionRunRepository(session).add(next_run)
        VerificationExecutionRepository(session).add(next_execution)
        second_blocker = _stored_decision(
            session, tender.id, next_execution, HumanDecisionKind.REJECT
        )
    missing_metadata = AmendmentReviewDecision.model_validate_json(
        json.dumps(
            decision.model_dump(mode="json")
            | {
                "id": str(uuid4()),
                "prior_state": {
                    "id": str(current.id),
                    "version": current.version,
                    "as_of_order": current.as_of_order,
                },
                "verification_execution_id": str(next_execution.id),
                "verification_inputs": next_inputs.model_dump(mode="json"),
                "proposal_sha256": proposal_fingerprint(next_proposal),
                "supersedes_review_decision_ids": [str(second_blocker)],
            }
        )
    )
    with Session(engine) as session:
        _, missing_metadata_precondition = _ready(session, tender.id, missing_metadata)
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=tender.id,
            expected=missing_metadata.prior_state,
            decisions=(missing_metadata,),
            preconditions=(missing_metadata_precondition,),
        )
    assert result.reason_code == "metadata_decision_required"


@pytest.mark.integration
def test_failure_after_supersession_authorization_rolls_back_all_writes(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    tender, _, _, _, decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        blocker_id = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    decision = _superseding(decision, blocker_id)
    with Session(engine) as session:
        _, precondition = _ready(session, tender.id, decision)
    with Session(engine) as session:
        before = _tender_write_inventory(session, tender.id)

    def fail_append(*args, **kwargs):
        raise RuntimeError("injected state append failure")

    monkeypatch.setattr(TenderStateRepository, "append", fail_append)
    with pytest.raises(RuntimeError, match="injected state append failure"):
        with Session(engine) as session:
            apply_amendment(
                session,
                tender_id=tender.id,
                expected=decision.prior_state,
                decisions=(decision,),
                preconditions=(precondition,),
            )
    with Session(engine) as session:
        assert _tender_write_inventory(session, tender.id) == before


@pytest.mark.integration
def test_mixed_authorization_batch_writes_nothing_when_one_item_is_blocked(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    first_proposal, second_proposal = AmendmentDocumentExtraction.model_validate_json(
        canonical_artifact_bytes(data["run"].result_artifact["output"])
    ).proposals
    first_proposal = first_proposal.model_copy(
        update={
            "previous_value": "June",
            "proposed_value": "July",
        }
    )
    artifact = {
        **data["run"].result_artifact,
        "output": AmendmentDocumentExtraction(
            proposals=(first_proposal, second_proposal)
        ).model_dump(mode="json"),
    }
    artifact_bytes = canonical_artifact_bytes(artifact)
    artifact_digest = sha256(artifact_bytes).hexdigest()
    changed_run = replace(
        data["run"],
        id=uuid4(),
        result_artifact=artifact,
        configuration={
            **data["run"].configuration,
            "artifact_sha256": artifact_digest,
            "artifact_size_bytes": len(artifact_bytes),
        },
    )
    inputs = data["execution"].verification.inputs.model_copy(
        update={
            "extraction_run_id": changed_run.id,
            "extraction_artifact_sha256": artifact_digest,
        }
    )
    changed_execution = PersistedVerificationExecution(
        id=uuid4(),
        tender_id=data["tender_id"],
        verification=data["execution"].verification.model_copy(update={"inputs": inputs}),
        policy=data["execution"].policy.model_copy(update={"inputs": inputs}),
    )
    with Session(engine) as session, session.begin():
        ExtractionRunRepository(session).add(changed_run)
        VerificationExecutionRepository(session).add(changed_execution)
        blocked_execution = VerificationExecutionRepository(session).get(
            data["tender_id"], data["decision_two"].verification_execution_id
        )
        assert blocked_execution is not None
        _stored_decision(session, data["tender_id"], blocked_execution, HumanDecisionKind.REJECT)
    decision_one = AmendmentReviewDecision.model_validate_json(
        json.dumps(
            data["decision_two"].model_dump(mode="json")
            | {
                "id": str(uuid4()),
                "verification_execution_id": str(changed_execution.id),
                "verification_inputs": inputs.model_dump(mode="json"),
                "proposal_sha256": proposal_fingerprint(first_proposal),
                "selected_target_id": str(data["requirement"].id),
                "approved_addition_name": None,
            }
        )
    )
    with Session(engine) as session:
        before = _tender_write_inventory(session, data["tender_id"])
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=data["tender_id"],
            expected=data["target_two"],
            decisions=(decision_one, data["decision_two"]),
            preconditions=(),
        )
    assert result.status == BatchStatus.CONFLICT
    assert result.reason_code == "review_decision_blocks_acceptance"
    with Session(engine) as session:
        assert _tender_write_inventory(session, data["tender_id"]) == before


@pytest.mark.integration
@pytest.mark.parametrize("apply_first", [False, True])
def test_apply_and_new_stored_decision_serialize_on_tender_lock(
    monkeypatch, migrated_schema, apply_first
):
    engine, _ = migrated_schema
    tender, _, _, _, base_decision, _, execution = _seed_unapplied_amendment(
        monkeypatch, engine, order=1
    )
    with Session(engine) as session, session.begin():
        first = _stored_decision(session, tender.id, execution, HumanDecisionKind.REJECT)
    decision = _superseding(base_decision, first)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    lock_held = Event()
    release_lock = Event()
    append_done = Event()
    apply_entered = Event()

    original_append = ReviewDecisionRepository.append

    def contender_append(repository, *args, **kwargs):
        result = original_append(repository, *args, **kwargs)
        if args[0] == tender.id and args[1] == execution.id:
            lock_held.set()
            assert release_lock.wait(10)
        return result

    if not apply_first:
        monkeypatch.setattr(ReviewDecisionRepository, "append", contender_append)
    else:
        original_effective = ReviewDecisionRepository.effective_amendment_blockers

        def apply_holds_tender_lock(repository, *args, **kwargs):
            result = original_effective(repository, *args, **kwargs)
            lock_held.set()
            assert release_lock.wait(10)
            return result

        monkeypatch.setattr(
            ReviewDecisionRepository, "effective_amendment_blockers", apply_holds_tender_lock
        )

    def append_work():
        try:
            with factory() as session, session.begin():
                decision_value = HumanReviewDecision(
                    decision=HumanDecisionKind.DEFER,
                    rationale="Concurrent defer",
                    decided_at=datetime.now(UTC),
                    policy=execution.policy,
                    verification=execution.verification,
                )
                return ReviewDecisionRepository(session).append(
                    tender.id, execution.id, decision_value
                )
        finally:
            append_done.set()

    def apply_work():
        with factory() as session:
            _, precondition = _ready(session, tender.id, decision)
        apply_entered.set()
        with factory() as session:
            return apply_amendment(
                session,
                tender_id=tender.id,
                expected=decision.prior_state,
                decisions=(decision,),
                preconditions=(precondition,),
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        if apply_first:
            future_apply = pool.submit(apply_work)
            assert lock_held.wait(10)
            future_append = pool.submit(append_work)
            _wait_for_tender_lock_wait(engine)
            release_lock.set()
            result = future_apply.result(timeout=15)
            review_id = future_append.result(timeout=15)
        else:
            future_append = pool.submit(append_work)
            assert lock_held.wait(10)
            future_apply = pool.submit(apply_work)
            assert apply_entered.wait(10)
            _wait_for_tender_lock_wait(engine)
            release_lock.set()
            review_id = future_append.result(timeout=15)
            result = future_apply.result(timeout=15)
    if apply_first:
        assert result.status == BatchStatus.APPLIED
        assert append_done.is_set()
    else:
        assert result.status == BatchStatus.CONFLICT
        assert result.reason_code == "review_supersession_mismatch"
    with Session(engine) as session:
        assert session.get(ReviewDecisionRecord, review_id) is not None


def _wait_for_tender_lock_wait(engine):
    deadline = monotonic() + 10
    statement = text(
        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
        "AND query ILIKE '%SELECT tenders.id%' AND query ILIKE '%FOR UPDATE%'"
    )
    while monotonic() < deadline:
        with engine.connect() as connection:
            if connection.scalar(statement):
                return
        Event().wait(0.05)
    pytest.fail("Expected a transaction waiting on the rendered tender row lock query")
