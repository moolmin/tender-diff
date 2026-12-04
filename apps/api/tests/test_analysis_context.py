from uuid import uuid4

import pytest
from test_reconciliation_operations import case

from app.analysis.context import AnalysisContextError, build_analysis_context
from app.domain.models import ChangeRecord, EvidenceLocation, EvidenceSpan, Requirement, TenderState
from app.parsing.models import OCRAssessmentStatus, ParsingStatus
from app.reconciliation.models import CoverageStatus
from app.reconciliation.operations import resolve_amendment_operation
from app.reconciliation.reconstruction import (
    DocumentProcessingEvidence,
    ReconstructionInputs,
    RequirementRevision,
    RevisionMembership,
)


def _two_snapshot_inputs(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch)
    resolution = resolve_amendment_operation(
        None, decision=decision, prior_state=baseline, sources=sources
    )
    accepted = resolution.accepted
    assert accepted is not None
    changed_requirement = Requirement(
        id=requirement.id,
        tender_id=requirement.tender_id,
        name=requirement.name,
        value=accepted.operation.new_value,
        evidence_ids=accepted.operation.evidence_ids,
    )
    change_id = uuid4()
    target = TenderState(
        id=uuid4(),
        tender_id=baseline.tender_id,
        version=2,
        as_of_order=1,
        requirements=(changed_requirement,),
        applied_change_ids=(change_id,),
        accepted_facts=baseline.accepted_facts,
    )
    original_revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    target_revision = RequirementRevision(
        id=uuid4(),
        requirement=changed_requirement,
        introduced_in_state_id=target.id,
        source_document_id=decision.source_document_id,
    )
    change = ChangeRecord(
        id=change_id,
        tender_id=baseline.tender_id,
        source_document_id=decision.source_document_id,
        operation_id=accepted.operation.id,
        requirement_id=requirement.id,
        kind=accepted.operation.kind,
        previous_value=requirement.value,
        new_value=changed_requirement.value,
        evidence_ids=accepted.operation.evidence_ids,
        from_state_id=baseline.id,
        to_state_id=target.id,
    )
    evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    inputs = ReconstructionInputs(
        tender_id=baseline.tender_id,
        original_source_document_id=sources[0].id,
        sources=sources,
        snapshots=(baseline, target),
        operations=(accepted,),
        changes=(change,),
        revisions=(original_revision, target_revision),
        memberships=(
            RevisionMembership(
                state_id=baseline.id,
                requirement_id=requirement.id,
                revision_id=original_revision.id,
            ),
            RevisionMembership(
                state_id=target.id,
                requirement_id=changed_requirement.id,
                revision_id=target_revision.id,
            ),
        ),
        evidence=(evidence, resolution.evidence),
        processing=tuple(
            DocumentProcessingEvidence(
                source_document_id=source.id,
                processed=True,
                parse_run_id=uuid4(),
                artifact_sha256="a" * 64,
                outcome=ParsingStatus.SUCCESS,
                ocr_assessment=OCRAssessmentStatus.NOT_INDICATED,
                extraction_coverage=CoverageStatus.COMPLETE,
            )
            for source in sources
        ),
    )
    return inputs, baseline, target


def test_build_analysis_context_derives_net_changes_and_ordered_events(monkeypatch):
    inputs, baseline, target = _two_snapshot_inputs(monkeypatch)
    result = build_analysis_context(
        inputs,
        tender_id=baseline.tender_id,
        baseline_state_id=baseline.id,
        target_state_id=target.id,
        current_issues=(),
        current_coverage=(),
    )
    assert result.baseline_state == baseline
    assert result.target_state == target
    assert len(result.net_changes) == 1
    assert result.net_changes[0].before == baseline.requirements[0]
    assert result.net_changes[0].after == target.requirements[0]
    assert result.applied_events == (result.reconstruction.applied_changes[0],)
    assert result.net_changes[0].requirement_id == result.applied_events[0].requirement_id
    assert (
        build_analysis_context(
            inputs.model_copy(update={"snapshots": tuple(reversed(inputs.snapshots))}),
            tender_id=baseline.tender_id,
            baseline_state_id=baseline.id,
            target_state_id=target.id,
            current_issues=(),
            current_coverage=(),
        )
        == result
    )


@pytest.mark.parametrize("selection", ["missing", "reverse"])
def test_build_analysis_context_rejects_invalid_explicit_range(monkeypatch, selection):
    inputs, baseline, target = _two_snapshot_inputs(monkeypatch)
    baseline_id, target_id = (
        (uuid4(), target.id) if selection == "missing" else (target.id, baseline.id)
    )
    with pytest.raises(
        AnalysisContextError, match="selected_snapshot_missing|invalid_snapshot_range"
    ):
        build_analysis_context(
            inputs,
            tender_id=baseline.tender_id,
            baseline_state_id=baseline_id,
            target_state_id=target_id,
            current_issues=(),
            current_coverage=(),
        )
