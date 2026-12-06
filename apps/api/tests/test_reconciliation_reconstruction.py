from uuid import UUID, uuid4

import pytest
from test_reconciliation_operations import case

from app.domain.models import (
    AcceptedFact,
    ChangeRecord,
    DocumentKind,
    EvidenceLocation,
    EvidenceSpan,
    OperationKind,
    RemoveRequirement,
    Requirement,
    ReviewIssue,
    SourceDocument,
    TenderState,
    TextValue,
    UpdateRequirement,
)
from app.parsing.models import OCRAssessmentStatus, ParsingStatus
from app.reconciliation.models import (
    AcceptedAmendmentOperation,
    AmendmentAuthorization,
    CoverageStatus,
    operation_fingerprint,
)
from app.reconciliation.operations import resolve_amendment_operation
from app.reconciliation.reconstruction import (
    DocumentProcessingEvidence,
    ReconstructionInputs,
    ReconstructionIntegrityError,
    RequirementRevision,
    RevisionMembership,
    UnresolvedOperation,
    _application_id,
    _next_facts,
    reconstruct_state,
)
from app.verification.models import CandidateReference, VerificationInputs


def _processing(source_id, *, outcome=ParsingStatus.SUCCESS, ocr=OCRAssessmentStatus.NOT_INDICATED):
    return DocumentProcessingEvidence(
        source_document_id=source_id,
        processed=True,
        parse_run_id=uuid4(),
        artifact_sha256="a" * 64,
        outcome=outcome,
        ocr_assessment=ocr,
        extraction_coverage=CoverageStatus.COMPLETE,
    )


def test_next_facts_uses_canonical_id_order_after_reidentification():
    tender_id = uuid4()
    state_id = UUID("00000000-0000-0000-0000-000000000099")
    evidence_id = uuid4()
    facts = tuple(
        AcceptedFact(
            id=UUID(f"00000000-0000-0000-0000-{index:012d}"),
            tender_id=tender_id,
            field_name=f"metadata-{index}",
            value=TextValue(value=str(index)),
            evidence_ids=(evidence_id,),
        )
        for index in (3, 4)
    )
    derived_ids = tuple(_application_id("fact", str(state_id), str(fact.id)) for fact in facts)
    assert derived_ids != tuple(sorted(derived_ids))

    next_facts = _next_facts(facts, state_id, tender_id)

    assert tuple(fact.id for fact in next_facts) == tuple(sorted(derived_ids))


def test_replay_update_preserves_active_identity_and_old_revision(monkeypatch):
    decision, baseline, sources, original_req = case(monkeypatch)
    fact = AcceptedFact(
        tender_id=baseline.tender_id,
        field_name="buyer",
        value=TextValue(value="Agency"),
        evidence_ids=original_req.evidence_ids,
    )
    baseline = baseline.model_copy(update={"accepted_facts": (fact,)})
    resolution = resolve_amendment_operation(
        None, decision=decision, prior_state=baseline, sources=sources
    )
    accepted = resolution.accepted
    evidence = resolution.evidence
    updated = Requirement(
        id=original_req.id,
        tender_id=original_req.tender_id,
        name=original_req.name,
        value=accepted.operation.new_value,
        evidence_ids=accepted.operation.evidence_ids,
    )
    next_state_id = uuid4()
    next_state = TenderState(
        id=next_state_id,
        tender_id=baseline.tender_id,
        version=2,
        as_of_order=1,
        requirements=(updated,),
        applied_change_ids=(uuid4(),),
        accepted_facts=(
            fact.model_copy(
                update={"id": _application_id("fact", str(next_state_id), str(fact.id))}
            ),
        ),
    )
    change = ChangeRecord(
        id=next_state.applied_change_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=decision.source_document_id,
        operation_id=accepted.operation.id,
        requirement_id=original_req.id,
        kind=accepted.operation.kind,
        previous_value=original_req.value,
        new_value=updated.value,
        evidence_ids=accepted.operation.evidence_ids,
        from_state_id=baseline.id,
        to_state_id=next_state.id,
    )
    old_revision = RequirementRevision(
        id=uuid4(),
        requirement=original_req,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    new_revision = RequirementRevision(
        id=uuid4(),
        requirement=updated,
        introduced_in_state_id=next_state.id,
        source_document_id=decision.source_document_id,
    )
    original_evidence = EvidenceSpan(
        id=original_req.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    inputs = ReconstructionInputs(
        tender_id=baseline.tender_id,
        original_source_document_id=sources[0].id,
        sources=sources,
        snapshots=(baseline, next_state),
        operations=(accepted,),
        changes=(change,),
        revisions=(old_revision, new_revision),
        memberships=(
            RevisionMembership(
                state_id=baseline.id, requirement_id=original_req.id, revision_id=old_revision.id
            ),
            RevisionMembership(
                state_id=next_state.id, requirement_id=updated.id, revision_id=new_revision.id
            ),
        ),
        evidence=(original_evidence, evidence),
        processing=tuple(_processing(source.id) for source in sources),
    )

    first = reconstruct_state(inputs)
    second = reconstruct_state(inputs)
    assert first == second
    assert first.current_state == next_state
    assert first.active_requirements == (updated,)
    assert first.prior_revisions == (old_revision, new_revision)
    assert first.applied_changes == (change,)
    assert first.complete
    altered = next_state.model_copy(update={"accepted_facts": ()})
    with pytest.raises(ReconstructionIntegrityError, match="accepted_facts_replay_mismatch"):
        reconstruct_state(inputs.model_copy(update={"snapshots": (baseline, altered)}))


@pytest.mark.parametrize(
    ("outcome", "ocr", "expected"),
    [
        (ParsingStatus.PARTIAL, OCRAssessmentStatus.NOT_INDICATED, CoverageStatus.INCOMPLETE),
        (ParsingStatus.FAILED, OCRAssessmentStatus.UNKNOWN, CoverageStatus.INCOMPLETE),
        (ParsingStatus.NO_TEXT, OCRAssessmentStatus.NOT_INDICATED, CoverageStatus.INCOMPLETE),
        (ParsingStatus.SUCCESS, OCRAssessmentStatus.LIKELY_REQUIRED, CoverageStatus.INCOMPLETE),
        (ParsingStatus.SUCCESS, OCRAssessmentStatus.UNKNOWN, CoverageStatus.INCOMPLETE),
        (ParsingStatus.SUCCESS, OCRAssessmentStatus.NOT_INDICATED, CoverageStatus.COMPLETE),
    ],
)
def test_coverage_reflects_explicit_processing_limitations(monkeypatch, outcome, ocr, expected):
    decision, baseline, sources, requirement = case(monkeypatch)
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    original_evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    processing = tuple(
        _processing(source.id, outcome=outcome, ocr=ocr)
        if source.id == decision.source_document_id
        else _processing(source.id)
        for source in sources
    )
    result = reconstruct_state(
        ReconstructionInputs(
            tender_id=baseline.tender_id,
            original_source_document_id=sources[0].id,
            sources=sources,
            snapshots=(baseline,),
            revisions=(revision,),
            memberships=(
                RevisionMembership(
                    state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
                ),
            ),
            evidence=(original_evidence,),
            processing=processing,
        )
    )
    amendment_coverage = next(
        item for item in result.coverage if item.source_document_id == decision.source_document_id
    )
    assert amendment_coverage.status == expected
    assert result.complete == (expected == CoverageStatus.COMPLETE)


def test_replay_reports_missing_evidence_reference(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch)
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    with pytest.raises(ReconstructionIntegrityError, match="evidence_missing_or_mismatched"):
        reconstruct_state(
            ReconstructionInputs(
                tender_id=baseline.tender_id,
                original_source_document_id=sources[0].id,
                sources=sources,
                snapshots=(baseline,),
                revisions=(revision,),
                memberships=(
                    RevisionMembership(
                        state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
                    ),
                ),
                processing=tuple(_processing(source.id) for source in sources),
            )
        )


def test_replay_removal_drops_active_membership_but_retains_revision(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch, intent=OperationKind.REMOVE)
    resolution = resolve_amendment_operation(
        None, decision=decision, prior_state=baseline, sources=sources
    )
    accepted, evidence = resolution.accepted, resolution.evidence
    state = TenderState(
        id=uuid4(),
        tender_id=baseline.tender_id,
        version=2,
        as_of_order=1,
        requirements=(),
        applied_change_ids=(uuid4(),),
    )
    change = ChangeRecord(
        id=state.applied_change_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=decision.source_document_id,
        operation_id=accepted.operation.id,
        requirement_id=requirement.id,
        kind=accepted.operation.kind,
        previous_value=requirement.value,
        evidence_ids=accepted.operation.evidence_ids,
        from_state_id=baseline.id,
        to_state_id=state.id,
    )
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    original_evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    result = reconstruct_state(
        ReconstructionInputs(
            tender_id=baseline.tender_id,
            original_source_document_id=sources[0].id,
            sources=sources,
            snapshots=(baseline, state),
            operations=(accepted,),
            changes=(change,),
            revisions=(revision,),
            memberships=(
                RevisionMembership(
                    state_id=baseline.id,
                    requirement_id=requirement.id,
                    revision_id=revision.id,
                ),
            ),
            evidence=(original_evidence, evidence),
            processing=tuple(_processing(source.id) for source in sources),
        )
    )
    assert result.active_requirements == ()
    assert result.prior_revisions == (revision,)
    assert result.applied_changes == (change,)


def test_unresolved_operation_and_issue_preserve_source_and_evidence(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch)
    evidence = EvidenceSpan(
        tender_id=baseline.tender_id,
        source_document_id=decision.source_document_id,
        quote="Potential removal",
        location=EvidenceLocation(page=1),
    )
    unresolved_op = RemoveRequirement(
        kind=OperationKind.REMOVE,
        tender_id=baseline.tender_id,
        source_document_id=decision.source_document_id,
        evidence_ids=(evidence.id,),
        target_requirement_id=None,
    )
    unresolved = UnresolvedOperation(operation=unresolved_op, reason="target_ambiguous")
    issue = ReviewIssue(
        tender_id=baseline.tender_id,
        kind="unresolved_target",
        description="Target needs review",
        source_document_ids=(decision.source_document_id,),
        evidence_ids=(evidence.id,),
        operation_id=unresolved_op.id,
    )
    baseline_evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    inputs = ReconstructionInputs(
        tender_id=baseline.tender_id,
        original_source_document_id=sources[0].id,
        sources=sources,
        snapshots=(baseline,),
        revisions=(revision,),
        memberships=(
            RevisionMembership(
                state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
            ),
        ),
        evidence=(baseline_evidence, evidence),
        unresolved_operations=(unresolved,),
        issues=(issue,),
        processing=tuple(_processing(source.id) for source in sources),
    )
    result = reconstruct_state(inputs)
    assert result.unresolved_operations == (unresolved,)
    assert result.issues == (issue,)
    assert not result.complete
    mismatched_issue = issue.model_copy(
        update={"source_document_ids": (sources[0].id,), "evidence_ids": ()}
    )
    with pytest.raises(ReconstructionIntegrityError, match="issue_operation_source_mismatch"):
        reconstruct_state(inputs.model_copy(update={"issues": (mismatched_issue,)}))


def test_unresolved_operation_requires_its_evidence(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch)
    unresolved = UnresolvedOperation(
        operation=RemoveRequirement(
            kind=OperationKind.REMOVE,
            tender_id=baseline.tender_id,
            source_document_id=decision.source_document_id,
            evidence_ids=(uuid4(),),
            target_requirement_id=None,
        ),
        reason="target_ambiguous",
    )
    evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    with pytest.raises(ReconstructionIntegrityError, match="evidence_missing_or_mismatched"):
        reconstruct_state(
            ReconstructionInputs(
                tender_id=baseline.tender_id,
                original_source_document_id=sources[0].id,
                sources=sources,
                snapshots=(baseline,),
                revisions=(revision,),
                memberships=(
                    RevisionMembership(
                        state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
                    ),
                ),
                evidence=(evidence,),
                unresolved_operations=(unresolved,),
                processing=tuple(_processing(source.id) for source in sources),
            )
        )


def test_accepted_operation_can_have_explicit_unapplied_outcome(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch)
    resolution = resolve_amendment_operation(
        None, decision=decision, prior_state=baseline, sources=sources
    )
    accepted = resolution.accepted
    unresolved = UnresolvedOperation(operation=accepted.operation, reason="awaiting_application")
    original_evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    result = reconstruct_state(
        ReconstructionInputs(
            tender_id=baseline.tender_id,
            original_source_document_id=sources[0].id,
            sources=sources,
            snapshots=(baseline,),
            operations=(accepted,),
            revisions=(revision,),
            memberships=(
                RevisionMembership(
                    state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
                ),
            ),
            evidence=(original_evidence, resolution.evidence),
            unresolved_operations=(unresolved,),
            processing=tuple(_processing(source.id) for source in sources),
        )
    )
    assert result.unresolved_operations == (unresolved,)
    assert not result.applied_changes
    assert not result.complete


def test_duplicate_processing_identity_is_rejected(monkeypatch):
    _, baseline, sources, _ = case(monkeypatch)
    with pytest.raises(ValueError, match="Processing evidence must be unique"):
        ReconstructionInputs(
            tender_id=baseline.tender_id,
            original_source_document_id=sources[0].id,
            sources=sources,
            snapshots=(baseline,),
            processing=tuple(_processing(source.id) for source in sources)
            + (_processing(sources[0].id),),
        )


def test_order_gap_marks_amendment_coverage_unknown(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch, order=3)
    original_evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    result = reconstruct_state(
        ReconstructionInputs(
            tender_id=baseline.tender_id,
            original_source_document_id=sources[0].id,
            sources=sources,
            snapshots=(baseline,),
            revisions=(revision,),
            memberships=(
                RevisionMembership(
                    state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
                ),
            ),
            evidence=(original_evidence,),
            processing=tuple(_processing(source.id) for source in sources),
        )
    )
    amendment = next(
        item for item in result.coverage if item.source_document_id == decision.source_document_id
    )
    assert amendment.status == CoverageStatus.UNKNOWN
    assert amendment.reason == "amendment_order_gap_or_duplicate"
    assert not result.complete


def test_unprocessed_source_is_unknown_coverage(monkeypatch):
    decision, baseline, sources, requirement = case(monkeypatch)
    evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    processing = tuple(
        DocumentProcessingEvidence(source_document_id=source.id, processed=False)
        if source.id == decision.source_document_id
        else _processing(source.id)
        for source in sources
    )
    result = reconstruct_state(
        ReconstructionInputs(
            tender_id=baseline.tender_id,
            original_source_document_id=sources[0].id,
            sources=sources,
            snapshots=(baseline,),
            revisions=(revision,),
            memberships=(
                RevisionMembership(
                    state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
                ),
            ),
            evidence=(evidence,),
            processing=processing,
        )
    )
    amendment = next(
        item for item in result.coverage if item.source_document_id == decision.source_document_id
    )
    assert amendment.status == CoverageStatus.UNKNOWN
    assert amendment.reason == "unprocessed"


def test_snapshot_version_gap_is_integrity_failure(monkeypatch):
    _, baseline, sources, requirement = case(monkeypatch)
    gap = baseline.model_copy(update={"id": uuid4(), "version": 3})
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    with pytest.raises(ReconstructionIntegrityError, match="snapshot_version_gap"):
        reconstruct_state(
            ReconstructionInputs(
                tender_id=baseline.tender_id,
                original_source_document_id=sources[0].id,
                sources=sources,
                snapshots=(baseline, gap),
                revisions=(revision,),
                memberships=(
                    RevisionMembership(
                        state_id=baseline.id,
                        requirement_id=requirement.id,
                        revision_id=revision.id,
                    ),
                ),
                evidence=(evidence,),
                processing=tuple(_processing(source.id) for source in sources),
            )
        )


def test_baseline_cannot_claim_preapplied_changes(monkeypatch):
    _, baseline, sources, requirement = case(monkeypatch)
    revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=baseline.id,
        source_document_id=sources[0].id,
    )
    evidence = EvidenceSpan(
        id=requirement.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=sources[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    invalid = baseline.model_copy(update={"applied_change_ids": (uuid4(),)})
    with pytest.raises(ReconstructionIntegrityError, match="invalid_baseline"):
        reconstruct_state(
            ReconstructionInputs(
                tender_id=baseline.tender_id,
                original_source_document_id=sources[0].id,
                sources=sources,
                snapshots=(invalid,),
                revisions=(revision,),
                memberships=(
                    RevisionMembership(
                        state_id=baseline.id, requirement_id=requirement.id, revision_id=revision.id
                    ),
                ),
                evidence=(evidence,),
                processing=tuple(_processing(source.id) for source in sources),
            )
        )


def test_golden_replay_across_sequential_amendments(monkeypatch):
    decision, baseline, source_pair, original_req = case(monkeypatch)
    first = resolve_amendment_operation(
        None, decision=decision, prior_state=baseline, sources=source_pair
    )
    accepted_one, evidence_one = first.accepted, first.evidence
    requirement_one = Requirement(
        id=original_req.id,
        tender_id=baseline.tender_id,
        name=original_req.name,
        value=accepted_one.operation.new_value,
        evidence_ids=accepted_one.operation.evidence_ids,
    )
    state_one_id, change_one_id = uuid4(), uuid4()
    state_one = TenderState(
        id=state_one_id,
        tender_id=baseline.tender_id,
        version=2,
        as_of_order=1,
        requirements=(requirement_one,),
        applied_change_ids=(change_one_id,),
    )
    change_one = ChangeRecord(
        id=change_one_id,
        tender_id=baseline.tender_id,
        source_document_id=source_pair[1].id,
        operation_id=accepted_one.operation.id,
        requirement_id=original_req.id,
        kind=OperationKind.UPDATE,
        previous_value=original_req.value,
        new_value=requirement_one.value,
        evidence_ids=accepted_one.operation.evidence_ids,
        from_state_id=baseline.id,
        to_state_id=state_one.id,
    )
    source_two = SourceDocument(
        tender_id=baseline.tender_id,
        kind=DocumentKind.AMENDMENT,
        filename="amendment-2.pdf",
        content_sha256="e" * 64,
        amendment_order=2,
    )
    evidence_two = EvidenceSpan(
        tender_id=baseline.tender_id,
        source_document_id=source_two.id,
        quote="Deadline extended to July",
        location=EvidenceLocation(page=1),
    )
    operation_two = UpdateRequirement(
        kind=OperationKind.UPDATE,
        tender_id=baseline.tender_id,
        source_document_id=source_two.id,
        evidence_ids=(evidence_two.id,),
        target_requirement_id=original_req.id,
        new_value=TextValue(value="July"),
    )
    verification = VerificationInputs(
        extraction_run_id=uuid4(),
        extraction_artifact_sha256="f" * 64,
        document_kind="amendment",
        candidate=CandidateReference(collection="proposals", candidate_index=0, evidence_index=0),
        source_document_id=source_two.id,
        source_sha256=source_two.content_sha256,
    )
    accepted_two = AcceptedAmendmentOperation(
        operation=operation_two,
        source_sha256=source_two.content_sha256,
        operation_sha256=operation_fingerprint(operation_two),
        authorization=AmendmentAuthorization(
            authorization_id=uuid4(),
            authorization_version="test-v1",
            verification_id=uuid4(),
            verification=verification,
        ),
    )
    requirement_two = Requirement(
        id=original_req.id,
        tender_id=baseline.tender_id,
        name=original_req.name,
        value=operation_two.new_value,
        evidence_ids=operation_two.evidence_ids,
    )
    state_two_id, change_two_id = uuid4(), uuid4()
    state_two = TenderState(
        id=state_two_id,
        tender_id=baseline.tender_id,
        version=3,
        as_of_order=2,
        requirements=(requirement_two,),
        applied_change_ids=(change_two_id,),
    )
    change_two = ChangeRecord(
        id=change_two_id,
        tender_id=baseline.tender_id,
        source_document_id=source_two.id,
        operation_id=operation_two.id,
        requirement_id=original_req.id,
        kind=OperationKind.UPDATE,
        previous_value=requirement_one.value,
        new_value=requirement_two.value,
        evidence_ids=operation_two.evidence_ids,
        from_state_id=state_one.id,
        to_state_id=state_two.id,
    )
    original_evidence = EvidenceSpan(
        id=original_req.evidence_ids[0],
        tender_id=baseline.tender_id,
        source_document_id=source_pair[0].id,
        quote="Original deadline",
        location=EvidenceLocation(page=1),
    )
    revision_zero = RequirementRevision(
        id=uuid4(),
        requirement=original_req,
        introduced_in_state_id=baseline.id,
        source_document_id=source_pair[0].id,
    )
    revision_one = RequirementRevision(
        id=uuid4(),
        requirement=requirement_one,
        introduced_in_state_id=state_one.id,
        source_document_id=source_pair[1].id,
    )
    revision_two = RequirementRevision(
        id=uuid4(),
        requirement=requirement_two,
        introduced_in_state_id=state_two.id,
        source_document_id=source_two.id,
    )
    result = reconstruct_state(
        ReconstructionInputs(
            tender_id=baseline.tender_id,
            original_source_document_id=source_pair[0].id,
            sources=(*source_pair, source_two),
            snapshots=(baseline, state_one, state_two),
            operations=(accepted_one, accepted_two),
            changes=(change_one, change_two),
            revisions=(revision_zero, revision_one, revision_two),
            memberships=(
                RevisionMembership(
                    state_id=baseline.id,
                    requirement_id=original_req.id,
                    revision_id=revision_zero.id,
                ),
                RevisionMembership(
                    state_id=state_one.id,
                    requirement_id=requirement_one.id,
                    revision_id=revision_one.id,
                ),
                RevisionMembership(
                    state_id=state_two.id,
                    requirement_id=requirement_two.id,
                    revision_id=revision_two.id,
                ),
            ),
            evidence=(original_evidence, evidence_one, evidence_two),
            processing=tuple(_processing(source.id) for source in (*source_pair, source_two)),
        )
    )
    assert result.current_state == state_two
    assert result.active_requirements == (requirement_two,)
    assert result.prior_revisions == (revision_zero, revision_one, revision_two)
    assert result.applied_changes == (change_one, change_two)
    assert result.complete
