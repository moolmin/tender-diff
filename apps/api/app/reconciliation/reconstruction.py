"""Deterministic replay and integrity checks over an explicit tender history."""

import json
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator

from app.domain.metadata import RequirementMetadata
from app.domain.models import (
    AcceptedFact,
    AddRequirement,
    AmendmentOperation,
    ChangeRecord,
    DocumentKind,
    DomainModel,
    EvidenceSpan,
    RemoveRequirement,
    Requirement,
    ReviewIssue,
    SourceDocument,
    TenderState,
    UpdateAcceptedFact,
    UpdateRequirement,
)
from app.parsing.models import OCRAssessmentStatus, ParsingStatus
from app.reconciliation.models import AcceptedAmendmentOperation, CoverageStatus, DocumentCoverage


class ReconstructionIntegrityError(ValueError):
    """History cannot be replayed without inventing or dropping state."""

    def __init__(self, reason: str, references: tuple[UUID, ...] = ()) -> None:
        self.reason = reason
        self.references = references
        super().__init__(f"{reason}: {', '.join(map(str, references))}" if references else reason)


class RequirementRevision(DomainModel):
    id: UUID
    requirement: Requirement
    introduced_in_state_id: UUID
    source_document_id: UUID
    metadata: RequirementMetadata | None = None


class RevisionMembership(DomainModel):
    state_id: UUID
    requirement_id: UUID
    revision_id: UUID


class UnresolvedOperation(DomainModel):
    operation: AmendmentOperation
    reason: str = Field(min_length=1)


class DocumentProcessingEvidence(DomainModel):
    """Explicit selection of processing evidence; no parse run is inferred."""

    source_document_id: UUID
    processed: bool
    parse_run_id: UUID | None = None
    artifact_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    outcome: ParsingStatus | None = None
    ocr_assessment: OCRAssessmentStatus | None = None
    extraction_coverage: CoverageStatus = CoverageStatus.UNKNOWN

    @model_validator(mode="after")
    def consistent_selection(self):
        if self.processed and self.parse_run_id is None:
            raise ValueError("Processed coverage requires an explicit parse run")
        if (self.parse_run_id is None) != (self.outcome is None):
            raise ValueError("Parse run and outcome must be supplied together")
        if (
            self.outcome != ParsingStatus.FAILED
            and self.outcome is not None
            and self.artifact_sha256 is None
        ):
            raise ValueError("Non-failed parse outcomes require an artifact identity")
        return self


class ReconstructionInputs(DomainModel):
    tender_id: UUID
    original_source_document_id: UUID
    sources: tuple[SourceDocument, ...] = Field(min_length=1)
    snapshots: tuple[TenderState, ...] = Field(min_length=1)
    operations: tuple[AcceptedAmendmentOperation, ...] = ()
    changes: tuple[ChangeRecord, ...] = ()
    revisions: tuple[RequirementRevision, ...] = ()
    memberships: tuple[RevisionMembership, ...] = ()
    evidence: tuple[EvidenceSpan, ...] = ()
    unresolved_operations: tuple[UnresolvedOperation, ...] = ()
    issues: tuple[ReviewIssue, ...] = ()
    processing: tuple[DocumentProcessingEvidence, ...]

    @model_validator(mode="after")
    def validate_identities(self):
        source_ids = [item.id for item in self.sources]
        if len(source_ids) != len(set(source_ids)) or set(source_ids) != {
            item.source_document_id for item in self.processing
        }:
            raise ValueError("Sources and explicit processing evidence must match uniquely")
        originals = [item for item in self.sources if item.kind == DocumentKind.ORIGINAL]
        if len(originals) != 1 or originals[0].id != self.original_source_document_id:
            raise ValueError("Exactly one selected original source is required")
        if any(item.tender_id != self.tender_id for item in self.sources + self.snapshots):
            raise ValueError("History sources and snapshots must belong to the selected tender")
        if len({item.id for item in self.snapshots}) != len(self.snapshots):
            raise ValueError("Snapshot identities must be unique")
        processing_ids = [item.source_document_id for item in self.processing]
        if len(processing_ids) != len(set(processing_ids)):
            raise ValueError("Processing evidence must be unique per source")
        if len({item.operation.id for item in self.operations}) != len(self.operations):
            raise ValueError("Operation identities must be unique")
        if len({item.id for item in self.changes}) != len(self.changes):
            raise ValueError("Change identities must be unique")
        if len({item.id for item in self.revisions}) != len(self.revisions):
            raise ValueError("Revision identities must be unique")
        if len({(item.state_id, item.requirement_id) for item in self.memberships}) != len(
            self.memberships
        ):
            raise ValueError("Revision memberships must be unique")
        if len({item.id for item in self.evidence}) != len(self.evidence):
            raise ValueError("Evidence identities must be unique")
        source_map = {item.id: item for item in self.sources}
        if any(
            accepted.operation.tender_id != self.tender_id
            or accepted.operation.source_document_id not in source_map
            or source_map[accepted.operation.source_document_id].kind != DocumentKind.AMENDMENT
            or source_map[accepted.operation.source_document_id].content_sha256
            != accepted.source_sha256
            for accepted in self.operations
        ):
            raise ValueError("Accepted operations must bind supplied amendment sources")
        unresolved_ids = [item.operation.id for item in self.unresolved_operations]
        if len(unresolved_ids) != len(set(unresolved_ids)):
            raise ValueError("Unresolved operation identities must be unique")
        accepted_by_id = {item.operation.id: item.operation for item in self.operations}
        if any(
            item.operation.id in accepted_by_id
            and item.operation != accepted_by_id[item.operation.id]
            for item in self.unresolved_operations
        ):
            raise ValueError("Overlapping accepted and unresolved operations must match exactly")
        if any(
            item.operation.tender_id != self.tender_id
            or item.operation.source_document_id not in source_map
            or source_map[item.operation.source_document_id].kind != DocumentKind.AMENDMENT
            for item in self.unresolved_operations
        ):
            raise ValueError("Unresolved operations must reference supplied amendment sources")
        return self


class ReconstructionResult(DomainModel):
    tender_id: UUID
    current_state: TenderState
    active_requirements: tuple[Requirement, ...]
    prior_revisions: tuple[RequirementRevision, ...]
    applied_changes: tuple[ChangeRecord, ...]
    unresolved_operations: tuple[UnresolvedOperation, ...]
    issues: tuple[ReviewIssue, ...]
    coverage: tuple[DocumentCoverage, ...]
    complete: bool


def reconstruct_state(inputs: ReconstructionInputs) -> ReconstructionResult:
    """Replay accepted operations, validate every snapshot and preserve explicit limits."""
    snapshots = inputs.snapshots
    baseline = snapshots[0]
    if baseline.as_of_order != 0 or baseline.version != 1 or baseline.applied_change_ids:
        raise ReconstructionIntegrityError("invalid_baseline", (baseline.id,))
    sources = {item.id: item for item in inputs.sources}
    operations = {item.operation.id: item for item in inputs.operations}
    revisions = {item.id: item for item in inputs.revisions}
    evidence = {item.id: item for item in inputs.evidence}
    memberships: dict[UUID, dict[UUID, UUID]] = {}
    for item in inputs.memberships:
        memberships.setdefault(item.state_id, {})[item.requirement_id] = item.revision_id
    changes_by_state: dict[UUID, list[ChangeRecord]] = {}
    for change in inputs.changes:
        changes_by_state.setdefault(change.to_state_id, []).append(change)
    if set(changes_by_state) - {state.id for state in snapshots[1:]}:
        raise ReconstructionIntegrityError(
            "change_references_missing_snapshot",
            tuple(set(changes_by_state) - {s.id for s in snapshots}),
        )
    if any(item.state_id not in {state.id for state in snapshots} for item in inputs.memberships):
        raise ReconstructionIntegrityError(
            "membership_references_missing_snapshot",
            tuple(
                item.state_id
                for item in inputs.memberships
                if item.state_id not in {s.id for s in snapshots}
            ),
        )
    all_applied_ids: list[UUID] = []
    active = {item.id: item for item in baseline.requirements}
    accepted_facts = baseline.accepted_facts
    active_revisions = dict(memberships.get(baseline.id, {}))
    active_metadata = {
        requirement_id: revision.metadata
        for requirement_id, revision_id in active_revisions.items()
        if (revision := revisions.get(revision_id)) is not None
    }
    if set(active) != set(active_revisions):
        raise ReconstructionIntegrityError("baseline_revision_membership_mismatch", (baseline.id,))
    for requirement in baseline.requirements:
        revision = revisions.get(active_revisions[requirement.id])
        if revision is None or revision.requirement != requirement:
            raise ReconstructionIntegrityError(
                "baseline_revision_missing_or_mismatched", (requirement.id,)
            )
        if revision.source_document_id != inputs.original_source_document_id:
            raise ReconstructionIntegrityError("baseline_revision_source_mismatch", (revision.id,))
        _require_evidence(
            requirement.evidence_ids, evidence, inputs.tender_id, inputs.original_source_document_id
        )
    _validate_facts(accepted_facts, evidence, sources, inputs.tender_id, baseline.id)

    ordered_changes: list[ChangeRecord] = []
    previous = baseline
    for state in snapshots[1:]:
        if state.version != previous.version + 1:
            raise ReconstructionIntegrityError("snapshot_version_gap", (previous.id, state.id))
        if state.as_of_order < previous.as_of_order:
            raise ReconstructionIntegrityError("snapshot_order_regressed", (previous.id, state.id))
        if state.as_of_order not in {previous.as_of_order, previous.as_of_order + 1}:
            raise ReconstructionIntegrityError("snapshot_order_gap", (previous.id, state.id))
        batch = changes_by_state.get(state.id, [])
        if not batch or any(change.from_state_id != previous.id for change in batch):
            raise ReconstructionIntegrityError("change_chain_mismatch", (previous.id, state.id))
        if tuple(change.id for change in batch) != state.applied_change_ids:
            raise ReconstructionIntegrityError(
                "applied_change_ids_mismatch", (state.id, *state.applied_change_ids)
            )
        if len({change.operation_id for change in batch}) != len(batch):
            raise ReconstructionIntegrityError(
                "duplicate_operation_in_snapshot", tuple(c.operation_id for c in batch)
            )
        changed_requirements: set[UUID] = set()
        fact_updates: dict[UUID, UpdateAcceptedFact] = {}
        prior_facts = {item.id: item for item in accepted_facts}
        for change in batch:
            accepted = operations.get(change.operation_id)
            if accepted is None:
                raise ReconstructionIntegrityError(
                    "applied_operation_missing", (change.operation_id, change.id)
                )
            op = accepted.operation
            source = sources.get(op.source_document_id)
            if (
                source is None
                or source.kind != DocumentKind.AMENDMENT
                or source.tender_id != inputs.tender_id
            ):
                raise ReconstructionIntegrityError(
                    "operation_source_missing", (op.id, op.source_document_id)
                )
            if (
                source.amendment_order != state.as_of_order
                or op.source_document_id != change.source_document_id
            ):
                raise ReconstructionIntegrityError(
                    "operation_source_order_mismatch", (op.id, source.id, state.id)
                )
            if (
                change.tender_id != inputs.tender_id
                or change.kind != op.kind
                or change.requirement_id != _target_id(op)
                or change.accepted_fact_id
                != (op.target_fact_id if isinstance(op, UpdateAcceptedFact) else None)
            ):
                raise ReconstructionIntegrityError(
                    "change_operation_mismatch", (change.id, op.id, change.requirement_id)
                )
            if change.evidence_ids != op.evidence_ids:
                raise ReconstructionIntegrityError(
                    "change_evidence_mismatch", (change.id, op.id, *change.evidence_ids)
                )
            _require_evidence(change.evidence_ids, evidence, inputs.tender_id, source.id)
            if isinstance(op, UpdateAcceptedFact):
                prior_fact = prior_facts.get(op.target_fact_id)
                if (
                    prior_fact is None
                    or op.target_fact_id in fact_updates
                    or change.previous_value != prior_fact.value
                    or change.new_value != op.new_value
                ):
                    raise ReconstructionIntegrityError(
                        "invalid_fact_update_replay", (op.id, op.target_fact_id)
                    )
                fact_updates[op.target_fact_id] = op
                ordered_changes.append(change)
                all_applied_ids.append(op.id)
                continue
            requirement_id = _target_id(op)
            changed_requirements.add(requirement_id)
            old = active.get(requirement_id)
            if change.previous_value != (old.value if old else None):
                raise ReconstructionIntegrityError(
                    "change_previous_value_mismatch", (change.id, requirement_id)
                )
            if isinstance(op, AddRequirement):
                if (
                    old is not None
                    or change.new_value != op.requirement.value
                    or op.requirement.evidence_ids != op.evidence_ids
                ):
                    raise ReconstructionIntegrityError(
                        "invalid_add_replay", (op.id, requirement_id)
                    )
                active[requirement_id] = op.requirement
                active_metadata[requirement_id] = accepted.metadata
            elif isinstance(op, UpdateRequirement):
                if old is None or change.new_value != op.new_value:
                    raise ReconstructionIntegrityError(
                        "invalid_update_replay", (op.id, requirement_id)
                    )
                active[requirement_id] = Requirement(
                    id=old.id,
                    tender_id=old.tender_id,
                    name=old.name,
                    value=op.new_value,
                    evidence_ids=op.evidence_ids,
                )
                active_metadata[requirement_id] = accepted.metadata
            elif isinstance(op, RemoveRequirement):
                if old is None or change.new_value is not None:
                    raise ReconstructionIntegrityError(
                        "invalid_remove_replay", (op.id, requirement_id)
                    )
                del active[requirement_id]
                active_metadata.pop(requirement_id, None)
                active_revisions.pop(requirement_id, None)
            ordered_changes.append(change)
            all_applied_ids.append(op.id)
        current_memberships = memberships.get(state.id, {})
        if set(current_memberships) != set(active):
            raise ReconstructionIntegrityError(
                "revision_membership_mismatch", (state.id, *set(active) ^ set(current_memberships))
            )
        for req_id, req in active.items():
            revision_id = current_memberships[req_id]
            revision = revisions.get(revision_id)
            if revision is None or revision.requirement != req:
                raise ReconstructionIntegrityError(
                    "revision_mismatch", (state.id, req_id, revision_id)
                )
            if revision.metadata != active_metadata.get(req_id):
                raise ReconstructionIntegrityError(
                    "revision_metadata_mismatch", (state.id, req_id, revision_id)
                )
            if (
                req_id in active_revisions
                and req_id not in changed_requirements
                and revision_id != active_revisions[req_id]
            ):
                raise ReconstructionIntegrityError(
                    "unaffected_revision_changed", (state.id, req_id, revision_id)
                )
            if (
                req_id not in active_revisions or req_id in changed_requirements
            ) and revision.introduced_in_state_id != state.id:
                raise ReconstructionIntegrityError(
                    "new_revision_introduction_mismatch", (revision_id, state.id)
                )
            expected_source = (
                changes_by_requirement_source(ordered_changes, req_id)
                if req_id in changed_requirements or req_id not in active_revisions
                else revisions[active_revisions[req_id]].source_document_id
            )
            if revision.source_document_id != expected_source:
                raise ReconstructionIntegrityError(
                    "revision_source_mismatch", (revision_id, req_id)
                )
            _require_evidence(
                req.evidence_ids, evidence, inputs.tender_id, revision.source_document_id
            )
        if tuple(sorted(active.values(), key=lambda item: item.id)) != state.requirements:
            raise ReconstructionIntegrityError("snapshot_replay_mismatch", (state.id, *active))
        accepted_facts = _next_facts(accepted_facts, state.id, inputs.tender_id, fact_updates)
        if state.accepted_facts != accepted_facts:
            raise ReconstructionIntegrityError("accepted_facts_replay_mismatch", (state.id,))
        _validate_facts(state.accepted_facts, evidence, sources, inputs.tender_id, state.id)
        active_revisions = dict(current_memberships)
        previous = state
    snapshot_ids = {state.id for state in snapshots}
    for revision in inputs.revisions:
        introduction_membership = memberships.get(revision.introduced_in_state_id, {})
        source = sources.get(revision.source_document_id)
        if (
            revision.introduced_in_state_id not in snapshot_ids
            or introduction_membership.get(revision.requirement.id) != revision.id
            or source is None
            or source.tender_id != inputs.tender_id
        ):
            raise ReconstructionIntegrityError(
                "revision_lineage_mismatch",
                (revision.id, revision.introduced_in_state_id, revision.source_document_id),
            )
        _require_evidence(
            revision.requirement.evidence_ids,
            evidence,
            inputs.tender_id,
            revision.source_document_id,
        )
    applied = set(all_applied_ids)
    accepted_ids = set(operations)
    unresolved_ids = {item.operation.id for item in inputs.unresolved_operations}
    if len(applied) != len(all_applied_ids) or applied & unresolved_ids:
        raise ReconstructionIntegrityError(
            "operation_applied_more_than_once_or_unresolved",
            tuple(sorted(applied & unresolved_ids)),
        )
    if applied - accepted_ids:
        raise ReconstructionIntegrityError(
            "applied_operation_missing", tuple(sorted(applied - accepted_ids))
        )
    if accepted_ids - (applied | unresolved_ids):
        missing = accepted_ids - applied - unresolved_ids
        raise ReconstructionIntegrityError("operation_outcome_missing", tuple(missing))
    for item in inputs.unresolved_operations:
        op = item.operation
        _require_evidence(op.evidence_ids, evidence, inputs.tender_id, op.source_document_id)
    coverage = build_document_coverage(inputs.sources, inputs.processing)
    validate_review_issues(
        inputs.issues, inputs.tender_id, sources, evidence, operations, inputs.unresolved_operations
    )
    limited = any(item.status != CoverageStatus.COMPLETE for item in coverage)
    state_versions = {state.id: state.version for state in snapshots}
    return ReconstructionResult(
        tender_id=inputs.tender_id,
        current_state=previous,
        active_requirements=tuple(sorted(active.values(), key=lambda item: item.id)),
        prior_revisions=tuple(
            sorted(
                inputs.revisions,
                key=lambda item: (
                    state_versions.get(item.introduced_in_state_id, 0),
                    item.requirement.id,
                    item.id,
                ),
            )
        ),
        applied_changes=tuple(ordered_changes),
        unresolved_operations=tuple(
            sorted(inputs.unresolved_operations, key=lambda item: item.operation.id)
        ),
        issues=tuple(sorted(inputs.issues, key=lambda item: item.id)),
        coverage=coverage,
        complete=not limited and not inputs.unresolved_operations and not inputs.issues,
    )


def build_document_coverage(sources, processing):
    sources = {item.id: item for item in sources}
    processing = {item.source_document_id: item for item in processing}
    coverage = tuple(_coverage(source_id, processing[source_id]) for source_id in sorted(sources))
    if any(
        source.amendment_order is None
        for source in sources.values()
        if source.kind == DocumentKind.AMENDMENT
    ):
        coverage = tuple(
            item.model_copy(
                update={"status": CoverageStatus.UNKNOWN, "reason": "amendment_order_missing"}
            )
            if sources[item.source_document_id].kind == DocumentKind.AMENDMENT
            and sources[item.source_document_id].amendment_order is None
            else item
            for item in coverage
        )
    else:
        orders = sorted(
            source.amendment_order
            for source in sources.values()
            if source.kind == DocumentKind.AMENDMENT
        )
        if orders != list(range(1, len(orders) + 1)):
            coverage = tuple(
                item.model_copy(
                    update={
                        "status": CoverageStatus.UNKNOWN,
                        "reason": "amendment_order_gap_or_duplicate",
                    }
                )
                if sources[item.source_document_id].kind == DocumentKind.AMENDMENT
                else item
                for item in coverage
            )
    return coverage


def validate_review_issues(
    issues, tender_id, sources, evidence, operations, unresolved_operations=()
):
    if issues and any(issue.tender_id != tender_id for issue in issues):
        raise ReconstructionIntegrityError("issue_tender_mismatch", tuple(i.id for i in issues))
    known_sources = set(sources)
    known_evidence = set(evidence)
    for issue in issues:
        if not set(issue.source_document_ids) <= known_sources:
            raise ReconstructionIntegrityError(
                "issue_source_missing",
                (issue.id, *sorted(set(issue.source_document_ids) - known_sources)),
            )
        if not set(issue.evidence_ids) <= known_evidence:
            raise ReconstructionIntegrityError(
                "issue_evidence_missing", (issue.id, *set(issue.evidence_ids) - known_evidence)
            )
        for evidence_id in issue.evidence_ids:
            span = evidence[evidence_id]
            if span.tender_id != tender_id or (
                issue.source_document_ids
                and span.source_document_id not in issue.source_document_ids
            ):
                raise ReconstructionIntegrityError(
                    "issue_evidence_lineage_mismatch", (issue.id, evidence_id)
                )
        issue_operations = {
            **operations,
            **{item.operation.id: item for item in unresolved_operations},
        }
        if issue.operation_id is not None and issue.operation_id not in issue_operations:
            raise ReconstructionIntegrityError(
                "issue_operation_missing", (issue.id, issue.operation_id)
            )
        if issue.operation_id is not None:
            operation = getattr(
                issue_operations[issue.operation_id],
                "operation",
                issue_operations[issue.operation_id],
            )
            if operation.source_document_id not in issue.source_document_ids:
                raise ReconstructionIntegrityError(
                    "issue_operation_source_mismatch", (issue.id, issue.operation_id)
                )


def _target_id(op):
    if isinstance(op, UpdateAcceptedFact):
        return None
    return op.requirement.id if isinstance(op, AddRequirement) else op.target_requirement_id


def _next_facts(
    facts: tuple[AcceptedFact, ...],
    state_id: UUID,
    tender_id: UUID,
    updates: dict[UUID, UpdateAcceptedFact] | None = None,
):
    updates = updates or {}
    return tuple(
        sorted(
            (
                AcceptedFact(
                    id=next_fact_id(state_id, fact.id),
                    tender_id=tender_id,
                    field_name=fact.field_name,
                    value=updates[fact.id].new_value if fact.id in updates else fact.value,
                    evidence_ids=(
                        updates[fact.id].evidence_ids if fact.id in updates else fact.evidence_ids
                    ),
                )
                for fact in facts
            ),
            key=lambda item: item.id,
        )
    )


def fact_lineage(snapshots: tuple[TenderState, ...]) -> dict[UUID, UUID]:
    """Map every accepted-fact row of a validated chain to its baseline fact row.

    Fact rows are re-identified in every snapshot; the derivation is the replay rule above.
    """
    lineage = {item.id: item.id for item in snapshots[0].accepted_facts} if snapshots else {}
    for previous, state in zip(snapshots, snapshots[1:], strict=False):
        for fact in previous.accepted_facts:
            lineage[next_fact_id(state.id, fact.id)] = lineage[fact.id]
    return lineage


def next_fact_id(state_id: UUID, fact_id: UUID) -> UUID:
    """The identity a fact row takes when copied into the next snapshot."""
    return _application_id("fact", str(state_id), str(fact_id))


def _application_id(*parts: str) -> UUID:
    return uuid5(
        NAMESPACE_URL,
        json.dumps(("tenderdiff-application-v1", *parts)),
    )


def _validate_facts(facts, evidence, sources, tender_id, state_id):
    for fact in facts:
        if fact.tender_id != tender_id:
            raise ReconstructionIntegrityError("accepted_fact_tender_mismatch", (state_id, fact.id))
        for evidence_id in fact.evidence_ids:
            span = evidence.get(evidence_id)
            if (
                span is None
                or span.tender_id != tender_id
                or span.source_document_id not in sources
            ):
                raise ReconstructionIntegrityError(
                    "accepted_fact_evidence_mismatch", (state_id, fact.id, evidence_id)
                )


def _require_evidence(ids, evidence, tender_id, source_id):
    for evidence_id in ids:
        span = evidence.get(evidence_id)
        if span is None or span.tender_id != tender_id or span.source_document_id != source_id:
            raise ReconstructionIntegrityError(
                "evidence_missing_or_mismatched", (evidence_id, source_id)
            )


def changes_by_requirement_source(changes, requirement_id):
    return next(
        change.source_document_id
        for change in reversed(changes)
        if change.requirement_id == requirement_id
    )


def _coverage(source_id, evidence):
    if not evidence.processed:
        return DocumentCoverage(
            source_document_id=source_id, status=CoverageStatus.UNKNOWN, reason="unprocessed"
        )
    if evidence.outcome == ParsingStatus.FAILED:
        return DocumentCoverage(
            source_document_id=source_id, status=CoverageStatus.INCOMPLETE, reason="parsing_failed"
        )
    reasons = []
    if evidence.outcome == ParsingStatus.PARTIAL:
        reasons.append("partial_parse")
    elif evidence.outcome == ParsingStatus.NO_TEXT:
        reasons.append("no_text")
    elif evidence.outcome is None:
        reasons.append("parse_outcome_unknown")
    if evidence.extraction_coverage != CoverageStatus.COMPLETE:
        reasons.append("extraction_coverage_" + evidence.extraction_coverage.value)
    if evidence.ocr_assessment in (
        OCRAssessmentStatus.LIKELY_REQUIRED,
        OCRAssessmentStatus.POSSIBLY_REQUIRED,
    ):
        reasons.append("ocr_" + evidence.ocr_assessment.value)
    elif evidence.ocr_assessment in (None, OCRAssessmentStatus.UNKNOWN):
        reasons.append("ocr_assessment_unknown")
    if reasons:
        return DocumentCoverage(
            source_document_id=source_id, status=CoverageStatus.INCOMPLETE, reason=",".join(reasons)
        )
    return DocumentCoverage(source_document_id=source_id, status=CoverageStatus.COMPLETE)
