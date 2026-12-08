"""Versioned conflict identities and explicit human selection contracts."""

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    ReconciliationConflictDecisionRecord,
    ReconciliationConflictRecord,
    ReviewIssueRecord,
    TenderRecord,
)
from app.db.repositories import EvidenceRepository, ReviewIssueRepository, SourceDocumentRepository
from app.domain.models import (
    AddRequirement,
    DomainModel,
    EvidenceSpan,
    ReviewIssue,
    TenderState,
    UpdateAcceptedFact,
    UpdateRequirement,
)
from app.reconciliation.models import (
    AcceptedAmendmentOperation,
    ConflictInputReference,
    ConflictReference,
    StateReference,
)
from app.verification.models import CandidateReference


def _hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class ConflictInput(DomainModel):
    input_id: UUID
    fingerprint_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    value_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_document_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_ids: tuple[UUID, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_evidence(self) -> "ConflictInput":
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("Conflict evidence identities must be unique")
        return self


class BaselineConflictInput(ConflictInput):
    candidate: CandidateReference
    extraction_run_id: UUID
    extraction_artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verification_id: UUID
    decision_id: UUID


class AmendmentConflict(DomainModel):
    version: Literal["amendment-conflict-v1"] = "amendment-conflict-v1"
    tender_id: UUID
    reference: ConflictReference
    inputs: tuple[ConflictInput, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def exact_inputs(self) -> "AmendmentConflict":
        ids = [item.input_id for item in self.inputs]
        references = {item.input_id: item for item in self.reference.competing_inputs}
        if len(set(ids)) != len(ids) or set(ids) != set(references):
            raise ValueError("Conflict inputs must match the reference exactly")
        for item in self.inputs:
            reference = references[item.input_id]
            if (
                item.fingerprint_sha256 != reference.fingerprint_sha256
                or item.value_sha256 != reference.value_sha256
            ):
                raise ValueError("Conflict input fingerprint or value differs from its reference")
        return self

    @property
    def identity(self) -> str:
        return _hash(
            {
                "version": self.version,
                "tender_id": str(self.tender_id),
                "reference": self.reference.identity,
                "inputs": sorted(
                    (item.model_dump(mode="json") for item in self.inputs),
                    key=lambda item: item["input_id"],
                ),
            }
        )


class BaselineConflict(DomainModel):
    """Original-field conflict with no invented prior state or amendment operation."""

    version: Literal["baseline-conflict-v1"] = "baseline-conflict-v1"
    tender_id: UUID
    original_source_document_id: UUID
    request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    field_key: str = Field(min_length=1)
    inputs: tuple[BaselineConflictInput, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def distinct_inputs(self) -> "BaselineConflict":
        if len({item.input_id for item in self.inputs}) != len(self.inputs):
            raise ValueError("Baseline competitors must have distinct identities")
        if any(item.source_document_id != self.original_source_document_id for item in self.inputs):
            raise ValueError("Baseline competitors must share the selected original")
        if len({item.candidate for item in self.inputs}) != len(self.inputs):
            raise ValueError("Baseline competitors must have distinct candidate paths")
        return self

    @property
    def identity(self) -> str:
        value = self.model_dump(mode="json")
        value["inputs"] = sorted(value["inputs"], key=lambda item: item["input_id"])
        return _hash(value)


ConflictCase = AmendmentConflict | BaselineConflict


def _snapshot(case: ConflictCase) -> dict:
    value = case.model_dump(mode="json")
    value["inputs"] = sorted(value["inputs"], key=lambda item: item["input_id"])
    if isinstance(case, AmendmentConflict):
        value["reference"]["competing_inputs"] = sorted(
            value["reference"]["competing_inputs"], key=lambda item: item["input_id"]
        )
    return value


class ResolutionAction(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    DEFER = "defer"


class ConflictReview(DomainModel):
    version: Literal["conflict-review-v1"] = "conflict-review-v1"
    conflict_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    action: ResolutionAction
    selected_input_id: UUID | None = None
    rationale: str = Field(min_length=1)
    reviewer: Literal["local_unattributed"] = "local_unattributed"
    decided_at: datetime

    @model_validator(mode="after")
    def valid_choice(self) -> "ConflictReview":
        if (self.action == ResolutionAction.ACCEPT) != (self.selected_input_id is not None):
            raise ValueError("Accept requires one selected competitor; other actions select none")
        if not self.rationale.strip() or self.decided_at.tzinfo is None:
            raise ValueError("Conflict review needs rationale and aware time")
        return self


def issue_id(conflict_id: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"tenderdiff-conflict-issue-v1:{conflict_id}")


def amendment_conflict(
    *,
    prior_state: TenderState,
    operations: tuple[AcceptedAmendmentOperation, ...],
    code: str,
    target_requirement_id: UUID | None,
    target_fact_id: UUID | None = None,
) -> AmendmentConflict:
    """Identify exact competing operations without choosing one."""
    if not operations:
        raise ValueError("At least one operation is required")
    ordered = tuple(sorted(operations, key=lambda item: item.operation.id))
    inputs = []
    references = []
    for item in ordered:
        operation = item.operation
        value = (
            operation.requirement.value
            if isinstance(operation, AddRequirement)
            else operation.new_value
            if isinstance(operation, (UpdateRequirement, UpdateAcceptedFact))
            else None
        )
        value_sha = _hash(value.model_dump(mode="json")) if value is not None else None
        inputs.append(
            ConflictInput(
                input_id=operation.id,
                fingerprint_sha256=item.operation_sha256,
                value_sha256=value_sha,
                source_document_id=operation.source_document_id,
                source_sha256=item.source_sha256,
                evidence_ids=tuple(sorted(operation.evidence_ids)),
            )
        )
        references.append(
            ConflictInputReference(
                input_id=operation.id,
                version=item.operation_version,
                fingerprint_sha256=item.operation_sha256,
                value_sha256=value_sha,
            )
        )
    first = ordered[0]
    return AmendmentConflict(
        tender_id=prior_state.tender_id,
        reference=ConflictReference(
            prior_state=StateReference(
                id=prior_state.id,
                version=prior_state.version,
                as_of_order=prior_state.as_of_order,
            ),
            operation_id=first.operation.id,
            operation_sha256=first.operation_sha256,
            target_requirement_id=target_requirement_id,
            target_fact_id=target_fact_id,
            conflict_code=code,
            competing_inputs=tuple(references),
        ),
        inputs=tuple(inputs),
    )


def record_conflict(
    session: Session, case: ConflictCase, evidence: tuple[EvidenceSpan, ...]
) -> str:
    """Append or reuse a conflict inside the caller's already locked transaction."""
    conflict_id = case.identity
    snapshot = _snapshot(case)
    existing = session.get(ReconciliationConflictRecord, conflict_id)
    if existing is not None:
        if existing.tender_id != case.tender_id or existing.snapshot != snapshot:
            raise ValueError("Conflict identity collides with different inputs")
        return conflict_id
    by_evidence = {item.id: item for item in evidence}
    referenced = {evidence_id for item in case.inputs for evidence_id in item.evidence_ids}
    if set(by_evidence) != referenced:
        raise ValueError("Exact conflict evidence must be supplied")
    sources = SourceDocumentRepository(session)
    for item in case.inputs:
        source = sources.get(case.tender_id, item.source_document_id)
        if source is None or source.content_sha256 != item.source_sha256:
            raise ValueError("Conflict source identity is missing or changed")
        if any(
            by_evidence[evidence_id].source_document_id != source.id
            or by_evidence[evidence_id].tender_id != case.tender_id
            for evidence_id in item.evidence_ids
        ):
            raise ValueError("Conflict evidence belongs to another source")
    evidence_repository = EvidenceRepository(session)
    for item in evidence:
        stored = evidence_repository.list_by_ids(case.tender_id, (item.id,))
        if stored and stored != (item,):
            raise ValueError("Conflict evidence identity changed")
        if not stored:
            evidence_repository.add(item)
    source_ids = tuple(sorted({item.source_document_id for item in case.inputs}))
    ReviewIssueRepository(session).add(
        ReviewIssue(
            id=issue_id(conflict_id),
            tender_id=case.tender_id,
            kind="conflict",
            description=(
                case.reference.conflict_code
                if isinstance(case, AmendmentConflict)
                else "baseline_accepted_value_conflict"
            ),
            source_document_ids=source_ids,
            evidence_ids=tuple(sorted(referenced)),
            operation_id=None,
        )
    )
    session.add(
        ReconciliationConflictRecord(
            id=conflict_id,
            tender_id=case.tender_id,
            issue_id=issue_id(conflict_id),
            kind="amendment" if isinstance(case, AmendmentConflict) else "baseline",
            snapshot=snapshot,
            status="open",
        )
    )
    session.flush()
    return conflict_id


def resolve_conflict(session: Session, *, tender_id: UUID, review: ConflictReview) -> str:
    """Record one explicit decision under tender then conflict locks."""
    with session.begin():
        if (
            session.scalar(
                select(TenderRecord.id).where(TenderRecord.id == tender_id).with_for_update()
            )
            is None
        ):
            raise ValueError("Tender does not exist")
        conflict = session.scalar(
            select(ReconciliationConflictRecord)
            .where(
                ReconciliationConflictRecord.id == review.conflict_id,
                ReconciliationConflictRecord.tender_id == tender_id,
            )
            .with_for_update()
        )
        if conflict is None:
            raise ValueError("Conflict version is missing or stale")
        ids = {item["input_id"] for item in conflict.snapshot["inputs"]}
        if review.action == ResolutionAction.ACCEPT and str(review.selected_input_id) not in ids:
            raise ValueError("Selected input is not in the exact conflict version")
        decision_id = uuid5(
            NAMESPACE_URL,
            f"tenderdiff-conflict-decision-v1:{review.conflict_id}:{_hash(review.model_dump(mode='json'))}",
        )
        existing = session.get(ReconciliationConflictDecisionRecord, decision_id)
        if existing is not None:
            if existing.snapshot != review.model_dump(mode="json"):
                raise ValueError("Decision identity changed")
            return "already_recorded"
        if conflict.status == "resolved":
            raise ValueError("Conflict already has a terminal decision")
        session.add(
            ReconciliationConflictDecisionRecord(
                id=decision_id,
                conflict_id=review.conflict_id,
                tender_id=tender_id,
                action=review.action.value,
                selected_input_id=review.selected_input_id,
                snapshot=review.model_dump(mode="json"),
                decided_at=review.decided_at,
            )
        )
        if review.action != ResolutionAction.DEFER:
            conflict.status = "resolved"
            issue = session.get(ReviewIssueRecord, conflict.issue_id)
            issue.resolved_at = review.decided_at
        session.flush()
        return "recorded"


def application_conflict_gate(
    session: Session,
    *,
    tender_id: UUID,
    prior: StateReference,
    operation_ids: tuple[UUID, ...],
) -> tuple[str, str] | None:
    """Known competing inputs cannot be bypassed by submitting a subset."""
    submitted = {str(item) for item in operation_ids}
    rows = session.scalars(
        select(ReconciliationConflictRecord)
        .where(
            ReconciliationConflictRecord.tender_id == tender_id,
            ReconciliationConflictRecord.kind == "amendment",
        )
        .order_by(ReconciliationConflictRecord.id)
    )
    for row in rows:
        if row.snapshot["reference"]["prior_state"] != prior.model_dump(mode="json"):
            continue
        competitors = {item["input_id"] for item in row.snapshot["inputs"]}
        if not submitted & competitors:
            continue
        if row.status == "open":
            return row.id, "conflict_review_required"
        terminal = session.scalar(
            select(ReconciliationConflictDecisionRecord).where(
                ReconciliationConflictDecisionRecord.conflict_id == row.id,
                ReconciliationConflictDecisionRecord.action.in_(("accept", "reject")),
            )
        )
        if (
            terminal is None
            or terminal.action != "accept"
            or (submitted & competitors != {str(terminal.selected_input_id)})
        ):
            return row.id, "conflict_selection_mismatch"
    return None


__all__ = [
    "AmendmentConflict",
    "BaselineConflict",
    "BaselineConflictInput",
    "ConflictCase",
    "ConflictInput",
    "ConflictReview",
    "ResolutionAction",
    "issue_id",
]
