from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.domain.metadata import (
    MetadataApproval,
    MetadataChoice,
    NormalizationChoice,
    NormalizedSemantics,
    RequirementMetadata,
)
from app.domain.models import (
    DocumentKind,
    OperationKind,
    Requirement,
    SourceDocument,
    TenderState,
    TextValue,
    UpdateRequirement,
)
from app.extraction.models import ProcurementCategory
from app.reconciliation.models import (
    AcceptedAmendmentOperation,
    AmendmentAuthorization,
    ApplicationPreconditions,
    ApplicationResult,
    ApplicationStatus,
    ConflictDecision,
    ConflictInputReference,
    ConflictReference,
    ConflictResolution,
    CoverageStatus,
    DocumentCoverage,
    OriginalCandidateAcceptance,
    ReconciliationInputs,
    ReconciliationIssueReference,
    StateReference,
    TargetExpectation,
    metadata_operation_fingerprint,
    operation_fingerprint,
    superseded_operation_fingerprint,
)
from app.verification.models import CandidateReference, VerificationInputs


def uid(n: int) -> UUID:
    return UUID(int=n)


SHA = "a" * 64


def valid_inputs() -> ReconciliationInputs:
    tender = uid(1)
    original = SourceDocument(
        id=uid(2),
        tender_id=tender,
        kind=DocumentKind.ORIGINAL,
        filename="original.pdf",
        content_sha256=SHA,
    )
    amendment1 = SourceDocument(
        id=uid(3),
        tender_id=tender,
        kind=DocumentKind.AMENDMENT,
        filename="one.pdf",
        content_sha256=SHA,
        amendment_order=1,
    )
    amendment2 = SourceDocument(
        id=uid(4),
        tender_id=tender,
        kind=DocumentKind.AMENDMENT,
        filename="two.pdf",
        content_sha256=SHA,
        amendment_order=2,
    )
    requirement = Requirement(
        id=uid(5),
        tender_id=tender,
        name="deadline",
        value=TextValue(value="May"),
        evidence_ids=(uid(6),),
    )
    prior = TenderState(
        id=uid(7),
        tender_id=tender,
        version=1,
        as_of_order=0,
        requirements=(requirement,),
    )
    operation = UpdateRequirement(
        id=uid(8),
        tender_id=tender,
        source_document_id=amendment1.id,
        evidence_ids=(uid(9),),
        kind=OperationKind.UPDATE,
        target_requirement_id=requirement.id,
        new_value=TextValue(value="June"),
    )
    accepted = AcceptedAmendmentOperation(
        operation=operation,
        source_sha256=SHA,
        operation_sha256=operation_fingerprint(operation),
        authorization=AmendmentAuthorization(
            authorization_id=uid(10),
            authorization_version="amendment-review-v1",
            verification_id=uid(11),
            verification=VerificationInputs(
                extraction_run_id=uid(12),
                extraction_artifact_sha256=SHA,
                document_kind="amendment",
                candidate=CandidateReference(collection="proposals", candidate_index=0),
                source_document_id=amendment1.id,
                source_sha256=SHA,
            ),
        ),
    )
    original_acceptance = OriginalCandidateAcceptance(
        verification=VerificationInputs(
            extraction_run_id=uid(13),
            extraction_artifact_sha256=SHA,
            document_kind="original",
            candidate=CandidateReference(
                collection="requirements",
                candidate_index=0,
            ),
            source_document_id=original.id,
            source_sha256=SHA,
        ),
        verification_id=uid(14),
        decision_id=uid(15),
    )
    return ReconciliationInputs(
        tender_id=tender,
        original_source_document_id=original.id,
        original_source_sha256=SHA,
        baseline_state=StateReference(id=prior.id, version=1, as_of_order=0),
        prior_state=prior,
        source_documents=(original, amendment1, amendment2),
        original_acceptances=(original_acceptance,),
        amendment_operations=(accepted,),
        preconditions=(
            ApplicationPreconditions(
                prior_state=StateReference(id=prior.id, version=1, as_of_order=0),
                operation_id=operation.id,
                source_document_id=amendment1.id,
                source_sha256=SHA,
                operation_sha256=accepted.operation_sha256,
                target=TargetExpectation(requirement_id=requirement.id, revision_id=uid(16)),
            ),
        ),
        coverage=(
            DocumentCoverage(source_document_id=original.id, status=CoverageStatus.COMPLETE),
            DocumentCoverage(source_document_id=amendment1.id, status=CoverageStatus.COMPLETE),
            DocumentCoverage(
                source_document_id=amendment2.id,
                status=CoverageStatus.UNKNOWN,
                reason="Not assessed",
            ),
        ),
    )


def changed(inputs: ReconciliationInputs, **updates: object) -> ReconciliationInputs:
    return ReconciliationInputs.model_validate(inputs.model_dump() | updates)


def test_valid_history_is_explicit_and_serializes_deterministically() -> None:
    inputs = valid_inputs()
    assert inputs.has_complete_order
    assert inputs.coverage[-1].status == CoverageStatus.UNKNOWN
    assert ReconciliationInputs.model_validate_json(inputs.model_dump_json()) == inputs
    assert inputs.model_dump_json() == inputs.model_dump_json()
    operation = inputs.amendment_operations[0].operation
    assert operation_fingerprint(operation) == inputs.amendment_operations[0].operation_sha256
    assert (
        operation_fingerprint(operation)
        == "d639275e076d8bfeae5703c11626887ab3b3ca252e1427b0ef2776f86ad03f7f"
    )


def test_metadata_authorizations_are_independent_and_bound_in_v2_identity() -> None:
    accepted = valid_inputs().amendment_operations[0]
    approval = MetadataApproval(
        category=MetadataChoice(action="approved", value=ProcurementCategory.DATE)
    )
    assert approval.normalized is None
    metadata = RequirementMetadata(
        category=ProcurementCategory.DATE,
        category_decision_id=accepted.authorization.authorization_id,
        category_content_sha256=SHA,
    )
    fingerprint = metadata_operation_fingerprint(
        accepted.operation, metadata, accepted.authorization
    )
    assert fingerprint != accepted.operation_sha256
    changed_authorization = accepted.authorization.model_copy(
        update={
            "verification": accepted.authorization.verification.model_copy(
                update={"candidate": CandidateReference(collection="proposals", candidate_index=1)}
            )
        }
    )
    assert (
        metadata_operation_fingerprint(accepted.operation, metadata, changed_authorization)
        != fingerprint
    )
    assert NormalizationChoice(action="unknown")


def test_legacy_fingerprints_stay_stable_and_v3_binds_supersession_ids() -> None:
    accepted = valid_inputs().amendment_operations[0]
    assert accepted.operation_sha256 == operation_fingerprint(accepted.operation)
    metadata = RequirementMetadata()
    legacy_v2 = metadata_operation_fingerprint(accepted.operation, metadata, accepted.authorization)
    assert legacy_v2 == "223b182696031b716ba31157fdf3ea0f73b5907f6e9de5abd4a78c42bc80cffa"
    first = accepted.authorization.model_copy(update={"superseded_review_decision_ids": (uid(21),)})
    second = accepted.authorization.model_copy(
        update={"superseded_review_decision_ids": (uid(22),)}
    )
    assert "superseded_review_decision_ids" not in accepted.authorization.model_dump(mode="json")
    assert "superseded_review_decision_ids" in first.model_dump(mode="json")
    assert superseded_operation_fingerprint(accepted.operation, None, first) != (
        superseded_operation_fingerprint(accepted.operation, None, second)
    )


def test_normalized_authorization_is_independent_and_semantic_content_is_fingerprinted() -> None:
    accepted = valid_inputs().amendment_operations[0]
    semantics = NormalizedSemantics(
        status="normalized",
        version="procurement-values-v1",
        kind="date",
        value="2026-06-30",
        operator="equal",
    )
    normalized_only = MetadataApproval(
        normalized=NormalizationChoice(action="approved", value=semantics)
    )
    assert normalized_only.category is None
    metadata = RequirementMetadata(
        normalized=semantics,
        normalized_decision_id=accepted.authorization.authorization_id,
        normalized_content_sha256=SHA,
    )
    fingerprint = metadata_operation_fingerprint(
        accepted.operation, metadata, accepted.authorization
    )
    accepted_v2 = AcceptedAmendmentOperation(
        operation=accepted.operation,
        source_sha256=accepted.source_sha256,
        operation_version="2",
        operation_sha256=fingerprint,
        authorization=accepted.authorization,
        metadata=metadata,
    )
    changed_semantics = metadata.model_copy(
        update={"normalized": semantics.model_copy(update={"value": "2026-07-01"})}
    )
    assert (
        metadata_operation_fingerprint(
            accepted.operation, changed_semantics, accepted.authorization
        )
        != fingerprint
    )
    assert metadata.category is None and metadata.category_decision_id is None
    with pytest.raises(ValidationError, match="fingerprint"):
        AcceptedAmendmentOperation.model_validate(
            accepted_v2.model_dump(mode="python") | {"metadata": changed_semantics}
        )


@pytest.mark.parametrize(
    "payload",
    [
        {
            "status": "normalized",
            "version": "procurement-values-v1",
            "kind": "unsupported",
            "value": "1",
            "operator": "equal",
        },
        {
            "status": "normalized",
            "version": "procurement-values-v1",
            "kind": "quantity",
            "operator": "equal",
        },
        {"status": "unknown", "value": "1"},
    ],
)
def test_incomplete_or_unsupported_normalized_semantics_are_rejected(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        NormalizedSemantics.model_validate(payload)


def test_approved_normalization_requires_its_own_authorizing_decision() -> None:
    with pytest.raises(ValidationError, match="authorizing decision"):
        RequirementMetadata(
            normalized=NormalizedSemantics(
                status="normalized",
                version="procurement-values-v1",
                kind="date",
                value="2026-06-30",
                operator="equal",
            )
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"source_documents": ()},
        {"baseline_state": StateReference(id=uid(99), version=1, as_of_order=0)},
        {"prior_state": valid_inputs().prior_state.model_copy(update={"as_of_order": 1})},
        {"prior_state": valid_inputs().prior_state.model_copy(update={"as_of_order": 3})},
        {"original_source_document_id": uid(99)},
        {"source_documents": (valid_inputs().source_documents[0],) * 2},
        {
            "source_documents": (
                valid_inputs().source_documents[0],
                valid_inputs().source_documents[1].model_copy(update={"tender_id": uid(99)}),
                valid_inputs().source_documents[2],
            )
        },
        {"amendment_operations": valid_inputs().amendment_operations * 2},
        {"applied_operation_ids": (uid(8), uid(8))},
        {"applied_operation_ids": (uid(99),)},
        {"coverage": valid_inputs().coverage[:-1]},
        {
            "unresolved_issues": (
                ReconciliationIssueReference(
                    issue_id=uid(20),
                    source_document_id=uid(99),
                    reason="Unknown source",
                ),
            )
        },
    ],
)
def test_invalid_lineage_and_missing_coverage_are_rejected(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        changed(valid_inputs(), **updates)


@pytest.mark.parametrize("orders", [(None, 2), (1, 1), (1, 3)])
def test_unresolved_amendment_order_is_never_inferred(
    orders: tuple[int | None, int | None],
) -> None:
    inputs = valid_inputs()
    sources = (
        inputs.source_documents[0],
        inputs.source_documents[1].model_copy(update={"amendment_order": orders[0]}),
        inputs.source_documents[2].model_copy(update={"amendment_order": orders[1]}),
    )
    assert not changed(inputs, source_documents=sources).has_complete_order


def test_advanced_state_needs_distinct_identity_and_explicit_matching_order() -> None:
    inputs = valid_inputs()
    without_operations = changed(inputs, amendment_operations=(), preconditions=())
    reused_id = inputs.prior_state.model_copy(update={"version": 2, "as_of_order": 1})
    with pytest.raises(ValidationError):
        changed(without_operations, prior_state=reused_id)

    advanced = inputs.prior_state.model_copy(update={"id": uid(99), "version": 2, "as_of_order": 1})
    missing_first_order = (
        inputs.source_documents[0],
        inputs.source_documents[1].model_copy(update={"amendment_order": None}),
        inputs.source_documents[2].model_copy(update={"amendment_order": 2}),
    )
    with pytest.raises(ValidationError):
        changed(
            without_operations,
            prior_state=advanced,
            source_documents=missing_first_order,
        )

    advanced_second = advanced.model_copy(update={"as_of_order": 2})
    valid_limited = changed(
        without_operations,
        prior_state=advanced_second,
        source_documents=missing_first_order,
    )
    assert not valid_limited.has_complete_order


def test_advanced_state_can_name_explicit_order_beyond_document_count() -> None:
    inputs = valid_inputs()
    sources = (
        inputs.source_documents[0],
        inputs.source_documents[1],
        inputs.source_documents[2].model_copy(update={"amendment_order": 3}),
    )
    advanced = inputs.prior_state.model_copy(update={"id": uid(99), "version": 2, "as_of_order": 3})
    unresolved = changed(
        inputs,
        source_documents=sources,
        prior_state=advanced,
        amendment_operations=(),
        preconditions=(),
    )
    assert not unresolved.has_complete_order


def test_preconditions_bind_exact_state_operation_and_target() -> None:
    inputs = valid_inputs()
    precondition = inputs.preconditions[0]
    for update in (
        {"prior_state": StateReference(id=uid(99), version=1, as_of_order=0)},
        {"prior_state": StateReference(id=inputs.prior_state.id, version=2, as_of_order=0)},
        {"prior_state": StateReference(id=inputs.prior_state.id, version=1, as_of_order=1)},
        {"operation_sha256": "b" * 64},
        {"target": None},
        {"target": TargetExpectation(requirement_id=uid(99), revision_id=uid(16))},
    ):
        with pytest.raises(ValidationError):
            changed(inputs, preconditions=(precondition.model_copy(update=update),))

    operation = inputs.amendment_operations[0].operation
    absent = operation.model_copy(update={"target_requirement_id": uid(99)})
    accepted = inputs.amendment_operations[0].model_copy(
        update={"operation": absent, "operation_sha256": operation_fingerprint(absent)}
    )
    expected = precondition.model_copy(
        update={
            "operation_sha256": accepted.operation_sha256,
            "target": TargetExpectation(requirement_id=uid(99), revision_id=uid(16)),
        }
    )
    with pytest.raises(ValidationError):
        changed(inputs, amendment_operations=(accepted,), preconditions=(expected,))


def test_nonapplied_results_never_claim_a_state_change() -> None:
    state = StateReference(id=uid(1), version=1, as_of_order=0)
    for status in ApplicationStatus:
        if status == ApplicationStatus.APPLIED:
            result = ApplicationResult(
                status=status,
                operation_id=uid(2),
                source_document_id=uid(5),
                source_amendment_order=1,
                prior_state=state,
                resulting_state=StateReference(id=uid(3), version=2, as_of_order=1),
                change_id=uid(4),
            )
            assert result.change_id == uid(4)
        else:
            result = ApplicationResult(
                status=status,
                operation_id=uid(2),
                source_document_id=uid(5),
                prior_state=state,
                reason_code="manual_review",
                reference_ids=(uid(2),),
            )
            assert result.resulting_state is None
            with pytest.raises(ValidationError):
                ApplicationResult(
                    status=status,
                    operation_id=uid(2),
                    source_document_id=uid(5),
                    prior_state=state,
                    reason_code="manual_review",
                    reference_ids=(uid(2),),
                    resulting_state=StateReference(id=uid(3), version=2, as_of_order=1),
                )

    for resulting in (
        StateReference(id=state.id, version=2, as_of_order=1),
        StateReference(id=uid(3), version=2, as_of_order=0),
        StateReference(id=uid(3), version=2, as_of_order=2),
    ):
        with pytest.raises(ValidationError):
            ApplicationResult(
                status=ApplicationStatus.APPLIED,
                operation_id=uid(2),
                source_document_id=uid(5),
                source_amendment_order=1,
                prior_state=state,
                resulting_state=resulting,
                change_id=uid(4),
            )


def test_conflict_resolution_is_bound_to_exact_version() -> None:
    conflict = ConflictReference(
        prior_state=StateReference(id=uid(1), version=1, as_of_order=0),
        operation_id=uid(2),
        operation_sha256=SHA,
        target_requirement_id=uid(3),
        conflict_code="competing_value",
        competing_inputs=(
            ConflictInputReference(
                input_id=uid(4),
                version="1",
                fingerprint_sha256=SHA,
                value_sha256="b" * 64,
            ),
            ConflictInputReference(
                input_id=uid(5),
                version="1",
                fingerprint_sha256="c" * 64,
                value_sha256="d" * 64,
            ),
        ),
    )
    resolution = ConflictResolution(
        conflict=conflict,
        conflict_id=conflict.identity,
        decision=ConflictDecision.DEFER,
        rationale="Needs review",
        decided_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert ConflictResolution.model_validate_json(resolution.model_dump_json()) == resolution
    assert (
        conflict.identity
        == conflict.model_copy(
            update={"competing_inputs": tuple(reversed(conflict.competing_inputs))}
        ).identity
    )
    with pytest.raises(ValidationError):
        ConflictResolution.model_validate(
            resolution.model_dump()
            | {
                "conflict": conflict.model_copy(
                    update={
                        "prior_state": StateReference(id=uid(1), version=2, as_of_order=1),
                    }
                ),
            }
        )
    with pytest.raises(ValidationError):
        ConflictResolution.model_validate(
            resolution.model_dump()
            | {
                "conflict": conflict.model_copy(update={"operation_sha256": "b" * 64}),
            }
        )
    changed_competitor = conflict.model_copy(
        update={
            "competing_inputs": (
                conflict.competing_inputs[0].model_copy(update={"value_sha256": "e" * 64}),
                conflict.competing_inputs[1],
            )
        }
    )
    assert changed_competitor.identity != conflict.identity
    with pytest.raises(ValidationError):
        ConflictResolution.model_validate(
            resolution.model_dump() | {"conflict": changed_competitor}
        )


def test_limited_coverage_needs_explicit_reason() -> None:
    with pytest.raises(ValidationError):
        DocumentCoverage(source_document_id=uid(1), status=CoverageStatus.UNKNOWN)
    with pytest.raises(ValidationError):
        DocumentCoverage(source_document_id=uid(1), status=CoverageStatus.INCOMPLETE)


def test_authorization_and_issue_references_preserve_source_lineage() -> None:
    inputs = valid_inputs()
    accepted = inputs.amendment_operations[0]
    with pytest.raises(ValidationError):
        AcceptedAmendmentOperation.model_validate(
            accepted.model_dump()
            | {
                "authorization": accepted.authorization.model_copy(
                    update={
                        "verification": accepted.authorization.verification.model_copy(
                            update={"source_document_id": uid(99)}
                        )
                    }
                )
            }
        )
    with pytest.raises(ValidationError):
        changed(
            inputs,
            unresolved_issues=(
                ReconciliationIssueReference(
                    issue_id=uid(20),
                    source_document_id=inputs.source_documents[2].id,
                    operation_id=accepted.operation.id,
                    reason="Wrong amendment",
                ),
            ),
        )


def test_original_acceptance_cannot_reference_amendment_candidate() -> None:
    inputs = valid_inputs()
    acceptance = inputs.original_acceptances[0]
    with pytest.raises(ValidationError):
        OriginalCandidateAcceptance.model_validate(
            acceptance.model_dump()
            | {
                "verification": acceptance.verification.model_copy(
                    update={
                        "document_kind": "amendment",
                        "candidate": CandidateReference(collection="proposals", candidate_index=0),
                    }
                )
            }
        )
