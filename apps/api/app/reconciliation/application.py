"""Apply one explicitly ordered amendment in a service-owned transaction."""

import hashlib
import json
from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import TenderRecord
from app.db.repositories import (
    AmendmentRepository,
    EvidenceRepository,
    PersistedDataIntegrityError,
    RepositoryIntegrityError,
    ReviewDecisionRepository,
    SourceDocumentRepository,
    TenderStateRepository,
)
from app.domain.models import (
    AcceptedFact,
    AddRequirement,
    ChangeRecord,
    DomainModel,
    RemoveRequirement,
    Requirement,
    TenderState,
    UpdateAcceptedFact,
    UpdateRequirement,
)
from app.reconciliation.conflicts import (
    amendment_conflict,
    application_conflict_gate,
    record_conflict,
)
from app.reconciliation.models import (
    AcceptedAmendmentOperation,
    ApplicationPreconditions,
    StateReference,
    TargetExpectation,
)
from app.reconciliation.operations import (
    AmendmentReviewDecision,
    OperationResolutionError,
    OperationResolutionStatus,
    resolve_amendment_operation,
)


def _id(*parts: object) -> UUID:
    return uuid5(NAMESPACE_URL, json.dumps(("tenderdiff-application-v1", *parts)))


def _value_sha(value: object) -> str:
    payload = json.dumps(value.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _target(operation) -> tuple[str, UUID | None]:
    """The single requirement identity or accepted-fact row one operation affects."""
    if isinstance(operation, UpdateAcceptedFact):
        return ("fact", operation.target_fact_id)
    if isinstance(operation, AddRequirement):
        return ("requirement", operation.requirement.id)
    return ("requirement", operation.target_requirement_id)


def build_application_preconditions(
    session: Session, prior_state: TenderState, accepted: AcceptedAmendmentOperation
) -> ApplicationPreconditions:
    operation = accepted.operation
    target = None
    if isinstance(operation, UpdateAcceptedFact):
        fact = next(
            item for item in prior_state.accepted_facts if item.id == operation.target_fact_id
        )
        target = TargetExpectation(
            accepted_fact_id=fact.id, current_value_sha256=_value_sha(fact.value)
        )
    elif isinstance(operation, (UpdateRequirement, RemoveRequirement)):
        requirement_id = operation.target_requirement_id
        requirement = next(item for item in prior_state.requirements if item.id == requirement_id)
        revision_id = TenderStateRepository(session).revision_map(
            prior_state.tender_id, prior_state.id
        )[requirement_id]
        target = TargetExpectation(
            requirement_id=requirement_id,
            revision_id=revision_id,
            current_value_sha256=_value_sha(requirement.value),
        )
    return ApplicationPreconditions(
        prior_state=StateReference(
            id=prior_state.id, version=prior_state.version, as_of_order=prior_state.as_of_order
        ),
        operation_id=operation.id,
        source_document_id=operation.source_document_id,
        source_sha256=accepted.source_sha256,
        operation_version=accepted.operation_version,
        operation_sha256=accepted.operation_sha256,
        target=target,
    )


class BatchStatus(StrEnum):
    APPLIED = "applied"
    ALREADY_APPLIED = "already_applied"
    STALE_STATE = "stale_state"
    UNRESOLVED = "unresolved"
    PRECONDITION_FAILED = "precondition_failed"
    CONFLICT = "conflict"


class ApplicationBatchResult(DomainModel):
    status: BatchStatus
    reason_code: str
    operation_ids: tuple[UUID, ...] = ()
    prior_state: StateReference
    resulting_state: StateReference | None = None
    change_ids: tuple[UUID, ...] = ()
    conflict_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def valid_result(self) -> "ApplicationBatchResult":
        if self.status == BatchStatus.APPLIED:
            if self.resulting_state is None or len(self.operation_ids) != len(self.change_ids):
                raise ValueError("Applied batch needs a snapshot and every change")
        elif self.resulting_state is not None or self.change_ids:
            raise ValueError("Non-applied batch cannot claim a durable change")
        return self


def apply_amendment(
    session: Session,
    *,
    tender_id: UUID,
    expected: StateReference,
    decisions: tuple[AmendmentReviewDecision, ...],
    preconditions: tuple[ApplicationPreconditions, ...],
) -> ApplicationBatchResult:
    """Lock before reading state, re-resolve decisions, and atomically append one snapshot."""
    if not decisions or len({decision.id for decision in decisions}) != len(decisions):
        raise ValueError("A nonempty set of distinct review decisions is required")

    def outcome(
        status: BatchStatus,
        reason: str,
        ids: tuple[UUID, ...] = (),
        conflict_ids: tuple[str, ...] = (),
    ) -> ApplicationBatchResult:
        return ApplicationBatchResult(
            status=status,
            reason_code=reason,
            operation_ids=ids,
            prior_state=expected,
            conflict_ids=conflict_ids,
        )

    try:
        with session.begin():
            if (
                session.scalar(
                    select(TenderRecord.id).where(TenderRecord.id == tender_id).with_for_update()
                )
                is None
            ):
                raise ValueError("Tender does not exist")
            states = TenderStateRepository(session)
            current = states.get(tender_id)
            if current is None:
                return outcome(BatchStatus.STALE_STATE, "baseline_missing")
            current_ref = StateReference(
                id=current.id, version=current.version, as_of_order=current.as_of_order
            )
            if current_ref != expected:
                amendments = AmendmentRepository(session)
                applied = tuple(
                    amendments.applied_operation_for_decision(tender_id, decision)
                    for decision in decisions
                )
                if all(operation_id is not None for operation_id in applied):
                    return outcome(BatchStatus.ALREADY_APPLIED, "decision_in_history", applied)
                return outcome(BatchStatus.STALE_STATE, "expected_state_mismatch")
            amendments = AmendmentRepository(session)
            exact = tuple(
                amendments.applied_operation_for_decision(tender_id, decision)
                for decision in decisions
            )
            for decision, operation_id in zip(decisions, exact, strict=True):
                if operation_id is not None:
                    continue
                lookup = amendments.proposal_applications(tender_id, decision.verification_inputs)
                if lookup.status == "applied":
                    return outcome(BatchStatus.CONFLICT, "proposal_already_applied")
                if lookup.status == "ambiguous":
                    return outcome(BatchStatus.CONFLICT, "application_identity_ambiguous")
            sources_repo = SourceDocumentRepository(session)
            sources = []
            while True:
                page = sources_repo.list_for_tender(tender_id, limit=100, offset=len(sources))
                sources.extend(page)
                if len(page) < 100:
                    break
            if len({decision.source_document_id for decision in decisions}) != 1:
                return outcome(BatchStatus.CONFLICT, "multiple_amendment_sources")
            source = sources_repo.get(tender_id, decisions[0].source_document_id)
            if (
                source is None
                or source.amendment_order is None
                or source.amendment_order not in {current.as_of_order, current.as_of_order + 1}
            ):
                return outcome(BatchStatus.UNRESOLVED, "amendment_order_not_next")
            ordered_decisions = tuple(
                sorted(
                    decisions,
                    key=lambda item: (
                        item.verification_inputs.candidate.candidate_index,
                        item.verification_inputs.candidate.evidence_index or 0,
                        str(item.id),
                    ),
                )
            )
            proposal_paths = [
                (
                    item.verification_inputs.candidate.collection,
                    item.verification_inputs.candidate.candidate_index,
                )
                for item in ordered_decisions
            ]
            if len(set(proposal_paths)) != len(proposal_paths):
                return outcome(BatchStatus.CONFLICT, "duplicate_proposal_path")
            try:
                resolved = tuple(
                    resolve_amendment_operation(
                        session, decision=decision, prior_state=current, sources=tuple(sources)
                    )
                    for decision in ordered_decisions
                )
            except OperationResolutionError as exc:
                return outcome(BatchStatus.UNRESOLVED, exc.code)
            if any(item.status != OperationResolutionStatus.RESOLVED for item in resolved):
                return outcome(BatchStatus.UNRESOLVED, "amendment_review_unresolved")
            accepted = tuple(item.accepted for item in resolved)
            operation_ids = tuple(item.operation.id for item in accepted)
            if len(set(operation_ids)) != len(operation_ids):
                return outcome(BatchStatus.CONFLICT, "duplicate_operation_identity", operation_ids)
            gated = application_conflict_gate(
                session, tender_id=tender_id, prior=expected, operation_ids=operation_ids
            )
            if gated is not None:
                return outcome(BatchStatus.CONFLICT, gated[1], operation_ids, (gated[0],))
            if any(
                amendments.was_applied(tender_id, operation_id) for operation_id in operation_ids
            ):
                return outcome(BatchStatus.ALREADY_APPLIED, "operation_in_history", operation_ids)
            review_decisions = ReviewDecisionRepository(session)
            for decision in ordered_decisions:
                if decision.decision.value != "accept":
                    continue
                try:
                    required = review_decisions.effective_amendment_blockers(
                        tender_id, decision.verification_inputs
                    )
                except PersistedDataIntegrityError:
                    raise
                except RepositoryIntegrityError:
                    return outcome(BatchStatus.CONFLICT, "review_history_ambiguous", operation_ids)
                supplied = decision.supersedes_review_decision_ids
                if not required and supplied:
                    return outcome(
                        BatchStatus.CONFLICT, "review_supersession_unnecessary", operation_ids
                    )
                if required and not supplied:
                    return outcome(
                        BatchStatus.CONFLICT, "review_decision_blocks_acceptance", operation_ids
                    )
                if required and supplied != required:
                    return outcome(
                        BatchStatus.CONFLICT, "review_supersession_mismatch", operation_ids
                    )
            by_precondition = {item.operation_id: item for item in preconditions}
            if len(by_precondition) != len(preconditions) or set(by_precondition) != set(
                operation_ids
            ):
                return outcome(
                    BatchStatus.PRECONDITION_FAILED, "precondition_set_mismatch", operation_ids
                )
            revision_ids = states.revision_map(tender_id, current.id)
            revision_metadata = states.revision_metadata_map(tender_id, current.id)
            requirements = {item.id: item for item in current.requirements}
            if set(requirements) != set(revision_ids):
                raise ValueError("Current snapshot revision membership is incomplete")
            facts = {item.id: item for item in current.accepted_facts}
            affected = [_target(item.operation) for item in accepted]
            if len(set(affected)) != len(affected):
                duplicate_target = next(target for target in affected if affected.count(target) > 1)
                competing = tuple(
                    item for item in accepted if _target(item.operation) == duplicate_target
                )
                kinds = {item.operation.kind for item in competing}
                code = (
                    "duplicate_add_identity"
                    if kinds == {"add"}
                    else "incompatible_operations"
                    if "remove" in kinds
                    else "competing_values"
                )
                target_kind, target_id = duplicate_target
                case = amendment_conflict(
                    prior_state=current,
                    operations=competing,
                    code=code,
                    target_requirement_id=target_id if target_kind == "requirement" else None,
                    target_fact_id=target_id if target_kind == "fact" else None,
                )
                conflict_id = record_conflict(
                    session,
                    case,
                    tuple(item.evidence for item in resolved if item.accepted in competing),
                )
                return outcome(BatchStatus.CONFLICT, code, operation_ids, (conflict_id,))

            def failed_target(item, resolution, reason: str) -> ApplicationBatchResult:
                target_kind, target_id = _target(item.operation)
                case = amendment_conflict(
                    prior_state=current,
                    operations=(item,),
                    code=reason,
                    target_requirement_id=target_id if target_kind == "requirement" else None,
                    target_fact_id=target_id if target_kind == "fact" else None,
                )
                conflict_id = record_conflict(session, case, (resolution.evidence,))
                return outcome(
                    BatchStatus.PRECONDITION_FAILED,
                    reason,
                    operation_ids,
                    (conflict_id,),
                )

            for item, resolution in zip(accepted, resolved, strict=True):
                op = item.operation
                condition = by_precondition[op.id]
                if (
                    condition.prior_state != expected
                    or condition.source_document_id != op.source_document_id
                    or condition.source_sha256 != item.source_sha256
                    or condition.operation_version != item.operation_version
                    or condition.operation_sha256 != item.operation_sha256
                ):
                    return outcome(
                        BatchStatus.PRECONDITION_FAILED,
                        "operation_identity_mismatch",
                        operation_ids,
                    )
                if isinstance(op, AddRequirement):
                    if condition.target is not None or op.requirement.id in requirements:
                        return failed_target(item, resolution, "addition_identity_present")
                elif isinstance(op, UpdateAcceptedFact):
                    fact = facts.get(op.target_fact_id)
                    if (
                        fact is None
                        or condition.target is None
                        or condition.target.accepted_fact_id != op.target_fact_id
                    ):
                        return failed_target(item, resolution, "target_missing")
                    if condition.target.current_value_sha256 != _value_sha(fact.value):
                        return failed_target(item, resolution, "target_value_mismatch")
                else:
                    target = requirements.get(op.target_requirement_id)
                    if (
                        target is None
                        or condition.target is None
                        or condition.target.requirement_id != op.target_requirement_id
                    ):
                        return failed_target(item, resolution, "target_missing")
                    if (
                        condition.target.revision_id is not None
                        and condition.target.revision_id != revision_ids[target.id]
                    ):
                        return failed_target(item, resolution, "target_revision_mismatch")
                    if (
                        condition.target.current_value_sha256 is not None
                        and condition.target.current_value_sha256 != _value_sha(target.value)
                    ):
                        return failed_target(item, resolution, "target_value_mismatch")
                    if (
                        isinstance(op, UpdateRequirement)
                        and item.metadata is None
                        and op.target_requirement_id in revision_metadata
                    ):
                        return outcome(
                            BatchStatus.PRECONDITION_FAILED,
                            "metadata_decision_required",
                            operation_ids,
                        )
            evidence_repository = EvidenceRepository(session)
            for item, decision, resolution in zip(
                accepted, ordered_decisions, resolved, strict=True
            ):
                if (
                    item.authorization.authorization_id != decision.id
                    or item.authorization.verification_id != decision.verification_execution_id
                ):
                    return outcome(BatchStatus.CONFLICT, "authorization_mismatch", operation_ids)
                if item.operation.evidence_ids != (resolution.evidence.id,):
                    return outcome(
                        BatchStatus.CONFLICT, "operation_evidence_mismatch", operation_ids
                    )
                existing = evidence_repository.list_by_ids(tender_id, (resolution.evidence.id,))
                if existing and existing != (resolution.evidence,):
                    return outcome(
                        BatchStatus.CONFLICT, "evidence_identity_conflict", operation_ids
                    )
            new_state_id = _id("state", str(current.id), *(str(item) for item in operation_ids))
            new_version = current.version + 1
            changes = []
            revision_sources = {}
            fact_updates = {}
            for item, decision, resolution in zip(
                accepted, ordered_decisions, resolved, strict=True
            ):
                op = item.operation
                if isinstance(op, UpdateAcceptedFact):
                    # A fact update touches no requirement, revision or metadata.
                    fact_updates[op.target_fact_id] = op
                    changes.append(
                        ChangeRecord(
                            id=_id("change", str(new_state_id), str(op.id)),
                            tender_id=tender_id,
                            source_document_id=source.id,
                            operation_id=op.id,
                            requirement_id=None,
                            accepted_fact_id=op.target_fact_id,
                            kind=op.kind,
                            previous_value=facts[op.target_fact_id].value,
                            new_value=op.new_value,
                            evidence_ids=op.evidence_ids,
                            from_state_id=current.id,
                            to_state_id=new_state_id,
                        )
                    )
                    if not evidence_repository.list_by_ids(tender_id, (resolution.evidence.id,)):
                        evidence_repository.add(resolution.evidence)
                    amendments.add_operation(op)
                    amendments.add_acceptance(op.id, tender_id, decision, item.operation_sha256)
                    continue
                old = requirements.get(
                    op.requirement.id
                    if isinstance(op, AddRequirement)
                    else op.target_requirement_id
                )
                requirement_id = (
                    op.requirement.id
                    if isinstance(op, AddRequirement)
                    else op.target_requirement_id
                )
                new_value = None
                if isinstance(op, AddRequirement):
                    requirements[requirement_id] = op.requirement
                    new_value = op.requirement.value
                    if item.metadata is None:
                        revision_metadata.pop(requirement_id, None)
                    else:
                        revision_metadata[requirement_id] = item.metadata
                elif isinstance(op, UpdateRequirement):
                    requirements[requirement_id] = Requirement(
                        id=old.id,
                        tender_id=tender_id,
                        name=old.name,
                        value=op.new_value,
                        evidence_ids=op.evidence_ids,
                    )
                    new_value = op.new_value
                    if item.metadata is None:
                        revision_metadata.pop(requirement_id, None)
                    else:
                        revision_metadata[requirement_id] = item.metadata
                elif isinstance(op, RemoveRequirement):
                    del requirements[requirement_id]
                    revision_ids.pop(requirement_id)
                    revision_metadata.pop(requirement_id, None)
                if not isinstance(op, RemoveRequirement):
                    revision_ids[requirement_id] = _id("revision", str(new_state_id), str(op.id))
                    revision_sources[requirement_id] = source.id
                changes.append(
                    ChangeRecord(
                        id=_id("change", str(new_state_id), str(op.id)),
                        tender_id=tender_id,
                        source_document_id=source.id,
                        operation_id=op.id,
                        requirement_id=requirement_id,
                        kind=op.kind,
                        previous_value=old.value if old is not None else None,
                        new_value=new_value,
                        evidence_ids=op.evidence_ids,
                        from_state_id=current.id,
                        to_state_id=new_state_id,
                    )
                )
                existing_evidence = evidence_repository.list_by_ids(
                    tender_id, (resolution.evidence.id,)
                )
                if not existing_evidence:
                    evidence_repository.add(resolution.evidence)
                amendments.add_operation(op)
                amendments.add_acceptance(op.id, tender_id, decision, item.operation_sha256)
            # Every fact row keeps its derived identity; only an updated fact takes the
            # operation's value and its single amendment evidence span.
            next_facts = tuple(
                sorted(
                    (
                        AcceptedFact(
                            id=_id("fact", str(new_state_id), str(fact.id)),
                            tender_id=tender_id,
                            field_name=fact.field_name,
                            value=(
                                fact_updates[fact.id].new_value
                                if fact.id in fact_updates
                                else fact.value
                            ),
                            evidence_ids=(
                                fact_updates[fact.id].evidence_ids
                                if fact.id in fact_updates
                                else fact.evidence_ids
                            ),
                        )
                        for fact in current.accepted_facts
                    ),
                    key=lambda item: item.id,
                )
            )
            next_state = TenderState(
                id=new_state_id,
                tender_id=tender_id,
                version=new_version,
                as_of_order=source.amendment_order,
                requirements=tuple(sorted(requirements.values(), key=lambda item: item.id)),
                accepted_facts=next_facts,
                applied_change_ids=tuple(change.id for change in changes),
            )
            states.append(
                next_state,
                revision_ids,
                revision_sources,
                revision_metadata=revision_metadata,
                changes=tuple(changes),
            )
            return ApplicationBatchResult(
                status=BatchStatus.APPLIED,
                reason_code="amendment_applied",
                operation_ids=operation_ids,
                prior_state=expected,
                resulting_state=StateReference(
                    id=next_state.id,
                    version=next_state.version,
                    as_of_order=next_state.as_of_order,
                ),
                change_ids=tuple(change.id for change in changes),
            )
    except IntegrityError as exc:
        # The unique operation constraint is the final duplicate guard for concurrent writers.
        if (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            == "uq_change_records_tender_operation"
        ):
            return outcome(BatchStatus.ALREADY_APPLIED, "operation_unique_race")
        raise


__all__ = ["ApplicationBatchResult", "BatchStatus", "apply_amendment"]
