"""Provider-independent contracts for unverified procurement extraction output.

The categories cover MVP tender metadata, dates, requirements, submission,
evaluation, financial, insurance, bonding, and amendment instructions. Values
remain source text; jurisdictional interpretation, normalization, and a full
procurement ontology are intentionally outside this contract.
"""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.models import DomainModel, OperationKind


class CandidateStatus(StrEnum):
    EXTRACTED = "extracted"
    NOT_FOUND = "not_found"
    EXPLICITLY_ABSENT = "explicitly_absent"
    AMBIGUOUS = "ambiguous"
    CONFLICTING = "conflicting"
    INSUFFICIENT_CONTEXT = "insufficient_context"


class ProcurementCategory(StrEnum):
    TENDER_METADATA = "tender_metadata"
    DATE = "date"
    ELIGIBILITY = "eligibility"
    MANDATORY_REQUIREMENT = "mandatory_requirement"
    SUBMISSION_DOCUMENT = "submission_document"
    SUBMISSION_INSTRUCTION = "submission_instruction"
    EVALUATION_CRITERION = "evaluation_criterion"
    FINANCIAL_REQUIREMENT = "financial_requirement"
    INSURANCE_REQUIREMENT = "insurance_requirement"
    BONDING_REQUIREMENT = "bonding_requirement"
    AMENDMENT_INSTRUCTION = "amendment_instruction"
    OTHER_REQUIREMENT = "other_requirement"


class CandidateEvidenceReference(DomainModel):
    """Model-suggested source clue; page and quote are not verified locations."""

    page_number: int | None = Field(default=None, ge=1)
    quote: str | None = Field(default=None, min_length=1)
    section_hint: str | None = Field(default=None, min_length=1)
    table_context: str | None = Field(default=None, min_length=1)

    @field_validator("quote", "section_hint", "table_context")
    @classmethod
    def reject_blank_clues(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Evidence clues cannot be blank")
        return value

    @model_validator(mode="after")
    def has_clue(self) -> "CandidateEvidenceReference":
        if not any((self.page_number, self.quote, self.section_hint, self.table_context)):
            raise ValueError("Evidence references require at least one source clue")
        return self


class InformationCandidate(DomainModel):
    """A source-oriented candidate, including uncertain or absent findings."""

    category: ProcurementCategory
    name: str = Field(min_length=1)
    status: CandidateStatus
    extracted_value: str | None = None
    evidence: tuple[CandidateEvidenceReference, ...] = ()
    issue: str | None = Field(default=None, min_length=1)

    @field_validator("name", "extracted_value", "issue")
    @classmethod
    def reject_blank_text(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Candidate text cannot be blank")
        return value

    @model_validator(mode="after")
    def valid_status_value(self) -> "InformationCandidate":
        if (self.status == CandidateStatus.EXTRACTED) != (self.extracted_value is not None):
            raise ValueError("Only extracted candidates have an extracted value")
        if (
            self.status
            in {
                CandidateStatus.AMBIGUOUS,
                CandidateStatus.CONFLICTING,
                CandidateStatus.INSUFFICIENT_CONTEXT,
            }
            and not self.issue
        ):
            raise ValueError("Uncertain candidates require an issue description")
        return self


AmendmentIntent = OperationKind | Literal["clarify", "unresolved"]


class AmendmentProposal(DomainModel):
    """Unapplied amendment claim; hints never assign a domain requirement identity."""

    intent: AmendmentIntent
    category: ProcurementCategory
    target_description: str | None = Field(default=None, min_length=1)
    section_hint: str | None = Field(default=None, min_length=1)
    target_quote: str | None = Field(default=None, min_length=1)
    previous_value: str | None = None
    proposed_value: str | None = None
    evidence: tuple[CandidateEvidenceReference, ...] = ()
    issue: str | None = Field(default=None, min_length=1)

    @field_validator(
        "target_description",
        "section_hint",
        "target_quote",
        "previous_value",
        "proposed_value",
        "issue",
    )
    @classmethod
    def reject_blank_text(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Amendment text cannot be blank")
        return value

    @model_validator(mode="after")
    def validate_intent(self) -> "AmendmentProposal":
        if self.intent == OperationKind.ADD and self.proposed_value is None:
            raise ValueError("Addition proposals require a proposed value")
        if self.intent == OperationKind.UPDATE and self.proposed_value is None:
            raise ValueError("Update proposals require a proposed value")
        if self.intent == OperationKind.REMOVE and self.proposed_value is not None:
            raise ValueError("Removal proposals cannot have a proposed value")
        if self.intent in {"clarify", "unresolved"} and not self.issue:
            raise ValueError("Clarification and unresolved proposals require an issue description")
        if self.intent == "unresolved" and (
            self.previous_value is not None or self.proposed_value is not None
        ):
            raise ValueError("Unresolved intent cannot assert previous or proposed values")
        return self


class OriginalDocumentExtraction(DomainModel):
    """Candidate metadata and requirements found in an original document."""

    document_kind: Literal["original"] = "original"
    metadata: tuple[InformationCandidate, ...] = ()
    requirements: tuple[InformationCandidate, ...] = ()


class AmendmentDocumentExtraction(DomainModel):
    """Explicit proposed amendment changes; omission never means removal."""

    document_kind: Literal["amendment"] = "amendment"
    proposals: tuple[AmendmentProposal, ...] = ()
    instructions: tuple[InformationCandidate, ...] = ()


ExtractionOutput = Annotated[
    OriginalDocumentExtraction | AmendmentDocumentExtraction,
    Field(discriminator="document_kind"),
]

__all__ = [
    "AmendmentDocumentExtraction",
    "AmendmentIntent",
    "AmendmentProposal",
    "CandidateEvidenceReference",
    "CandidateStatus",
    "ExtractionOutput",
    "InformationCandidate",
    "OriginalDocumentExtraction",
    "ProcurementCategory",
]
