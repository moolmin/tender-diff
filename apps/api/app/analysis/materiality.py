"""Materiality-v1 classification and evidence-scoped observations."""

import hashlib
from dataclasses import dataclass
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.analysis.context import AnalysisContext, AnalysisContextError
from app.analysis.contracts import (
    ApplicationStatus,
    AppliedRevisionEvent,
    CanonicalFinding,
    ComparisonReason,
    MaterialityOutcome,
    MaterialityReason,
    SemanticStatus,
    canonical_findings,
)
from app.analysis.contracts import (
    Coverage as AnalysisCoverage,
)
from app.analysis.contracts import (
    CoverageStatus as AnalysisCoverageStatus,
)
from app.db.repositories import ExtractionRunRepository, SourceDocumentRepository
from app.domain.metadata import RequirementMetadata
from app.domain.models import ChangeRecord, DateValue, OperationKind, ReviewIssue
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    ProcurementCategory,
)
from app.extraction.normalization import NORMALIZATION_VERSION
from app.reconciliation.reconstruction import DocumentCoverage, next_fact_id

_CATEGORY_REASONS = {
    ProcurementCategory.DATE: (
        MaterialityReason.DATE_ADDED,
        MaterialityReason.DATE_REMOVED,
        MaterialityReason.DATE_CHANGED,
    ),
    ProcurementCategory.ELIGIBILITY: (
        MaterialityReason.ELIGIBILITY_ADDED,
        MaterialityReason.ELIGIBILITY_REMOVED,
        MaterialityReason.ELIGIBILITY_CHANGED,
    ),
    ProcurementCategory.MANDATORY_REQUIREMENT: (
        MaterialityReason.MANDATORY_ADDED,
        MaterialityReason.MANDATORY_REMOVED,
        MaterialityReason.MANDATORY_CHANGED,
    ),
    ProcurementCategory.SUBMISSION_DOCUMENT: (
        MaterialityReason.SUBMISSION_DOCUMENT_ADDED,
        MaterialityReason.SUBMISSION_DOCUMENT_REMOVED,
        MaterialityReason.SUBMISSION_DOCUMENT_CHANGED,
    ),
    ProcurementCategory.SUBMISSION_INSTRUCTION: (
        MaterialityReason.SUBMISSION_INSTRUCTION_ADDED,
        MaterialityReason.SUBMISSION_INSTRUCTION_REMOVED,
        MaterialityReason.SUBMISSION_INSTRUCTION_CHANGED,
    ),
    ProcurementCategory.EVALUATION_CRITERION: (
        MaterialityReason.EVALUATION_ADDED,
        MaterialityReason.EVALUATION_REMOVED,
        MaterialityReason.EVALUATION_CHANGED,
    ),
    ProcurementCategory.FINANCIAL_REQUIREMENT: (
        MaterialityReason.FINANCIAL_ADDED,
        MaterialityReason.FINANCIAL_REMOVED,
        MaterialityReason.FINANCIAL_CHANGED,
    ),
    ProcurementCategory.INSURANCE_REQUIREMENT: (
        MaterialityReason.INSURANCE_ADDED,
        MaterialityReason.INSURANCE_REMOVED,
        MaterialityReason.INSURANCE_CHANGED,
    ),
    ProcurementCategory.BONDING_REQUIREMENT: (
        MaterialityReason.BONDING_ADDED,
        MaterialityReason.BONDING_REMOVED,
        MaterialityReason.BONDING_CHANGED,
    ),
}


@dataclass(frozen=True, slots=True)
class SelectedProposalArtifact:
    """Unverified extraction proposals, kept outside canonical findings."""

    run_id: UUID
    source_document_id: UUID
    proposals: tuple[AmendmentProposal, ...]


@dataclass(frozen=True, slots=True)
class AnalysisObservations:
    """Current observations and unavailable historical observations are separate."""

    current_issues: tuple[ReviewIssue, ...]
    current_coverage: tuple[DocumentCoverage, ...]
    historical_issue_coverage: AnalysisCoverage
    historical_document_coverage: AnalysisCoverage
    selected_proposal_artifacts: tuple[SelectedProposalArtifact, ...]


def classify_materiality(
    change: ChangeRecord,
    *,
    before_metadata: RequirementMetadata | None,
    after_metadata: RequirementMetadata | None,
    semantic_status: SemanticStatus,
    comparison_reason: ComparisonReason,
    has_evidence: bool,
) -> tuple[ProcurementCategory | None, MaterialityOutcome, MaterialityReason]:
    """Apply only the approved category table and explicit metadata authorization."""
    metadata = (
        after_metadata
        if change.kind in {OperationKind.ADD, OperationKind.UPDATE}
        else before_metadata
    )
    category = metadata.category if metadata else None
    if not change.evidence_ids or not has_evidence:
        return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    if metadata is None or category is None or metadata.category_decision_id is None:
        return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    if change.kind == OperationKind.UPDATE and (
        before_metadata is None
        or before_metadata.category != category
        or before_metadata.category_decision_id is None
    ):
        return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    if category == ProcurementCategory.TENDER_METADATA:
        return (
            category,
            MaterialityOutcome.UNDETERMINED,
            MaterialityReason.TENDER_METADATA_UNSUPPORTED,
        )
    if category == ProcurementCategory.AMENDMENT_INSTRUCTION:
        return (
            category,
            MaterialityOutcome.UNDETERMINED,
            MaterialityReason.AMENDMENT_INSTRUCTION_UNSUPPORTED,
        )
    reasons = _CATEGORY_REASONS.get(category)
    if reasons is None:
        return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.CATEGORY_UNSUPPORTED
    added, removed, changed = reasons
    if change.kind == OperationKind.ADD:
        return category, MaterialityOutcome.MATERIAL, added
    if change.kind == OperationKind.REMOVE:
        return category, MaterialityOutcome.MATERIAL, removed
    if semantic_status != SemanticStatus.DIFFERENT:
        return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    if comparison_reason not in {
        ComparisonReason.TYPED_VALUE_CHANGED,
        ComparisonReason.APPROVED_VALUE_CHANGED,
    }:
        return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN

    if category == ProcurementCategory.DATE:
        typed_date = isinstance(change.previous_value, DateValue) and isinstance(
            change.new_value, DateValue
        )
        normalized = _normalized_pair(before_metadata, after_metadata, {"date", "datetime"})
        if not (typed_date or normalized):
            return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    elif category in {
        ProcurementCategory.FINANCIAL_REQUIREMENT,
        ProcurementCategory.BONDING_REQUIREMENT,
    }:
        if not _normalized_pair(before_metadata, after_metadata, {"money", "quantity"}):
            return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    elif category == ProcurementCategory.INSURANCE_REQUIREMENT:
        if not _normalized_pair(
            before_metadata,
            after_metadata,
            {"money", "quantity", "duration", "date", "datetime"},
        ):
            return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    elif not _normalized_pair(
        before_metadata,
        after_metadata,
        {"date", "datetime", "money", "quantity", "percentage", "score", "duration"},
    ):
        return category, MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN
    return category, MaterialityOutcome.MATERIAL, changed


def _normalized_pair(
    before: RequirementMetadata | None,
    after: RequirementMetadata | None,
    kinds: set[str],
) -> bool:
    if before is None or after is None:
        return False
    left, right = before.normalized, after.normalized
    if (before.normalized_decision_id is None and before.inherited_from_revision_id is None) or (
        after.normalized_decision_id is None and after.inherited_from_revision_id is None
    ):
        return False
    if left.status != "normalized" or right.status != "normalized":
        return False
    if left.kind not in kinds or left.kind != right.kind or left.version != right.version:
        return False
    if not left.operator or left.operator != right.operator:
        return False
    if left.kind == "money" and (not left.currency or left.currency != right.currency):
        return False
    if left.kind in {"quantity", "duration", "percentage", "score"} and (
        not left.unit or left.unit != right.unit
    ):
        return False
    if left.kind == "datetime" and (
        not left.timezone or not right.timezone or left.timezone != right.timezone
    ):
        return False
    if left.kind == "date" and (left.timezone is not None or right.timezone is not None):
        return False
    return True


def build_canonical_findings(context: AnalysisContext) -> tuple[CanonicalFinding, ...]:
    """Derive findings solely from in-range applied events and revision lineage."""
    revisions = {revision.id: revision for revision in context.reconstruction.prior_revisions}
    memberships: dict[UUID, dict[UUID, UUID]] = {}
    for membership in context.revision_memberships:
        memberships.setdefault(membership.state_id, {})[membership.requirement_id] = (
            membership.revision_id
        )
    evidence_by_id = {item.id: item for item in context.evidence}
    findings_by_event: list[tuple[int, CanonicalFinding]] = []
    for event_index, change in enumerate(context.applied_events):
        lineage_id = _fact_lineage_id(context, change)
        if lineage_id is not None:
            # Accepted facts carry no approved metadata, so fact findings stay undetermined.
            before_id = change.accepted_fact_id
            after_id = next_fact_id(change.to_state_id, before_id)
            before_metadata = after_metadata = None
        else:
            before_id = memberships.get(change.from_state_id, {}).get(change.requirement_id)
            after_id = memberships.get(change.to_state_id, {}).get(change.requirement_id)
            before_revision = revisions.get(before_id) if before_id else None
            after_revision = revisions.get(after_id) if after_id else None
            before_metadata = before_revision.metadata if before_revision else None
            after_metadata = after_revision.metadata if after_revision else None
        if change.kind == OperationKind.UPDATE:
            from app.analysis.comparison import compare_values

            comparison = compare_values(
                change.previous_value, change.new_value, before_metadata, after_metadata
            )
            semantic_status, comparison_reason = comparison.semantic_status, comparison.reason
            if comparison.reason == ComparisonReason.METADATA_ONLY:
                continue
            if not comparison.stored_value_changed and not comparison.metadata_changed:
                continue
        else:
            semantic_status = SemanticStatus.NOT_APPLICABLE
            comparison_reason = ComparisonReason.IDENTICAL
        category, outcome, reason = classify_materiality(
            change,
            before_metadata=before_metadata,
            after_metadata=after_metadata,
            semantic_status=semantic_status,
            comparison_reason=comparison_reason,
            has_evidence=all(
                item in evidence_by_id
                and evidence_by_id[item].tender_id == context.tender_id
                and evidence_by_id[item].source_document_id == change.source_document_id
                for item in change.evidence_ids
            ),
        )
        revision_ids = tuple(dict.fromkeys(item for item in (before_id, after_id) if item))
        findings_by_event.append(
            (
                event_index,
                CanonicalFinding(
                    finding_id=change.id,
                    operation_id=change.operation_id,
                    source_document_id=change.source_document_id,
                    requirement_id=change.requirement_id,
                    fact_lineage_id=lineage_id,
                    from_state_id=change.from_state_id,
                    to_state_id=change.to_state_id,
                    operation=change.kind,
                    category=category,
                    application_status=ApplicationStatus.APPLIED,
                    semantic_status=semantic_status,
                    comparison_reason=comparison_reason,
                    materiality=outcome,
                    materiality_reason=reason,
                    evidence_ids=change.evidence_ids,
                    revision_ids=revision_ids,
                ),
            )
        )
    findings = []
    for index, finding in findings_by_event:
        successor = next(
            (
                later
                for later_index, later in findings_by_event
                if later_index > index
                and (later.requirement_id, later.fact_lineage_id)
                == (finding.requirement_id, finding.fact_lineage_id)
                and later.materiality
                in {MaterialityOutcome.MATERIAL, MaterialityOutcome.UNDETERMINED}
            ),
            None,
        )
        findings.append(
            finding.model_copy(
                update={"superseded_by_finding_id": successor.finding_id if successor else None}
            )
        )
    return canonical_findings(tuple(findings))


def build_applied_revision_events(context: AnalysisContext) -> tuple[AppliedRevisionEvent, ...]:
    """Expose in-range applied revisions in persisted change order."""
    from app.analysis.comparison import compare_values

    memberships = {
        (item.state_id, item.requirement_id): item.revision_id
        for item in context.revision_memberships
    }
    revisions = {item.id: item for item in context.reconstruction.prior_revisions}
    events = []
    for change in context.applied_events:
        lineage_id = _fact_lineage_id(context, change)
        if lineage_id is not None:
            events.append(
                AppliedRevisionEvent(
                    change_id=change.id,
                    operation_id=change.operation_id,
                    source_document_id=change.source_document_id,
                    requirement_id=None,
                    fact_lineage_id=lineage_id,
                    from_state_id=change.from_state_id,
                    to_state_id=change.to_state_id,
                    operation=change.kind,
                    previous_revision_id=change.accepted_fact_id,
                    revision_id=next_fact_id(change.to_state_id, change.accepted_fact_id),
                    evidence_ids=change.evidence_ids,
                    comparison_reason=compare_values(
                        change.previous_value, change.new_value
                    ).reason,
                )
            )
            continue
        revision_id = memberships.get((change.to_state_id, change.requirement_id))
        if revision_id is None:
            continue  # A removal has an applied change but no successor revision.
        previous_id = memberships.get((change.from_state_id, change.requirement_id))
        before = revisions.get(previous_id) if previous_id else None
        after = revisions[revision_id]
        comparison_reason = (
            compare_values(
                change.previous_value, change.new_value, before.metadata, after.metadata
            ).reason
            if before is not None
            and change.previous_value is not None
            and change.new_value is not None
            else None
        )
        events.append(
            AppliedRevisionEvent(
                change_id=change.id,
                operation_id=change.operation_id,
                source_document_id=change.source_document_id,
                requirement_id=change.requirement_id,
                from_state_id=change.from_state_id,
                to_state_id=change.to_state_id,
                operation=change.kind,
                previous_revision_id=previous_id,
                revision_id=revision_id,
                evidence_ids=change.evidence_ids,
                comparison_reason=comparison_reason,
            )
        )
    return tuple(events)


def _fact_lineage_id(context: AnalysisContext, change: ChangeRecord) -> UUID | None:
    if change.accepted_fact_id is None:
        return None
    lineage_id = context.fact_lineage.get(change.accepted_fact_id)
    if lineage_id is None:
        raise AnalysisContextError("broken_history:fact_lineage_missing")
    return lineage_id


def aggregate_coverage(coverage: tuple[DocumentCoverage, ...]) -> AnalysisCoverage:
    if not coverage:
        return AnalysisCoverage(
            status=AnalysisCoverageStatus.UNKNOWN, reasons=("coverage_unavailable",)
        )
    reasons = tuple(
        sorted(
            {
                f"{item.status.value}:{item.reason or 'unresolved_references'}"
                for item in coverage
                if item.status.value != "complete"
            }
        )
    )
    if not reasons:
        return AnalysisCoverage(status=AnalysisCoverageStatus.COMPLETE)
    status = (
        AnalysisCoverageStatus.UNKNOWN
        if any(item.status.value == "unknown" for item in coverage)
        else AnalysisCoverageStatus.INCOMPLETE
    )
    return AnalysisCoverage(status=status, reasons=reasons)


def assemble_observations(
    session: Session,
    context: AnalysisContext,
    *,
    unresolved_artifact_ids: tuple[UUID, ...] = (),
) -> AnalysisObservations:
    """Load only explicitly selected, valid artifacts; never infer a latest run."""
    artifacts = tuple(
        _load_selected_proposal_artifact(session, context.tender_id, run_id)
        for run_id in sorted(unresolved_artifact_ids, key=str)
    )
    return AnalysisObservations(
        current_issues=context.current_issues,
        current_coverage=context.current_coverage,
        historical_issue_coverage=AnalysisCoverage(
            status=AnalysisCoverageStatus.UNKNOWN,
            reasons=("historical_review_issue_history_unavailable",),
        ),
        historical_document_coverage=AnalysisCoverage(
            status=AnalysisCoverageStatus.UNKNOWN,
            reasons=("historical_document_coverage_unavailable",),
        ),
        selected_proposal_artifacts=artifacts,
    )


def _load_selected_proposal_artifact(
    session: Session, tender_id: UUID, run_id: UUID
) -> SelectedProposalArtifact:
    run = ExtractionRunRepository(session).get(run_id)
    if run is None:
        raise AnalysisContextError("selected_unresolved_artifact_missing")
    source = SourceDocumentRepository(session).get_by_id(run.source_document_id)
    if source is None or source.tender_id != tender_id:
        raise AnalysisContextError("selected_unresolved_artifact_tender_mismatch")
    if run.outcome != "success" or run.result_artifact is None:
        raise AnalysisContextError("selected_unresolved_artifact_unavailable")
    artifact = run.result_artifact
    try:
        output_json = artifact["output"]
        output = TypeAdapter(AmendmentDocumentExtraction).validate_json(
            canonical_artifact_bytes(output_json)
        )
        normalization = artifact["normalization"]
        canonical = canonical_artifact_bytes(artifact)
        digest = hashlib.sha256(canonical).hexdigest()
        if (
            artifact.get("schema_version") != "1"
            or run.configuration["document_kind"] != "amendment"
            or source.kind.value != "amendment"
            or run.source_sha256 != source.content_sha256
            or output.document_kind != "amendment"
            or normalization["document_kind"] != "amendment"
            or normalization["source_document_id"] != str(source.id)
            or normalization["source_sha256"] != source.content_sha256
            or normalization["version"] != NORMALIZATION_VERSION
            or len(canonical) != run.configuration["artifact_size_bytes"]
            or digest != run.configuration["artifact_sha256"]
        ):
            raise ValueError("artifact provenance mismatch")
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        raise AnalysisContextError("selected_unresolved_artifact_invalid") from exc
    return SelectedProposalArtifact(run_id, source.id, output.proposals)
