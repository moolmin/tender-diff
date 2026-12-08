"""Evidence-first domain models for tender history and review."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_validator,
)

from app.parsing.config import configuration_fingerprint
from app.parsing.models import ParserMetadata, ParsingStatus


class DomainModel(BaseModel):
    """Immutable, strict base for domain values and snapshots."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class DocumentKind(StrEnum):
    ORIGINAL = "original"
    AMENDMENT = "amendment"


class SourceDocument(DomainModel):
    """Identity and ordering metadata for an original source kept elsewhere unchanged."""

    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    kind: DocumentKind
    filename: str = Field(min_length=1)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    published_at: date | None = None
    amendment_order: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_order(self) -> "SourceDocument":
        if self.kind == DocumentKind.ORIGINAL and self.amendment_order is not None:
            raise ValueError("Original documents cannot have amendment order")
        return self


class ParseRun(DomainModel):
    """Immutable terminal execution record; its artifact has content identity."""

    id: UUID = Field(default_factory=uuid4)
    source_document_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    metadata: ParserMetadata
    outcome: ParsingStatus
    artifact_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    artifact_size_bytes: int | None = Field(default=None, gt=0)
    started_at: datetime
    finished_at: datetime
    failure_code: str | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> "ParseRun":
        if (
            self.started_at.tzinfo is None
            or self.started_at.utcoffset() is None
            or self.finished_at.tzinfo is None
            or self.finished_at.utcoffset() is None
        ):
            raise ValueError("Parse run timestamps must be timezone-aware")
        if self.finished_at < self.started_at:
            raise ValueError("Parse run finish must not precede start")
        if (self.artifact_sha256 is None) != (self.artifact_size_bytes is None):
            raise ValueError("Artifact identity and size must be present together")
        if (self.outcome == ParsingStatus.FAILED) != (self.failure_code is not None):
            raise ValueError("Failed outcomes require a failure code")
        if self.outcome != ParsingStatus.FAILED and self.artifact_sha256 is None:
            raise ValueError("Non-failed outcomes require an artifact")
        if self.metadata.configuration_fingerprint != configuration_fingerprint(
            self.metadata.configuration
        ):
            raise ValueError("Parser configuration fingerprint does not match its values")
        return self


class EvidenceLocation(DomainModel):
    page: int | None = Field(default=None, ge=1)
    section: str | None = None
    paragraph: int | None = Field(default=None, ge=1)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_offsets(self) -> "EvidenceLocation":
        if self.start_offset is not None and self.end_offset is not None:
            if self.end_offset < self.start_offset:
                raise ValueError("Evidence end offset must not precede start offset")
        return self


class EvidenceSpan(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    source_document_id: UUID
    quote: str = Field(min_length=1)
    location: EvidenceLocation


class VerificationResult(DomainModel):
    """Independent source-match and interpretation assessments."""

    source_match: Literal["matched", "not_matched", "unverified"]
    structural_validation: Literal["valid", "invalid", "unverified"]
    semantic_status: Literal["supported", "uncertain", "contradicted", "unreviewed"]
    notes: str | None = None


class TextValue(DomainModel):
    kind: Literal["text"] = "text"
    value: str


class DateValue(DomainModel):
    kind: Literal["date"] = "date"
    value: date


class DecimalValue(DomainModel):
    kind: Literal["decimal"] = "decimal"
    value: Decimal


class BooleanValue(DomainModel):
    kind: Literal["boolean"] = "boolean"
    value: bool


ProcurementValue = Annotated[
    TextValue | DateValue | DecimalValue | BooleanValue,
    Field(discriminator="kind"),
]


class ExtractedFact(DomainModel):
    """An extraction candidate that is not authoritative tender state."""

    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    source_document_id: UUID
    field_name: str = Field(min_length=1)
    value: ProcurementValue
    evidence_ids: tuple[UUID, ...] = ()
    verification: VerificationResult


class AcceptedFact(DomainModel):
    """A reviewed tender fact with a required evidence trail."""

    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    field_name: str = Field(min_length=1)
    value: ProcurementValue
    evidence_ids: tuple[UUID, ...] = Field(min_length=1)


class Requirement(DomainModel):
    """Stable identity for a currently active procurement requirement."""

    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    name: str = Field(min_length=1)
    value: ProcurementValue
    evidence_ids: tuple[UUID, ...] = Field(min_length=1)


class OperationKind(StrEnum):
    ADD = "add"
    UPDATE = "update"
    REMOVE = "remove"


class AmendmentOperationBase(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    source_document_id: UUID
    evidence_ids: tuple[UUID, ...] = Field(min_length=1)


class AddRequirement(AmendmentOperationBase):
    kind: Literal[OperationKind.ADD]
    requirement: Requirement

    @model_validator(mode="after")
    def validate_requirement_tender(self) -> "AddRequirement":
        if self.requirement.tender_id != self.tender_id:
            raise ValueError("Requirement must belong to the operation tender")
        return self


class UpdateRequirement(AmendmentOperationBase):
    kind: Literal[OperationKind.UPDATE]
    target_requirement_id: UUID | None
    new_value: ProcurementValue


class RemoveRequirement(AmendmentOperationBase):
    kind: Literal[OperationKind.REMOVE]
    target_requirement_id: UUID | None


class UpdateAcceptedFact(AmendmentOperationBase):
    """Replace the value of one reviewer-selected accepted fact row of the prior state."""

    kind: Literal[OperationKind.UPDATE]
    target_fact_id: UUID
    new_value: ProcurementValue


def _operation_tag(value: Any) -> str | None:
    # Fact updates share kind "update" with requirement updates; the explicit fact target
    # selects the model so existing payloads keep their unchanged shape and class.
    if isinstance(value, dict):
        if "target_fact_id" in value:
            return "update_fact"
        kind = value.get("kind")
    elif isinstance(value, UpdateAcceptedFact):
        return "update_fact"
    else:
        kind = getattr(value, "kind", None)
    return None if kind is None else str(kind)


AmendmentOperation = Annotated[
    Annotated[AddRequirement, Tag("add")]
    | Annotated[UpdateRequirement, Tag("update")]
    | Annotated[RemoveRequirement, Tag("remove")]
    | Annotated[UpdateAcceptedFact, Tag("update_fact")],
    Discriminator(_operation_tag),
]


class Tender(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=1)
    buyer: str | None = None
    # The notice's solicitation number as entered by a person; not extracted or verified.
    # Provincial portals call it a bid number or opportunity ID; it is stored the same way.
    solicitation_number: str | None = None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def require_aware_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value


class TenderStage(StrEnum):
    """Workflow stage derived from persisted records; never an authoritative tender fact."""

    NO_DOCUMENTS = "no_documents"
    BASELINE_PENDING = "baseline_pending"
    OPEN_ISSUES = "open_issues"
    BASELINE_ESTABLISHED = "baseline_established"


def derive_tender_stage(
    *, has_documents: bool, has_baseline: bool, has_open_issues: bool
) -> TenderStage:
    """Map provable facts to a stage, earliest unmet step first.

    Whether every amendment is settled depends on effective review decisions and
    supersession, so no stage claims the tender is fully up to date.
    """
    if not has_baseline:
        return TenderStage.BASELINE_PENDING if has_documents else TenderStage.NO_DOCUMENTS
    if has_open_issues:
        return TenderStage.OPEN_ISSUES
    return TenderStage.BASELINE_ESTABLISHED


class TenderState(DomainModel):
    """A versioned historical snapshot; tuple contents cannot be mutated."""

    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    version: int = Field(ge=1)
    as_of_order: int = Field(ge=0)
    requirements: tuple[Requirement, ...]
    accepted_facts: tuple[AcceptedFact, ...] = ()
    applied_change_ids: tuple[UUID, ...] = ()

    @model_validator(mode="after")
    def validate_members(self) -> "TenderState":
        if any(item.tender_id != self.tender_id for item in self.requirements):
            raise ValueError("Requirements must belong to the state tender")
        if any(item.tender_id != self.tender_id for item in self.accepted_facts):
            raise ValueError("Accepted facts must belong to the state tender")
        if len({item.id for item in self.requirements}) != len(self.requirements):
            raise ValueError("Requirement identities must be unique within a state")
        return self


class ChangeRecord(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    source_document_id: UUID
    operation_id: UUID
    # Exactly one target: a stable requirement identity, or the from-state accepted fact row.
    requirement_id: UUID | None
    accepted_fact_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    kind: OperationKind
    previous_value: ProcurementValue | None = None
    new_value: ProcurementValue | None = None
    evidence_ids: tuple[UUID, ...] = Field(min_length=1)
    from_state_id: UUID
    to_state_id: UUID

    @model_validator(mode="after")
    def validate_values(self) -> "ChangeRecord":
        if self.from_state_id == self.to_state_id:
            raise ValueError("A change must connect distinct tender states")
        if (self.requirement_id is None) == (self.accepted_fact_id is None):
            raise ValueError("A change targets exactly one requirement or accepted fact")
        if self.accepted_fact_id is not None and self.kind != OperationKind.UPDATE:
            raise ValueError("Accepted fact changes are updates only")
        if self.kind == OperationKind.ADD and (
            self.previous_value is not None or self.new_value is None
        ):
            raise ValueError("Added requirements require a new value and no previous value")
        if self.kind == OperationKind.UPDATE and (
            self.previous_value is None or self.new_value is None
        ):
            raise ValueError("Updated requirements require previous and new values")
        if self.kind == OperationKind.REMOVE and (
            self.previous_value is None or self.new_value is not None
        ):
            raise ValueError("Removed requirements require a previous value and no new value")
        return self


class ReviewIssue(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    tender_id: UUID
    kind: Literal["ambiguity", "conflict", "unresolved_target", "missing_evidence", "other"]
    description: str = Field(min_length=1)
    source_document_ids: tuple[UUID, ...] = ()
    evidence_ids: tuple[UUID, ...] = ()
    operation_id: UUID | None = None
    resolved_at: datetime | None = None


__all__ = [
    "AcceptedFact",
    "AddRequirement",
    "AmendmentOperation",
    "BooleanValue",
    "ChangeRecord",
    "DateValue",
    "DecimalValue",
    "DocumentKind",
    "EvidenceLocation",
    "EvidenceSpan",
    "ExtractedFact",
    "OperationKind",
    "ParseRun",
    "ProcurementValue",
    "RemoveRequirement",
    "Requirement",
    "ReviewIssue",
    "SourceDocument",
    "Tender",
    "TenderState",
    "TextValue",
    "UpdateAcceptedFact",
    "UpdateRequirement",
    "VerificationResult",
]
