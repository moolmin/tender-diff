"""Unit contracts for amendment updates that target an explicitly selected accepted fact."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from pydantic import TypeAdapter, ValidationError
from test_reconciliation_operations import case

from app.analysis.contracts import (
    AppliedRevisionEvent,
    CanonicalFinding,
    canonical_analysis_fingerprint,
)
from app.domain.metadata import MetadataApproval, MetadataChoice
from app.domain.models import (
    AcceptedFact,
    AmendmentOperation,
    ChangeRecord,
    OperationKind,
    RemoveRequirement,
    TextValue,
    UpdateAcceptedFact,
    UpdateRequirement,
)
from app.reconciliation.models import (
    AcceptedAmendmentOperation,
    ConflictInputReference,
    ConflictReference,
    StateReference,
    TargetExpectation,
    operation_fingerprint,
)
from app.reconciliation.operations import (
    AmendmentReviewDecision,
    AmendmentReviewKind,
    OperationResolutionError,
    OperationResolutionStatus,
    resolve_amendment_operation,
)
from app.verification.models import (
    CandidateReference,
    ParseArtifactReference,
    VerificationInputs,
)

OPERATION = TypeAdapter(AmendmentOperation)


def U(value: int) -> UUID:
    return UUID(int=value)


def _with_fact(monkeypatch, value="May", **kwargs):
    decision, state, sources, requirement = case(monkeypatch, **kwargs)
    fact = AcceptedFact(
        id=uuid4(),
        tender_id=state.tender_id,
        field_name="Proposal closing",
        value=TextValue(value=value),
        evidence_ids=requirement.evidence_ids,
    )
    state = state.model_copy(update={"accepted_facts": (fact,)})
    decision = decision.model_copy(
        update={"selected_target_id": None, "approved_addition_name": None}
    )
    return decision, state, sources, requirement, fact


def _resolve(decision, state, sources):
    return resolve_amendment_operation(None, decision=decision, prior_state=state, sources=sources)


def test_existing_payloads_parse_to_their_class_and_hashes_are_unchanged():
    # F1: the golden values were captured from the implementation before fact updates existed.
    update = UpdateRequirement(
        id=U(1),
        tender_id=U(2),
        source_document_id=U(3),
        evidence_ids=(U(4),),
        kind=OperationKind.UPDATE,
        target_requirement_id=U(5),
        new_value=TextValue(value="June"),
    )
    assert operation_fingerprint(update) == (
        "c2610028c600a4f31304840084cb7d93598b2bbb2abf3a4192b931817494ac54"
    )
    fact = UpdateAcceptedFact(
        id=U(1),
        tender_id=U(2),
        source_document_id=U(3),
        evidence_ids=(U(4),),
        kind=OperationKind.UPDATE,
        target_fact_id=U(5),
        new_value=TextValue(value="June"),
    )
    unresolved = update.model_copy(update={"target_requirement_id": None})
    remove = RemoveRequirement(
        id=U(1),
        tender_id=U(2),
        source_document_id=U(3),
        evidence_ids=(U(4),),
        kind=OperationKind.REMOVE,
        target_requirement_id=U(5),
    )
    for operation in (update, unresolved, remove, fact):
        assert type(OPERATION.validate_json(operation.model_dump_json())) is type(operation)
        assert type(OPERATION.validate_python(operation)) is type(operation)
        assert OPERATION.validate_json(operation.model_dump_json()) == operation
    assert "target_fact_id" not in update.model_dump(mode="json")
    assert operation_fingerprint(fact) != operation_fingerprint(update)

    inputs = VerificationInputs(
        extraction_run_id=U(6),
        extraction_artifact_sha256="d" * 64,
        document_kind="amendment",
        candidate=CandidateReference(collection="proposals", candidate_index=0, evidence_index=0),
        source_document_id=U(3),
        source_sha256="a" * 64,
        parse_artifact=ParseArtifactReference(run_id=U(7), artifact_sha256="c" * 64),
    )
    decision = AmendmentReviewDecision(
        id=U(8),
        decision=AmendmentReviewKind.ACCEPT,
        tender_id=U(2),
        source_document_id=U(3),
        source_sha256="a" * 64,
        verification_execution_id=U(9),
        verification_inputs=inputs,
        proposal_sha256="e" * 64,
        prior_state=StateReference(id=U(10), version=1, as_of_order=0),
        selected_target_id=U(5),
        rationale="r",
        reviewed_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    snapshot = json.dumps(decision.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(snapshot.encode()).hexdigest() == (
        "2890c52197eed78eeb23d6a807306aab592c2d89db93138564ddd93b487e2619"
    )
    assert AmendmentReviewDecision.model_validate_json(snapshot) == decision
    reference = ConflictReference(
        prior_state=StateReference(id=U(10), version=1, as_of_order=0),
        operation_id=U(1),
        operation_sha256="f" * 64,
        target_requirement_id=U(5),
        conflict_code="competing_values",
        competing_inputs=(
            ConflictInputReference(input_id=U(1), version="1", fingerprint_sha256="f" * 64),
        ),
    )
    assert reference.identity == (
        "19266a79a436dd37cb7882a9bb44f42aacd3398739793a02e654098ab8663092"
    )
    common = {
        "operation_id": U(1),
        "source_document_id": U(3),
        "requirement_id": U(5),
        "from_state_id": U(10),
        "to_state_id": U(12),
        "operation": OperationKind.UPDATE,
        "evidence_ids": (U(4),),
    }
    finding = CanonicalFinding.model_validate(
        common
        | {
            "finding_id": U(11),
            "application_status": "applied",
            "semantic_status": "undetermined",
            "comparison_reason": "normalization_unknown",
            "materiality": "undetermined",
            "materiality_reason": "prerequisite_unknown",
            "revision_ids": (U(13), U(14)),
        },
        strict=False,
    )
    assert canonical_analysis_fingerprint(finding) == (
        "209a2b06266bfdd8feb21eec1f5d2ef2eab1ac55276314c5485ea889d5fb915c"
    )
    event = AppliedRevisionEvent(
        change_id=U(11), previous_revision_id=U(13), revision_id=U(14), **common
    )
    assert canonical_analysis_fingerprint(event) == (
        "c24cdb94c18be6a4aeab19aa639ed8531297a6b0d9341c4a5efab1a5d3f43a6d"
    )
    change = ChangeRecord(
        id=U(11),
        tender_id=U(2),
        source_document_id=U(3),
        operation_id=U(1),
        requirement_id=U(5),
        kind=OperationKind.UPDATE,
        previous_value=TextValue(value="May"),
        new_value=TextValue(value="June"),
        evidence_ids=(U(4),),
        from_state_id=U(10),
        to_state_id=U(12),
    )
    assert hashlib.sha256(change.model_dump_json().encode()).hexdigest() == (
        "00cffdf809260d057de41fc04519102edd07eb839145a362239599562eef38bc"
    )
    with pytest.raises(ValidationError, match="exactly one"):
        ChangeRecord.model_validate(change.model_dump() | {"accepted_fact_id": U(6)})
    with pytest.raises(ValidationError, match="updates only"):
        ChangeRecord.model_validate(
            change.model_dump()
            | {"requirement_id": None, "accepted_fact_id": U(6), "kind": OperationKind.ADD}
        )
    target = TargetExpectation(
        requirement_id=U(5), revision_id=U(13), current_value_sha256="0" * 64
    )
    assert hashlib.sha256(target.model_dump_json().encode()).hexdigest() == (
        "77d017175325cfee1cedfb9c82c9322bfec98362b471378606c9a41e19699aaa"
    )
    with pytest.raises(ValidationError):
        TargetExpectation(accepted_fact_id=U(6), revision_id=U(13))


def test_fact_update_round_trips_inside_accepted_operation(monkeypatch):
    decision, state, sources, _, fact = _with_fact(monkeypatch)
    decision = decision.model_copy(update={"selected_fact_id": fact.id})
    accepted = _resolve(decision, state, sources).accepted
    assert isinstance(accepted.operation, UpdateAcceptedFact)
    restored = AcceptedAmendmentOperation.model_validate_json(accepted.model_dump_json())
    assert restored == accepted and isinstance(restored.operation, UpdateAcceptedFact)


def test_resolved_fact_update_keeps_candidate_targets_and_uses_model_value(monkeypatch):
    # N13: target discovery is unchanged; the fact comes only from the explicit selection.
    decision, state, sources, requirement, fact = _with_fact(monkeypatch)
    hints = _resolve(decision, state, sources)
    assert hints.reason == "selected_target_required"
    result = _resolve(decision.model_copy(update={"selected_fact_id": fact.id}), state, sources)
    assert result.status == OperationResolutionStatus.RESOLVED
    assert result.candidate_target_ids == hints.candidate_target_ids == (requirement.id,)
    assert result.accepted.operation.target_fact_id == fact.id
    assert result.accepted.operation.new_value == TextValue(value="June")
    assert result.accepted.operation.evidence_ids == (result.evidence.id,)


def test_resolved_intent_fact_update_uses_the_verified_quote(monkeypatch):
    # A5
    decision, state, sources, _, fact = _with_fact(monkeypatch, intent="clarify")
    decision = decision.model_copy(
        update={"selected_fact_id": fact.id, "resolved_intent": OperationKind.UPDATE}
    )
    result = _resolve(decision, state, sources)
    assert result.status == OperationResolutionStatus.RESOLVED
    assert result.accepted.operation.new_value == TextValue(value="Deadline now June")


def test_fact_target_cannot_be_combined_with_requirement_target_or_name(monkeypatch):
    # N3
    decision, *_ = case(monkeypatch)
    snapshot = decision.model_dump(mode="json")
    fact_id = str(uuid4())
    for extra in (
        {"selected_fact_id": fact_id},
        {"selected_fact_id": fact_id, "selected_target_id": None, "approved_addition_name": "x"},
    ):
        with pytest.raises(ValidationError, match="fact target"):
            AmendmentReviewDecision.model_validate_json(json.dumps(snapshot | extra))
    with pytest.raises(ValidationError, match="Only acceptance"):
        AmendmentReviewDecision.model_validate_json(
            json.dumps(
                snapshot
                | {"decision": "defer", "selected_target_id": None}
                | {"selected_fact_id": fact_id}
            )
        )
    valid = AmendmentReviewDecision.model_validate_json(
        json.dumps(snapshot | {"selected_target_id": None, "selected_fact_id": fact_id})
    )
    assert valid.model_dump(mode="json")["selected_fact_id"] == fact_id


def test_targets_are_never_inferred_across_kinds(monkeypatch):
    # N4
    decision, state, sources, requirement, fact = _with_fact(monkeypatch)
    by_target = _resolve(
        decision.model_copy(update={"selected_target_id": fact.id}), state, sources
    )
    assert (by_target.status, by_target.reason) == (
        OperationResolutionStatus.UNRESOLVED_TARGET,
        "selected_target_unavailable",
    )
    by_fact = _resolve(
        decision.model_copy(update={"selected_fact_id": requirement.id}), state, sources
    )
    assert (by_fact.status, by_fact.reason) == (
        OperationResolutionStatus.UNRESOLVED_TARGET,
        "selected_fact_unavailable",
    )
    assert by_fact.accepted is None


@pytest.mark.parametrize("intent", [OperationKind.ADD, OperationKind.REMOVE])
def test_fact_targets_require_an_update(monkeypatch, intent):
    # N5
    decision, state, sources, _, fact = _with_fact(monkeypatch, intent=intent)
    result = _resolve(decision.model_copy(update={"selected_fact_id": fact.id}), state, sources)
    assert (result.status, result.reason) == (
        OperationResolutionStatus.UNRESOLVED_TARGET,
        "fact_target_requires_update",
    )
    assert result.accepted is None


def test_metadata_approval_is_not_applicable_to_facts(monkeypatch):
    # N6
    decision, state, sources, _, fact = _with_fact(monkeypatch)
    approval = MetadataApproval(category=MetadataChoice(action="unknown"))
    decision = decision.model_copy(
        update={
            "selected_fact_id": fact.id,
            "version": "amendment-review-v2",
            "metadata_approval": approval,
        }
    )
    with pytest.raises(OperationResolutionError) as error:
        _resolve(decision, state, sources)
    assert error.value.code == "metadata_not_applicable_to_fact"


@pytest.mark.parametrize(("value", "status"), [("May", "resolved"), ("April", "conflict")])
def test_fact_previous_value_must_match(monkeypatch, value, status):
    # N7, with the matching value as positive control.
    decision, state, sources, _, fact = _with_fact(monkeypatch, value=value)
    result = _resolve(decision.model_copy(update={"selected_fact_id": fact.id}), state, sources)
    assert result.status == status
    if status == "conflict":
        assert result.reason == "previous_value_mismatch" and result.accepted is None


def test_supersession_never_links_different_fact_lineages():
    from app.analysis.actions import _validated_superseded_findings

    def finding(finding_id, lineage, successor=None):
        return CanonicalFinding.model_validate(
            {
                "finding_id": finding_id,
                "operation_id": uuid4(),
                "source_document_id": U(3),
                "requirement_id": None,
                "fact_lineage_id": lineage,
                "from_state_id": U(10),
                "to_state_id": U(12),
                "operation": "update",
                "application_status": "applied",
                "semantic_status": "undetermined",
                "comparison_reason": "normalization_unknown",
                "materiality": "undetermined",
                "materiality_reason": "prerequisite_unknown",
                "superseded_by_finding_id": successor,
            },
            strict=False,
        )

    assert _validated_superseded_findings((finding(U(1), U(7), U(2)), finding(U(2), U(7)))) == {
        U(1)
    }
    with pytest.raises(ValueError, match="same requirement or fact"):
        _validated_superseded_findings((finding(U(1), U(7), U(2)), finding(U(2), U(8))))
    with pytest.raises(ValidationError, match="exactly one"):
        finding(U(1), None)
