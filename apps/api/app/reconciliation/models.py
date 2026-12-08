"""Immutable declarations for deterministic amendment reconciliation.

These contracts identify inputs and outcomes; they do not authorize or apply a change.
"""

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.domain.metadata import (
    RequirementMetadata,
)
from app.domain.models import (
    AddRequirement,
    AmendmentOperation,
    DocumentKind,
    DomainModel,
    RemoveRequirement,
    SourceDocument,
    TenderState,
    UpdateAcceptedFact,
    UpdateRequirement,
)
from app.verification.models import VerificationInputs


def operation_fingerprint(operation: AmendmentOperation) -> str:
    """Bind a proposed operation to its exact canonical JSON representation."""
    payload = json.dumps(operation.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def metadata_operation_fingerprint(
    operation: AmendmentOperation,
    metadata: RequirementMetadata,
    authorization: "AmendmentAuthorization",
) -> str:
    payload = json.dumps(
        {
            "version": "2",
            "operation": operation.model_dump(mode="json"),
            "metadata": metadata.model_dump(mode="json"),
            "authorization": authorization.model_dump(mode="json"),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def superseded_operation_fingerprint(
    operation: AmendmentOperation,
    metadata: RequirementMetadata | None,
    authorization: "AmendmentAuthorization",
) -> str:
    payload = json.dumps(
        {
            "version": "3",
            "operation": operation.model_dump(mode="json"),
            "metadata": metadata.model_dump(mode="json") if metadata is not None else None,
            "authorization": authorization.model_dump(mode="json"),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class StateReference(DomainModel):
    id: UUID
    version: int = Field(ge=1)
    as_of_order: int = Field(ge=0)


class OriginalCandidateAcceptance(DomainModel):
    """Decision provenance; the later service must prove the persisted decision."""

    verification: VerificationInputs
    verification_id: UUID
    decision_id: UUID

    @model_validator(mode="after")
    def original_only(self) -> "OriginalCandidateAcceptance":
        if self.verification.document_kind != DocumentKind.ORIGINAL:
            raise ValueError("Baseline candidate must come from an original document")
        return self


class AmendmentAuthorization(DomainModel):
    """Explicit authorization reference, independent of 6A original-only review."""

    authorization_id: UUID
    authorization_version: str = Field(min_length=1)
    verification_id: UUID
    verification: VerificationInputs
    superseded_review_decision_ids: tuple[UUID, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def amendment_only(self) -> "AmendmentAuthorization":
        if self.verification.document_kind != DocumentKind.AMENDMENT:
            raise ValueError("Amendment authorization must reference an amendment candidate")
        return self


class AcceptedAmendmentOperation(DomainModel):
    operation: AmendmentOperation
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation_version: Literal["1", "2", "3"] = "1"
    operation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization: AmendmentAuthorization
    metadata: RequirementMetadata | None = None

    @model_validator(mode="after")
    def exact_operation(self) -> "AcceptedAmendmentOperation":
        expected_fingerprint = (
            superseded_operation_fingerprint(self.operation, self.metadata, self.authorization)
            if self.operation_version == "3"
            else metadata_operation_fingerprint(self.operation, self.metadata, self.authorization)
            if self.operation_version == "2" and self.metadata is not None
            else operation_fingerprint(self.operation)
        )
        if self.operation_version == "2" and self.metadata is None:
            raise ValueError("Metadata-bearing operations require fingerprint version 2")
        if self.operation_version == "1" and self.metadata is not None:
            raise ValueError("Metadata-bearing operations require fingerprint version 2")
        if (self.operation_version == "3") != bool(
            self.authorization.superseded_review_decision_ids
        ):
            raise ValueError("Fingerprint version 3 requires superseded review decisions")
        if self.operation_sha256 != expected_fingerprint:
            raise ValueError("Operation fingerprint does not match its payload")
        if (
            self.authorization.verification.source_document_id != self.operation.source_document_id
            or self.authorization.verification.source_sha256 != self.source_sha256
        ):
            raise ValueError("Authorization must reference the operation source")
        return self


class TargetExpectation(DomainModel):
    requirement_id: UUID | None = None
    current_value_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    revision_id: UUID | None = None
    # Accepted fact rows have no revisions, so a fact target always pins its current value.
    accepted_fact_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def known_revision_or_value(self) -> "TargetExpectation":
        if (self.requirement_id is None) == (self.accepted_fact_id is None):
            raise ValueError("Target expectation names exactly one requirement or accepted fact")
        if self.accepted_fact_id is not None and (
            self.current_value_sha256 is None or self.revision_id is not None
        ):
            raise ValueError("Fact target expectation requires its current value only")
        if self.current_value_sha256 is None and self.revision_id is None:
            raise ValueError("Target expectation requires a current value or revision identity")
        return self


class ApplicationPreconditions(DomainModel):
    prior_state: StateReference
    operation_id: UUID
    source_document_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation_version: Literal["1", "2", "3"] = "1"
    operation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    target: TargetExpectation | None = None


class CoverageStatus(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    UNKNOWN = "unknown"


class DocumentCoverage(DomainModel):
    source_document_id: UUID
    status: CoverageStatus
    reason: str | None = Field(default=None, min_length=1)
    unresolved_reference_ids: tuple[UUID, ...] = ()

    @model_validator(mode="after")
    def explain_limited_coverage(self) -> "DocumentCoverage":
        if self.status != CoverageStatus.COMPLETE and not (
            self.reason or self.unresolved_reference_ids
        ):
            raise ValueError(
                "Incomplete or unknown coverage needs a reason or unresolved reference"
            )
        if len(set(self.unresolved_reference_ids)) != len(self.unresolved_reference_ids):
            raise ValueError("Coverage references must be unique")
        if self.status == CoverageStatus.COMPLETE and (
            self.reason or self.unresolved_reference_ids
        ):
            raise ValueError("Complete coverage cannot carry unresolved references")
        return self


class ReconciliationIssueReference(DomainModel):
    issue_id: UUID
    source_document_id: UUID
    operation_id: UUID | None = None
    state: StateReference | None = None
    reason: str = Field(min_length=1)


class ReconciliationInputs(DomainModel):
    schema_version: Literal["1"] = "1"
    tender_id: UUID
    original_source_document_id: UUID
    original_source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    baseline_state: StateReference
    prior_state: TenderState
    source_documents: tuple[SourceDocument, ...] = Field(min_length=1)
    original_acceptances: tuple[OriginalCandidateAcceptance, ...] = ()
    amendment_operations: tuple[AcceptedAmendmentOperation, ...] = ()
    preconditions: tuple[ApplicationPreconditions, ...] = ()
    applied_operation_ids: tuple[UUID, ...] = ()
    historical_operation_ids: tuple[UUID, ...] = ()
    unresolved_issues: tuple[ReconciliationIssueReference, ...] = ()
    coverage: tuple[DocumentCoverage, ...]

    @model_validator(mode="after")
    def validate_lineage(self) -> "ReconciliationInputs":
        sources = self.source_documents
        source_ids = [source.id for source in sources]
        if len(set(source_ids)) != len(source_ids):
            raise ValueError("Source identities must be unique")
        if any(source.tender_id != self.tender_id for source in sources):
            raise ValueError("Sources must belong to the selected tender")
        originals = [source for source in sources if source.kind == DocumentKind.ORIGINAL]
        if len(originals) != 1 or (
            originals[0].id != self.original_source_document_id
            or originals[0].content_sha256 != self.original_source_sha256
        ):
            raise ValueError("Exactly one matching original source is required")
        if self.prior_state.tender_id != self.tender_id:
            raise ValueError("Prior state must belong to the selected tender")
        if (
            self.prior_state.version < self.baseline_state.version
            or (
                self.prior_state.version == self.baseline_state.version
                and (
                    self.prior_state.id != self.baseline_state.id
                    or self.prior_state.as_of_order != self.baseline_state.as_of_order
                )
            )
            or (
                self.prior_state.version > self.baseline_state.version
                and self.prior_state.id == self.baseline_state.id
            )
        ):
            raise ValueError("Prior state must follow the exact baseline identity")
        if self.baseline_state.as_of_order != 0:
            raise ValueError("Baseline state must precede amendments")
        explicit_orders = {
            source.amendment_order
            for source in sources
            if source.kind == DocumentKind.AMENDMENT and source.amendment_order is not None
        }
        if (
            self.prior_state.version > self.baseline_state.version
            and self.prior_state.as_of_order == 0
        ) or (
            self.prior_state.as_of_order > 0 and self.prior_state.as_of_order not in explicit_orders
        ):
            raise ValueError("Prior state order must belong to the supplied amendment sequence")
        if len(
            {
                (item.verification, item.verification_id, item.decision_id)
                for item in self.original_acceptances
            }
        ) != len(self.original_acceptances):
            raise ValueError("Original candidate acceptances must be unique")
        if len({item.verification for item in self.original_acceptances}) != len(
            self.original_acceptances
        ):
            raise ValueError("Original candidate references must be unique")
        if len({item.verification_id for item in self.original_acceptances}) != len(
            self.original_acceptances
        ) or len({item.decision_id for item in self.original_acceptances}) != len(
            self.original_acceptances
        ):
            raise ValueError("Original verification and decision identities must be unique")
        if any(
            item.verification.source_document_id != originals[0].id
            or item.verification.source_sha256 != originals[0].content_sha256
            for item in self.original_acceptances
        ):
            raise ValueError("Original acceptances must reference the selected source")
        operations = self.amendment_operations
        operation_ids = [item.operation.id for item in operations]
        if len(set(operation_ids)) != len(operation_ids):
            raise ValueError("Operation identities must be unique")
        by_source = {source.id: source for source in sources}
        if any(
            item.operation.tender_id != self.tender_id
            or item.operation.source_document_id not in by_source
            or by_source[item.operation.source_document_id].kind != DocumentKind.AMENDMENT
            or item.source_sha256 != by_source[item.operation.source_document_id].content_sha256
            for item in operations
        ):
            raise ValueError("Accepted operations must reference supplied amendment sources")
        if len(set(self.historical_operation_ids)) != len(self.historical_operation_ids):
            raise ValueError("Historical operation identities must be unique")
        if set(self.historical_operation_ids) & set(operation_ids):
            raise ValueError("Historical and supplied operation identities must be distinct")
        if len(set(self.applied_operation_ids)) != len(self.applied_operation_ids) or not set(
            self.applied_operation_ids
        ) <= (set(operation_ids) | set(self.historical_operation_ids)):
            raise ValueError("Applied operations must be unique and explicitly known")
        if len({item.operation_id for item in self.preconditions}) != len(
            self.preconditions
        ) or set(item.operation_id for item in self.preconditions) != set(operation_ids):
            raise ValueError("Each supplied operation requires exactly one precondition")
        by_operation = {item.operation.id: item for item in operations}
        for precondition in self.preconditions:
            accepted = by_operation[precondition.operation_id]
            operation = accepted.operation
            if (
                precondition.prior_state
                != StateReference(
                    id=self.prior_state.id,
                    version=self.prior_state.version,
                    as_of_order=self.prior_state.as_of_order,
                )
                or precondition.source_document_id != operation.source_document_id
                or precondition.source_sha256 != accepted.source_sha256
                or precondition.operation_version != accepted.operation_version
                or precondition.operation_sha256 != accepted.operation_sha256
            ):
                raise ValueError("Preconditions must bind the exact prior state and operation")
            if isinstance(operation, AddRequirement):
                if precondition.target is not None:
                    raise ValueError(
                        "Add operations require an absent stable identity, not a target expectation"
                    )
                if operation.requirement.id in {item.id for item in self.prior_state.requirements}:
                    raise ValueError("Add requirement identity must be absent from the prior state")
            elif isinstance(operation, UpdateAcceptedFact):
                if (
                    precondition.target is None
                    or precondition.target.accepted_fact_id != operation.target_fact_id
                ):
                    raise ValueError("Fact targets require a matching expected fact and value")
                if operation.target_fact_id not in {
                    item.id for item in self.prior_state.accepted_facts
                }:
                    raise ValueError("Resolved fact target must exist in the prior state")
            elif isinstance(operation, (UpdateRequirement, RemoveRequirement)):
                if operation.target_requirement_id is not None and (
                    precondition.target is None
                    or precondition.target.requirement_id != operation.target_requirement_id
                ):
                    raise ValueError(
                        "Resolved targets require matching expected identity and revision"
                    )
                if operation.target_requirement_id is None and precondition.target is not None:
                    raise ValueError("Unresolved targets cannot declare an expected requirement")
                if (
                    operation.target_requirement_id is not None
                    and operation.target_requirement_id
                    not in {item.id for item in self.prior_state.requirements}
                ):
                    raise ValueError("Resolved target must exist in the prior state")
        coverage_ids = [item.source_document_id for item in self.coverage]
        if len(set(coverage_ids)) != len(coverage_ids) or set(coverage_ids) != set(source_ids):
            raise ValueError("Coverage must contain exactly one entry per supplied source")
        issue_ids = [issue.issue_id for issue in self.unresolved_issues]
        if len(set(issue_ids)) != len(issue_ids) or any(
            issue.source_document_id not in by_source
            or (issue.operation_id is not None and issue.operation_id not in by_operation)
            or (
                issue.operation_id is not None
                and by_operation[issue.operation_id].operation.source_document_id
                != issue.source_document_id
            )
            for issue in self.unresolved_issues
        ):
            raise ValueError("Issues must uniquely reference known sources and operations")
        return self

    @property
    def has_complete_order(self) -> bool:
        orders = [
            source.amendment_order
            for source in self.source_documents
            if source.kind == DocumentKind.AMENDMENT
        ]
        return all(order is not None for order in orders) and sorted(orders) == list(
            range(1, len(orders) + 1)
        )


class ApplicationStatus(StrEnum):
    APPLIED = "applied"
    ALREADY_APPLIED = "already_applied"
    PRECONDITION_FAILED = "precondition_failed"
    UNRESOLVED_TARGET = "unresolved_target"
    UNRESOLVED_ORDER = "unresolved_order"
    CONFLICT = "conflict"
    UNSUPPORTED_OPERATION = "unsupported_operation"


class ApplicationResult(DomainModel):
    schema_version: Literal["1"] = "1"
    status: ApplicationStatus
    operation_id: UUID
    source_document_id: UUID
    source_amendment_order: int | None = Field(default=None, ge=1)
    prior_state: StateReference
    reason_code: str | None = Field(default=None, min_length=1)
    reference_ids: tuple[UUID, ...] = ()
    resulting_state: StateReference | None = None
    change_id: UUID | None = None

    @model_validator(mode="after")
    def valid_outcome(self) -> "ApplicationResult":
        if self.status == ApplicationStatus.APPLIED:
            if (
                self.resulting_state is None
                or self.change_id is None
                or self.reason_code is not None
                or self.resulting_state.id == self.prior_state.id
                or self.resulting_state.version != self.prior_state.version + 1
                or self.source_amendment_order is None
                or self.resulting_state.as_of_order != self.source_amendment_order
                or self.source_amendment_order
                not in {self.prior_state.as_of_order, self.prior_state.as_of_order + 1}
            ):
                raise ValueError(
                    "Applied outcome requires a consecutive resulting state and change"
                )
        elif (
            self.reason_code is None
            or not self.reason_code.strip()
            or not self.reference_ids
            or self.resulting_state is not None
            or self.change_id is not None
        ):
            raise ValueError(
                "Non-applied outcome requires a reason and references, without a state change"
            )
        if len(set(self.reference_ids)) != len(self.reference_ids):
            raise ValueError("Outcome references must be unique")
        return self


class ConflictInputReference(DomainModel):
    input_id: UUID
    version: str = Field(min_length=1)
    fingerprint_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    value_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ConflictReference(DomainModel):
    prior_state: StateReference
    operation_id: UUID
    operation_version: Literal["1", "2", "3"] = "1"
    operation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_requirement_id: UUID | None = None
    target_fact_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    conflict_code: str = Field(min_length=1)
    competing_inputs: tuple[ConflictInputReference, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def distinct_competitors(self) -> "ConflictReference":
        if len({item.input_id for item in self.competing_inputs}) != len(self.competing_inputs):
            raise ValueError("Competing conflict inputs must have distinct identities")
        return self

    @property
    def identity(self) -> str:
        values = self.model_dump(mode="json")
        values["competing_inputs"] = sorted(
            values["competing_inputs"], key=lambda item: item["input_id"]
        )
        payload = json.dumps(values, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ConflictDecision(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    DEFER = "defer"


class ConflictResolution(DomainModel):
    schema_version: Literal["1"] = "1"
    conflict: ConflictReference
    conflict_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: ConflictDecision
    selected_input_id: UUID | None = None
    rationale: str = Field(min_length=1)
    reviewer: Literal["local_unattributed"] = "local_unattributed"
    decided_at: datetime

    @model_validator(mode="after")
    def exact_conflict(self) -> "ConflictResolution":
        if self.conflict_id != self.conflict.identity:
            raise ValueError("Resolution must bind the exact conflict version")
        if self.decision == ConflictDecision.ACCEPT:
            if self.selected_input_id not in {
                item.input_id for item in self.conflict.competing_inputs
            }:
                raise ValueError("Acceptance must select one exact conflict input")
        elif self.selected_input_id is not None:
            raise ValueError("Reject and defer cannot select an input")
        if not self.rationale.strip():
            raise ValueError("Conflict rationale cannot be blank")
        if self.decided_at.tzinfo is None or self.decided_at.utcoffset() is None:
            raise ValueError("Conflict decision timestamp must be timezone-aware")
        return self


__all__ = [
    "AcceptedAmendmentOperation",
    "AmendmentAuthorization",
    "ApplicationPreconditions",
    "ApplicationResult",
    "ApplicationStatus",
    "ConflictDecision",
    "ConflictInputReference",
    "ConflictReference",
    "ConflictResolution",
    "CoverageStatus",
    "DocumentCoverage",
    "OriginalCandidateAcceptance",
    "ReconciliationInputs",
    "ReconciliationIssueReference",
    "StateReference",
    "TargetExpectation",
    "operation_fingerprint",
]
