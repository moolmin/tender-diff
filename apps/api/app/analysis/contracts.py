"""Versioned, persistence-independent contracts for deterministic analysis."""

import hashlib
import json
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.domain.models import DomainModel, OperationKind
from app.extraction.models import ProcurementCategory

ANALYSIS_SCHEMA_VERSION = "1"
COMPARISON_POLICY_VERSION = "comparison-v1"
MATERIALITY_POLICY_VERSION = "materiality-v1"


class SemanticStatus(StrEnum):
    SAME = "same"
    DIFFERENT = "different"
    UNDETERMINED = "undetermined"
    NOT_APPLICABLE = "not_applicable"


class ApplicationStatus(StrEnum):
    APPLIED = "applied"
    PROPOSED = "proposed"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class MaterialityOutcome(StrEnum):
    MATERIAL = "material"
    NON_MATERIAL = "non_material"
    UNDETERMINED = "undetermined"


class CoverageStatus(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    UNKNOWN = "unknown"


class ComparisonReason(StrEnum):
    IDENTICAL = "identical"
    TYPED_VALUE_CHANGED = "typed_value_changed"
    APPROVED_VALUE_CHANGED = "approved_value_changed"
    EQUAL_NORMALIZED_RAW_CHANGED = "equal_normalized_raw_changed"
    METADATA_ONLY = "metadata_only"
    NORMALIZATION_UNKNOWN = "normalization_unknown"
    NORMALIZATION_INCOMPATIBLE = "normalization_incompatible"
    TEMPORAL_METADATA_MISSING = "temporal_metadata_missing"
    TIMEZONE_MISMATCH = "timezone_mismatch"
    UNIT_MISSING = "unit_missing"
    UNIT_MISMATCH = "unit_mismatch"
    CURRENCY_MISSING = "currency_missing"
    CURRENCY_MISMATCH = "currency_mismatch"
    OPERATOR_MISMATCH = "operator_mismatch"
    VALUE_KIND_MISMATCH = "value_kind_mismatch"


class MaterialityReason(StrEnum):
    DATE_ADDED = "date_requirement_added"
    DATE_REMOVED = "date_requirement_removed"
    DATE_CHANGED = "date_value_changed"
    ELIGIBILITY_ADDED = "eligibility_requirement_added"
    ELIGIBILITY_REMOVED = "eligibility_requirement_removed"
    ELIGIBILITY_CHANGED = "eligibility_value_changed"
    MANDATORY_ADDED = "mandatory_requirement_added"
    MANDATORY_REMOVED = "mandatory_requirement_removed"
    MANDATORY_CHANGED = "mandatory_requirement_value_changed"
    SUBMISSION_DOCUMENT_ADDED = "submission_document_added"
    SUBMISSION_DOCUMENT_REMOVED = "submission_document_removed"
    SUBMISSION_DOCUMENT_CHANGED = "submission_document_value_changed"
    SUBMISSION_INSTRUCTION_ADDED = "submission_instruction_added"
    SUBMISSION_INSTRUCTION_REMOVED = "submission_instruction_removed"
    SUBMISSION_INSTRUCTION_CHANGED = "submission_instruction_value_changed"
    EVALUATION_ADDED = "evaluation_criterion_added"
    EVALUATION_REMOVED = "evaluation_criterion_removed"
    EVALUATION_CHANGED = "evaluation_criterion_value_changed"
    FINANCIAL_ADDED = "financial_requirement_added"
    FINANCIAL_REMOVED = "financial_requirement_removed"
    FINANCIAL_CHANGED = "financial_requirement_value_changed"
    INSURANCE_ADDED = "insurance_requirement_added"
    INSURANCE_REMOVED = "insurance_requirement_removed"
    INSURANCE_CHANGED = "insurance_requirement_value_changed"
    BONDING_ADDED = "bonding_requirement_added"
    BONDING_REMOVED = "bonding_requirement_removed"
    BONDING_CHANGED = "bonding_requirement_value_changed"
    TENDER_METADATA_UNSUPPORTED = "tender_metadata_scope_unsupported"
    AMENDMENT_INSTRUCTION_UNSUPPORTED = "amendment_instruction_scope_unsupported"
    CATEGORY_UNSUPPORTED = "category_scope_unsupported"
    PREREQUISITE_UNKNOWN = "prerequisite_unknown"


class AnalysisSelector(DomainModel):
    """Explicit snapshot range requested for later analysis orchestration."""

    tender_id: UUID
    baseline_state_id: UUID
    target_state_id: UUID

    @model_validator(mode="after")
    def distinct_states(self) -> "AnalysisSelector":
        if self.baseline_state_id == self.target_state_id:
            raise ValueError("Analysis snapshots must be distinct")
        return self


class AnalysisInput(DomainModel):
    schema_version: Literal["1"] = ANALYSIS_SCHEMA_VERSION
    comparison_policy_version: Literal["comparison-v1"] = COMPARISON_POLICY_VERSION
    materiality_policy_version: Literal["materiality-v1"] = MATERIALITY_POLICY_VERSION
    selector: AnalysisSelector
    unresolved_artifact_ids: tuple[UUID, ...] = ()

    @model_validator(mode="after")
    def explicit_unresolved_scope(self) -> "AnalysisInput":
        if len(set(self.unresolved_artifact_ids)) != len(self.unresolved_artifact_ids):
            raise ValueError("Unresolved artifact identities must be unique")
        object.__setattr__(
            self, "unresolved_artifact_ids", tuple(sorted(self.unresolved_artifact_ids, key=str))
        )
        return self


class ComparisonResult(DomainModel):
    stored_value_changed: bool
    metadata_changed: bool
    semantic_status: SemanticStatus
    reason: ComparisonReason


class CanonicalFinding(DomainModel):
    """Keep application, semantic, and policy outcomes as separate dimensions.

    A finding concerns a stable requirement, or (with a null requirement) the baseline lineage
    of an accepted fact; revision_ids then hold the fact's per-state row identities.
    """

    finding_id: UUID
    operation_id: UUID
    source_document_id: UUID
    requirement_id: UUID | None
    fact_lineage_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    from_state_id: UUID
    to_state_id: UUID
    operation: OperationKind
    category: ProcurementCategory | None = None
    application_status: ApplicationStatus
    semantic_status: SemanticStatus
    comparison_reason: ComparisonReason
    materiality: MaterialityOutcome
    materiality_reason: MaterialityReason
    evidence_ids: tuple[UUID, ...] = ()
    revision_ids: tuple[UUID, ...] = ()
    superseded_by_finding_id: UUID | None = None

    @model_validator(mode="after")
    def one_subject(self) -> "CanonicalFinding":
        if (self.requirement_id is None) == (self.fact_lineage_id is None):
            raise ValueError("A finding concerns exactly one requirement or fact lineage")
        return self


class AppliedRevisionEvent(DomainModel):
    """An applied change that selected a new immutable requirement revision.

    For an accepted-fact update the requirement is null, fact_lineage_id names the baseline
    fact row, and the revision identities are the fact's from-state and to-state rows.
    """

    change_id: UUID
    operation_id: UUID
    source_document_id: UUID
    requirement_id: UUID | None
    fact_lineage_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    from_state_id: UUID
    to_state_id: UUID
    operation: OperationKind
    previous_revision_id: UUID | None = None
    revision_id: UUID
    evidence_ids: tuple[UUID, ...]
    comparison_reason: ComparisonReason | None = None

    @model_validator(mode="after")
    def one_subject(self) -> "AppliedRevisionEvent":
        if (self.requirement_id is None) == (self.fact_lineage_id is None):
            raise ValueError("An event concerns exactly one requirement or fact lineage")
        return self


class FindingReference(DomainModel):
    finding_ids: tuple[UUID, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_canonical_ids(self) -> "FindingReference":
        if len(set(self.finding_ids)) != len(self.finding_ids):
            raise ValueError("Finding references must be unique")
        object.__setattr__(self, "finding_ids", tuple(sorted(self.finding_ids, key=str)))
        return self


class ActionReference(DomainModel):
    action_id: UUID
    findings: FindingReference | None = None
    issue_ids: tuple[UUID, ...] = ()

    @model_validator(mode="after")
    def require_unique_source_references(self) -> "ActionReference":
        if len(set(self.issue_ids)) != len(self.issue_ids):
            raise ValueError("Action issue references must be unique")
        if self.findings is None and not self.issue_ids:
            raise ValueError("An action must reference at least one finding or issue")
        object.__setattr__(self, "issue_ids", tuple(sorted(self.issue_ids, key=str)))
        return self


class SummaryReference(DomainModel):
    summary_id: UUID
    findings: FindingReference | None = None

    @model_validator(mode="after")
    def canonical_finding_reference(self) -> "SummaryReference":
        if self.findings is not None:
            object.__setattr__(
                self,
                "findings",
                FindingReference(finding_ids=self.findings.finding_ids),
            )
        return self


class Coverage(DomainModel):
    status: CoverageStatus
    reasons: tuple[str, ...] = ()

    @model_validator(mode="after")
    def explain_limited_coverage(self) -> "Coverage":
        if self.status == CoverageStatus.COMPLETE and self.reasons:
            raise ValueError("Complete coverage cannot carry uncertainty reasons")
        if self.status != CoverageStatus.COMPLETE and not self.reasons:
            raise ValueError("Incomplete or unknown coverage needs an explicit reason")
        return self


def canonical_analysis_fingerprint(value: DomainModel) -> str:
    """Hash canonical contract JSON; callers provide canonical tuple ordering."""
    payload = json.dumps(value.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def canonical_findings(findings: tuple[CanonicalFinding, ...]) -> tuple[CanonicalFinding, ...]:
    return tuple(sorted(findings, key=lambda finding: str(finding.finding_id)))
