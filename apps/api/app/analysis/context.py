"""Consistent reads and deterministic state-range change detection."""

import json
from dataclasses import dataclass, field
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.comparison import compare_values
from app.analysis.contracts import ComparisonResult
from app.db.models import (
    AmendmentAcceptanceRecord,
    ChangeRecordORM,
    TenderStateRecord,
)
from app.db.models import (
    RequirementRevision as RequirementRevisionRecord,
)
from app.db.repositories import (
    AmendmentRepository,
    EvidenceRepository,
    RepositoryIntegrityError,
    ReviewIssueRepository,
    SourceDocumentRepository,
    TenderStateRepository,
)
from app.domain.models import ChangeRecord, EvidenceSpan, Requirement, ReviewIssue, TenderState
from app.reconciliation.models import StateReference
from app.reconciliation.operations import AmendmentReviewDecision, resolve_amendment_operation
from app.reconciliation.reconstruction import (
    DocumentCoverage,
    DocumentProcessingEvidence,
    ReconstructionInputs,
    ReconstructionIntegrityError,
    ReconstructionResult,
    RequirementRevision,
    RevisionMembership,
    build_document_coverage,
    fact_lineage,
    reconstruct_state,
    validate_review_issues,
)


class AnalysisContextError(ValueError):
    """Requested snapshots or their persisted history cannot be analyzed."""


@dataclass(frozen=True, slots=True)
class RequirementChange:
    requirement_id: UUID
    before: Requirement | None
    after: Requirement | None
    before_revision: RequirementRevision | None
    after_revision: RequirementRevision | None
    comparison: ComparisonResult | None


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    tender_id: UUID
    baseline: StateReference
    target: StateReference
    baseline_state: TenderState
    target_state: TenderState
    net_changes: tuple[RequirementChange, ...]
    applied_events: tuple[ChangeRecord, ...]
    revision_memberships: tuple[RevisionMembership, ...]
    evidence: tuple[EvidenceSpan, ...]
    reconstruction: ReconstructionResult
    current_issues: tuple[ReviewIssue, ...]
    current_coverage: tuple[DocumentCoverage, ...]
    # Accepted-fact row identity (any replayed snapshot) -> its baseline fact row identity.
    fact_lineage: dict[UUID, UUID] = field(default_factory=dict)


def begin_analysis_read(session: Session) -> None:
    """Start the caller-owned transaction with PostgreSQL snapshot/read-only flags."""
    if session.in_transaction():
        raise AnalysisContextError("analysis_session_transaction_already_started")
    session.connection(
        execution_options={
            "isolation_level": "REPEATABLE READ",
            "postgresql_readonly": True,
        }
    )


def load_analysis_context(
    session: Session,
    *,
    tender_id: UUID,
    baseline_state_id: UUID,
    target_state_id: UUID,
) -> AnalysisContext:
    """Load and reconstruct the selected range inside one PostgreSQL read snapshot."""
    begin_analysis_read(session)
    return _load_analysis_context(
        session,
        tender_id=tender_id,
        baseline_state_id=baseline_state_id,
        target_state_id=target_state_id,
    )


def _load_analysis_context(
    session: Session,
    *,
    tender_id: UUID,
    baseline_state_id: UUID,
    target_state_id: UUID,
) -> AnalysisContext:
    state_records = tuple(
        session.scalars(
            select(TenderStateRecord)
            .where(TenderStateRecord.tender_id == tender_id)
            .order_by(TenderStateRecord.version)
        )
    )
    selected_record = next((row for row in state_records if row.id == target_state_id), None)
    if selected_record is None:
        other_tender = session.get(TenderStateRecord, target_state_id)
        if other_tender is not None:
            raise AnalysisContextError("selected_snapshot_tender_mismatch")
        raise AnalysisContextError("selected_snapshot_missing")
    baseline_record = next((row for row in state_records if row.id == baseline_state_id), None)
    if baseline_record is None:
        other_tender = session.get(TenderStateRecord, baseline_state_id)
        if other_tender is not None:
            raise AnalysisContextError("selected_snapshot_tender_mismatch")
        raise AnalysisContextError("selected_snapshot_missing")
    if baseline_record.version >= selected_record.version:
        raise AnalysisContextError("invalid_snapshot_range")
    rows = tuple(row for row in state_records if row.version <= selected_record.version)
    if not rows or rows[-1].version != selected_record.version:
        raise AnalysisContextError("broken_history:selected_snapshot_range_incomplete")
    states = TenderStateRepository(session)
    snapshots = tuple(states.get(tender_id, row.version) for row in rows)
    if any(state is None for state in snapshots):
        raise AnalysisContextError("broken_history:selected_snapshot_range_incomplete")
    snapshots = tuple(state for state in snapshots if state is not None)
    # Detect incomplete revision lineage before operation resolution consumes prior states.
    for state in snapshots:
        revision_ids = states.revision_map(tender_id, state.id)
        if set(revision_ids) != {item.id for item in state.requirements} or any(
            session.get(RequirementRevisionRecord, revision_id) is None
            for revision_id in revision_ids.values()
        ):
            raise AnalysisContextError("broken_history:revision_membership_missing")
    state_ids = {state.id for state in snapshots}
    if len(state_ids) != len(snapshots) or any(
        right.version != left.version + 1
        for left, right in zip(snapshots, snapshots[1:], strict=False)
    ):
        raise AnalysisContextError("broken_history:snapshot_version_gap")
    persisted_change_rows = tuple(
        session.execute(
            select(ChangeRecordORM.id, ChangeRecordORM.to_state_id).where(
                ChangeRecordORM.tender_id == tender_id,
                ChangeRecordORM.to_state_id.in_(state_ids),
            )
        )
    )
    persisted_change_ids_by_state: dict[UUID, set[UUID]] = {}
    for change_id, state_id in persisted_change_rows:
        persisted_change_ids_by_state.setdefault(state_id, set()).add(change_id)
    state_change_ids_by_state = {state.id: set(state.applied_change_ids) for state in snapshots}
    if any(
        state_change_ids_by_state[state.id] - persisted_change_ids_by_state.get(state.id, set())
        for state in snapshots
    ):
        raise AnalysisContextError("broken_history:applied_change_missing")
    if any(
        persisted_change_ids_by_state.get(state.id, set()) - state_change_ids_by_state[state.id]
        for state in snapshots
    ):
        raise AnalysisContextError("broken_history:snapshot_change_id_mismatch")

    source_repository = SourceDocumentRepository(session)
    source_list = []
    while True:
        page = source_repository.list_for_tender(tender_id, limit=100, offset=len(source_list))
        source_list.extend(page)
        if len(page) < 100:
            break
    sources = tuple(source_list)
    target_sources = tuple(
        source
        for source in sources
        if source.kind.value == "original"
        or (
            source.amendment_order is not None
            and source.amendment_order <= selected_record.as_of_order
        )
    )
    amendment_repository = AmendmentRepository(session)
    changes = tuple(
        change
        for state in snapshots
        for change_id in state.applied_change_ids
        if (change := amendment_repository.get_change(tender_id, change_id)) is not None
    )
    if len(changes) != sum(len(state.applied_change_ids) for state in snapshots):
        raise AnalysisContextError("broken_history:applied_change_missing")
    operation_ids = {change.operation_id for change in changes}
    operations = []
    for operation_id in sorted(operation_ids, key=str):
        operation = amendment_repository.get_operation(tender_id, operation_id)
        acceptance = session.get(AmendmentAcceptanceRecord, operation_id)
        if operation is None or acceptance is None:
            raise AnalysisContextError("broken_history:applied_operation_missing")
        try:
            decision = AmendmentReviewDecision.model_validate_json(
                json.dumps(acceptance.decision_snapshot)
            )
        except (ValidationError, ValueError, TypeError) as exc:
            raise AnalysisContextError("broken_history:authorization_snapshot_invalid") from exc
        prior = next((state for state in snapshots if state.id == decision.prior_state.id), None)
        if prior is None:
            raise AnalysisContextError("broken_history:authorization_state_missing")
        try:
            resolved = resolve_amendment_operation(
                session,
                decision=decision,
                prior_state=prior,
                sources=target_sources,
                historical_replay=True,
            )
        except (ValueError, RepositoryIntegrityError) as exc:
            raise AnalysisContextError("broken_history:operation_resolution_failed") from exc
        if resolved.accepted is None or resolved.accepted.operation != operation:
            raise AnalysisContextError("broken_history:operation_resolution_mismatch")
        operations.append(resolved.accepted)

    revisions_by_id = {}
    memberships = []
    evidence_ids: set[UUID] = set()
    current_issues = ReviewIssueRepository(session).list_unresolved(tender_id)
    evidence_ids.update(
        evidence_id for issue in current_issues for evidence_id in issue.evidence_ids
    )
    for state in snapshots:
        revision_ids = states.revision_map(tender_id, state.id)
        metadata = states.revision_metadata_map(tender_id, state.id)
        requirement_by_id = {item.id: item for item in state.requirements}
        for requirement_id, revision_id in revision_ids.items():
            requirement = requirement_by_id.get(requirement_id)
            record = session.get(RequirementRevisionRecord, revision_id)
            if requirement is None or record is None:
                raise AnalysisContextError("broken_history:revision_membership_missing")
            revision = RequirementRevision(
                id=revision_id,
                requirement=requirement,
                introduced_in_state_id=record.introduced_in_state_id,
                source_document_id=record.source_document_id,
                metadata=metadata.get(requirement_id),
            )
            existing = revisions_by_id.setdefault(revision_id, revision)
            if existing != revision:
                raise AnalysisContextError("broken_history:revision_identity_mismatch")
            memberships.append(
                RevisionMembership(
                    state_id=state.id, requirement_id=requirement_id, revision_id=revision_id
                )
            )
            evidence_ids.update(requirement.evidence_ids)
        evidence_ids.update(
            evidence_id for fact in state.accepted_facts for evidence_id in fact.evidence_ids
        )
    evidence_ids.update(evidence_id for change in changes for evidence_id in change.evidence_ids)
    evidence_ids.update(
        evidence_id for operation in operations for evidence_id in operation.operation.evidence_ids
    )
    evidence = EvidenceRepository(session).list_by_ids(
        tender_id, tuple(sorted(evidence_ids, key=str))
    )
    current_operation_map = {item.operation.id: item.operation for item in operations}
    for issue in current_issues:
        if issue.operation_id is not None and issue.operation_id not in current_operation_map:
            operation = amendment_repository.get_operation(tender_id, issue.operation_id)
            if operation is None:
                continue
            current_operation_map[operation.id] = operation
    try:
        validate_review_issues(
            current_issues,
            tender_id,
            {source.id: source for source in sources},
            {item.id: item for item in evidence},
            current_operation_map,
        )
    except ReconstructionIntegrityError as exc:
        raise AnalysisContextError(f"broken_history:{exc.reason}") from exc
    current_coverage = build_document_coverage(
        sources,
        tuple(
            DocumentProcessingEvidence(source_document_id=source.id, processed=False)
            for source in sources
        ),
    )
    original = next((source for source in target_sources if source.kind.value == "original"), None)
    if original is None:
        raise AnalysisContextError("broken_history:original_source_missing")
    processing = tuple(
        DocumentProcessingEvidence(source_document_id=source.id, processed=False)
        for source in target_sources
    )
    inputs = ReconstructionInputs(
        tender_id=tender_id,
        original_source_document_id=original.id,
        sources=target_sources,
        snapshots=snapshots,
        operations=tuple(operations),
        changes=changes,
        revisions=tuple(revisions_by_id.values()),
        memberships=tuple(memberships),
        evidence=evidence,
        unresolved_operations=(),
        issues=(),
        processing=processing,
    )
    return build_analysis_context(
        inputs,
        tender_id=tender_id,
        baseline_state_id=baseline_state_id,
        target_state_id=target_state_id,
        current_issues=current_issues,
        current_coverage=current_coverage,
    )


def build_analysis_context(
    inputs: ReconstructionInputs,
    *,
    tender_id: UUID,
    baseline_state_id: UUID,
    target_state_id: UUID,
    current_issues: tuple[ReviewIssue, ...],
    current_coverage: tuple[DocumentCoverage, ...],
) -> AnalysisContext:
    """Validate explicit endpoints and derive net and event views from one history."""
    snapshots = sorted(inputs.snapshots, key=lambda state: state.version)
    if tender_id != inputs.tender_id:
        raise AnalysisContextError("selected_tender_mismatch")
    by_id = {state.id: state for state in snapshots}
    baseline = by_id.get(baseline_state_id)
    target = by_id.get(target_state_id)
    if baseline is None or target is None:
        raise AnalysisContextError("selected_snapshot_missing")
    if baseline.tender_id != inputs.tender_id or target.tender_id != inputs.tender_id:
        raise AnalysisContextError("selected_snapshot_tender_mismatch")
    if baseline.version >= target.version:
        raise AnalysisContextError("invalid_snapshot_range")
    history = tuple(state for state in snapshots if state.version <= target.version)
    if not history or history[-1].id != target.id:
        raise AnalysisContextError("broken_history:selected_snapshot_range_incomplete")
    history_ids = {state.id for state in history}
    change_ids = {change_id for state in history for change_id in state.applied_change_ids}
    operations_by_change = {change.id: change.operation_id for change in inputs.changes}
    operation_ids = {
        operations_by_change[change_id]
        for change_id in change_ids
        if change_id in operations_by_change
    }
    allowed_sources = {
        source.id
        for source in inputs.sources
        if source.kind.value == "original"
        or (source.amendment_order is not None and source.amendment_order <= target.as_of_order)
    }
    replay_inputs = inputs.model_copy(
        update={
            "sources": tuple(source for source in inputs.sources if source.id in allowed_sources),
            "snapshots": history,
            "operations": tuple(
                operation
                for operation in inputs.operations
                if operation.operation.id in operation_ids
            ),
            "changes": tuple(change for change in inputs.changes if change.id in change_ids),
            "revisions": tuple(
                revision
                for revision in inputs.revisions
                if revision.introduced_in_state_id in history_ids
            ),
            "memberships": tuple(
                item for item in inputs.memberships if item.state_id in history_ids
            ),
            "unresolved_operations": tuple(
                item
                for item in inputs.unresolved_operations
                if item.operation.source_document_id in allowed_sources
            ),
            "processing": tuple(
                item for item in inputs.processing if item.source_document_id in allowed_sources
            ),
            "issues": (),
        }
    )
    try:
        replay = reconstruct_state(replay_inputs)
    except ReconstructionIntegrityError as exc:
        raise AnalysisContextError(f"broken_history:{exc.reason}") from exc

    revision_by_id = {revision.id: revision for revision in inputs.revisions}
    state_revisions = {
        state_id: {
            requirement_id: revision_by_id.get(revision_id)
            for requirement_id, revision_id in (
                (item.requirement_id, item.revision_id)
                for item in inputs.memberships
                if item.state_id == state_id
            )
        }
        for state_id in (baseline.id, target.id)
    }
    before = {item.id: item for item in baseline.requirements}
    after = {item.id: item for item in target.requirements}
    changed_ids = sorted(
        (
            requirement_id
            for requirement_id in before.keys() | after.keys()
            if before.get(requirement_id) != after.get(requirement_id)
            or state_revisions[baseline.id].get(requirement_id)
            != state_revisions[target.id].get(requirement_id)
        ),
        key=str,
    )
    net_changes = []
    for requirement_id in changed_ids:
        left, right = before.get(requirement_id), after.get(requirement_id)
        left_revision = state_revisions[baseline.id].get(requirement_id)
        right_revision = state_revisions[target.id].get(requirement_id)
        comparison = (
            compare_values(left.value, right.value, left_revision.metadata, right_revision.metadata)
            if left and right and left_revision and right_revision
            else None
        )
        net_changes.append(
            RequirementChange(
                requirement_id, left, right, left_revision, right_revision, comparison
            )
        )
    baseline_index = snapshots.index(baseline)
    target_index = snapshots.index(target)
    event_ids = {
        change_id
        for state in snapshots[baseline_index + 1 : target_index + 1]
        for change_id in state.applied_change_ids
    }
    applied_events = tuple(change for change in replay.applied_changes if change.id in event_ids)
    return AnalysisContext(
        tender_id=inputs.tender_id,
        baseline=StateReference(
            id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
        ),
        target=StateReference(id=target.id, version=target.version, as_of_order=target.as_of_order),
        baseline_state=baseline,
        target_state=target,
        net_changes=tuple(net_changes),
        applied_events=applied_events,
        revision_memberships=tuple(
            item
            for item in replay_inputs.memberships
            if item.state_id in {state.id for state in history}
        ),
        evidence=inputs.evidence,
        reconstruction=replay,
        current_issues=current_issues,
        current_coverage=current_coverage,
        fact_lineage=fact_lineage(history),
    )
