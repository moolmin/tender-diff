from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ReconciliationConflictRecord, ReviewIssueRecord, TenderRecord
from app.db.repositories import SourceDocumentRepository, TenderRepository
from app.domain.models import DocumentKind, EvidenceLocation, EvidenceSpan, SourceDocument, Tender
from app.reconciliation.conflicts import (
    AmendmentConflict,
    BaselineConflict,
    BaselineConflictInput,
    ConflictInput,
    ConflictReview,
    ResolutionAction,
    application_conflict_gate,
    record_conflict,
    resolve_conflict,
)
from app.reconciliation.models import ConflictInputReference, ConflictReference, StateReference

pytest_plugins = ("test_persistence_integration",)


def uid(number: int) -> UUID:
    return UUID(int=number)


def inputs(source_id: UUID) -> tuple[ConflictInput, ConflictInput]:
    return (
        ConflictInput(
            input_id=uid(11),
            fingerprint_sha256="a" * 64,
            value_sha256="b" * 64,
            source_document_id=source_id,
            source_sha256="c" * 64,
            evidence_ids=(uid(21),),
        ),
        ConflictInput(
            input_id=uid(12),
            fingerprint_sha256="d" * 64,
            value_sha256="e" * 64,
            source_document_id=source_id,
            source_sha256="c" * 64,
            evidence_ids=(uid(22),),
        ),
    )


def amendment_case(tender_id: UUID, source_id: UUID) -> AmendmentConflict:
    parties = inputs(source_id)
    return AmendmentConflict(
        tender_id=tender_id,
        reference=ConflictReference(
            prior_state=StateReference(id=uid(31), version=1, as_of_order=0),
            operation_id=parties[0].input_id,
            operation_sha256=parties[0].fingerprint_sha256,
            target_requirement_id=uid(32),
            conflict_code="competing_values",
            competing_inputs=tuple(
                ConflictInputReference(
                    input_id=item.input_id,
                    version="1",
                    fingerprint_sha256=item.fingerprint_sha256,
                    value_sha256=item.value_sha256,
                )
                for item in parties
            ),
        ),
        inputs=parties,
    )


def test_conflict_identity_is_order_independent_and_input_complete():
    case = amendment_case(uid(1), uid(2))
    assert (
        case.identity == case.model_copy(update={"inputs": tuple(reversed(case.inputs))}).identity
    )
    changed = case.model_copy(
        update={
            "inputs": (
                case.inputs[0].model_copy(update={"source_sha256": "f" * 64}),
                case.inputs[1],
            )
        }
    )
    assert changed.identity != case.identity
    baseline = BaselineConflict(
        tender_id=uid(1),
        original_source_document_id=uid(2),
        request_sha256="f" * 64,
        field_key="metadata:buyer",
        inputs=tuple(
            BaselineConflictInput(
                **item.model_dump(),
                candidate={"collection": "metadata", "candidate_index": index, "evidence_index": 0},
                extraction_run_id=uid(41),
                extraction_artifact_sha256="f" * 64,
                verification_id=uid(42 + index),
                decision_id=uid(44 + index),
            )
            for index, item in enumerate(case.inputs)
        ),
    )
    assert (
        baseline.identity
        == baseline.model_copy(update={"inputs": tuple(reversed(baseline.inputs))}).identity
    )
    assert baseline.identity != case.identity


def test_accept_requires_exact_selected_input():
    with pytest.raises(ValidationError):
        ConflictReview(
            conflict_id="a" * 64,
            action=ResolutionAction.ACCEPT,
            rationale="reviewed",
            decided_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    with pytest.raises(ValidationError):
        ConflictReview(
            conflict_id="a" * 64,
            action=ResolutionAction.DEFER,
            selected_input_id=uid(11),
            rationale="reviewed",
            decided_at=datetime(2026, 1, 1, tzinfo=UTC),
        )


@pytest.mark.integration
def test_conflict_queue_resolution_and_subset_gate(migrated_schema):
    engine, _ = migrated_schema
    tender_id, source_id = uuid4(), uuid4()
    case = amendment_case(tender_id, source_id)
    source = SourceDocument(
        id=source_id,
        tender_id=tender_id,
        kind=DocumentKind.AMENDMENT,
        filename="amendment.pdf",
        content_sha256="c" * 64,
        amendment_order=1,
    )
    evidence = tuple(
        EvidenceSpan(
            id=item.evidence_ids[0],
            tender_id=tender_id,
            source_document_id=source_id,
            quote=f"Quote {index}",
            location=EvidenceLocation(page=index),
        )
        for index, item in enumerate(case.inputs, start=1)
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Conflict", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(source)
        session.scalar(
            select(TenderRecord.id).where(TenderRecord.id == tender_id).with_for_update()
        )
        assert record_conflict(session, case, evidence) == case.identity
        reversed_case = case.model_copy(
            update={
                "inputs": tuple(reversed(case.inputs)),
                "reference": case.reference.model_copy(
                    update={"competing_inputs": tuple(reversed(case.reference.competing_inputs))}
                ),
            }
        )
        assert record_conflict(session, reversed_case, evidence) == case.identity
    prior = case.reference.prior_state
    with Session(engine) as session:
        assert application_conflict_gate(
            session,
            tender_id=tender_id,
            prior=prior,
            operation_ids=(case.inputs[0].input_id,),
        ) == (case.identity, "conflict_review_required")
    deferred = ConflictReview(
        conflict_id=case.identity,
        action=ResolutionAction.DEFER,
        rationale="Need more review",
        decided_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    with Session(engine) as session:
        assert resolve_conflict(session, tender_id=tender_id, review=deferred) == "recorded"
    selected = ConflictReview(
        conflict_id=case.identity,
        action=ResolutionAction.ACCEPT,
        selected_input_id=case.inputs[0].input_id,
        rationale="Selected supported input",
        decided_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    with Session(engine) as session:
        assert resolve_conflict(session, tender_id=tender_id, review=selected) == "recorded"
    with Session(engine) as session:
        assert resolve_conflict(session, tender_id=tender_id, review=selected) == "already_recorded"
        assert (
            application_conflict_gate(
                session,
                tender_id=tender_id,
                prior=prior,
                operation_ids=(case.inputs[0].input_id,),
            )
            is None
        )
        assert application_conflict_gate(
            session,
            tender_id=tender_id,
            prior=prior,
            operation_ids=(case.inputs[1].input_id,),
        ) == (case.identity, "conflict_selection_mismatch")
        assert session.get(ReconciliationConflictRecord, case.identity).status == "resolved"
        assert (
            session.get(
                ReviewIssueRecord, session.get(ReconciliationConflictRecord, case.identity).issue_id
            ).resolved_at
            is not None
        )
    with Session(engine) as session, pytest.raises(ValueError, match="terminal"):
        resolve_conflict(
            session,
            tender_id=tender_id,
            review=selected.model_copy(update={"rationale": "Changed decision"}),
        )
