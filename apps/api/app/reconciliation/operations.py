"""Read-backed, deterministic mapping of reviewed amendment proposals."""

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator
from sqlalchemy.orm import Session

from app.db.repositories import (
    ExtractionRunRepository,
    SourceDocumentRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.domain.metadata import MetadataApproval, NormalizedSemantics, RequirementMetadata
from app.domain.models import (
    AddRequirement,
    DocumentKind,
    DomainModel,
    EvidenceLocation,
    EvidenceSpan,
    OperationKind,
    RemoveRequirement,
    Requirement,
    ReviewIssue,
    SourceDocument,
    TenderState,
    TextValue,
    UpdateAcceptedFact,
    UpdateRequirement,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import AmendmentDocumentExtraction, AmendmentProposal
from app.reconciliation.models import (
    AcceptedAmendmentOperation,
    AmendmentAuthorization,
    StateReference,
    metadata_operation_fingerprint,
    operation_fingerprint,
    superseded_operation_fingerprint,
)
from app.verification.models import VerificationInputs


def proposal_fingerprint(proposal: AmendmentProposal) -> str:
    payload = json.dumps(proposal.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _id(*parts: object) -> UUID:
    return uuid5(
        NAMESPACE_URL, json.dumps(("tenderdiff-amendment-operation-v1", *parts), sort_keys=True)
    )


class AmendmentReviewKind(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    DEFER = "defer"


class AmendmentReviewDecision(DomainModel):
    version: Literal["amendment-review-v1", "amendment-review-v2"] = "amendment-review-v1"
    id: UUID
    decision: AmendmentReviewKind
    tender_id: UUID
    source_document_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verification_execution_id: UUID
    verification_inputs: VerificationInputs
    proposal_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prior_state: StateReference
    selected_target_id: UUID | None = None
    approved_addition_name: str | None = Field(default=None, min_length=1)
    rationale: str = Field(min_length=1)
    reviewed_at: datetime
    reviewer: Literal["local_unattributed"] = "local_unattributed"
    metadata_approval: MetadataApproval | None = None
    supersedes_review_decision_ids: tuple[UUID, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # A human classification for a proposal the model left unresolved or called a clarification
    # (for example a Q&A addendum answer that does not say whether it adds or updates). The
    # new value is then the
    # verified evidence quote, never model text. Omitted when unset so earlier decisions
    # keep their serialized form.
    resolved_intent: Literal[OperationKind.ADD, OperationKind.UPDATE] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # An explicitly selected accepted-fact row of the prior state for an update; never inferred
    # from target hints. Omitted when unset so earlier decisions keep their serialized form.
    selected_fact_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def valid_decision(self) -> "AmendmentReviewDecision":
        if self.verification_inputs.document_kind != DocumentKind.AMENDMENT or (
            self.verification_inputs.candidate.collection != "proposals"
        ):
            raise ValueError("Amendment review must bind one amendment proposal")
        if (
            self.verification_inputs.source_document_id != self.source_document_id
            or self.verification_inputs.source_sha256 != self.source_sha256
        ):
            raise ValueError("Amendment review source identity does not match verification")
        if self.reviewed_at.tzinfo is None or self.reviewed_at.utcoffset() is None:
            raise ValueError("Amendment review timestamp must be timezone-aware")
        if not self.rationale.strip() or (
            self.approved_addition_name is not None and not self.approved_addition_name.strip()
        ):
            raise ValueError("Review rationale and approved name cannot be blank")
        if (self.version == "amendment-review-v2") != (self.metadata_approval is not None):
            raise ValueError("Metadata approval requires the v2 amendment review contract")
        if self.decision != AmendmentReviewKind.ACCEPT and (
            self.selected_target_id is not None
            or self.approved_addition_name is not None
            or self.metadata_approval is not None
            or self.supersedes_review_decision_ids
            or self.resolved_intent is not None
            or self.selected_fact_id is not None
        ):
            raise ValueError("Only acceptance may select targets, names, intents, or metadata")
        if self.selected_fact_id is not None and (
            self.selected_target_id is not None or self.approved_addition_name is not None
        ):
            raise ValueError("A fact target cannot be combined with a requirement target or name")
        if self.supersedes_review_decision_ids != tuple(
            sorted(set(self.supersedes_review_decision_ids))
        ):
            raise ValueError("Superseded review decision IDs must be unique and sorted")
        return self


class OperationResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    UNRESOLVED_TARGET = "unresolved_target"
    UNRESOLVED_ORDER = "unresolved_order"
    CONFLICT = "conflict"
    UNSUPPORTED = "unsupported"
    REJECTED = "rejected"
    DEFERRED = "deferred"


class OperationResolution(DomainModel):
    status: OperationResolutionStatus
    reason: str = Field(min_length=1)
    candidate_target_ids: tuple[UUID, ...] = ()
    target_rule: Literal["exact_name_or_prior_text_v1"] = "exact_name_or_prior_text_v1"
    accepted: AcceptedAmendmentOperation | None = None
    evidence: EvidenceSpan | None = None
    issue: ReviewIssue | None = None
    decision_id: UUID
    verification_execution_id: UUID
    proposal_sha256: str

    @model_validator(mode="after")
    def valid_outcome(self) -> "OperationResolution":
        if self.status == OperationResolutionStatus.RESOLVED and (
            self.accepted is None or self.evidence is None or self.issue is not None
        ):
            raise ValueError("Resolved operation requires accepted operation and evidence")
        if self.status != OperationResolutionStatus.RESOLVED and self.accepted is not None:
            raise ValueError("Unresolved operation cannot claim acceptance")
        if (
            len(set(self.candidate_target_ids)) != len(self.candidate_target_ids)
            or tuple(sorted(self.candidate_target_ids)) != self.candidate_target_ids
        ):
            raise ValueError("Candidate target identities must be unique and sorted")
        return self


class OperationResolutionError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def load_amendment_proposal(session: Session, source: SourceDocument, inputs: VerificationInputs):
    run = ExtractionRunRepository(session).get(inputs.extraction_run_id)
    if (
        run is None
        or run.source_document_id != source.id
        or run.source_sha256 != source.content_sha256
        or run.outcome != "success"
        or run.result_artifact is None
        or run.configuration.get("document_kind") != "amendment"
    ):
        raise OperationResolutionError("extraction_run_mismatch")
    artifact = run.result_artifact
    content = canonical_artifact_bytes(artifact)
    if (
        hashlib.sha256(content).hexdigest() != inputs.extraction_artifact_sha256
        or run.configuration.get("artifact_sha256") != inputs.extraction_artifact_sha256
        or run.configuration.get("artifact_size_bytes") != len(content)
        or artifact.get("schema_version") != "1"
    ):
        raise OperationResolutionError("extraction_artifact_mismatch")
    try:
        output = AmendmentDocumentExtraction.model_validate_json(
            canonical_artifact_bytes(artifact["output"])
        )
        if output.model_dump(mode="json") != artifact["output"] or (
            artifact["normalization"]["source_document_id"] != str(source.id)
            or artifact["normalization"]["source_sha256"] != source.content_sha256
            or artifact["normalization"]["document_kind"] != "amendment"
            or artifact["normalization"]["version"] != "procurement-values-v1"
        ):
            raise ValueError
        return output.proposals[inputs.candidate.candidate_index]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise OperationResolutionError("proposal_unavailable") from exc


def resolve_amendment_operation(
    session: Session,
    *,
    decision: AmendmentReviewDecision,
    prior_state: TenderState,
    sources: tuple[SourceDocument, ...],
    historical_replay: bool = False,
) -> OperationResolution:
    """Resolve one reviewed proposal without persisting or applying it."""
    state = StateReference(
        id=prior_state.id, version=prior_state.version, as_of_order=prior_state.as_of_order
    )
    if decision.prior_state != state or prior_state.tender_id != decision.tender_id:
        raise OperationResolutionError("stale_prior_state")
    if (
        len({item.id for item in sources}) != len(sources)
        or any(item.tender_id != decision.tender_id for item in sources)
        or sum(item.kind == DocumentKind.ORIGINAL for item in sources) != 1
    ):
        raise OperationResolutionError("source_sequence_invalid")
    source_repository = SourceDocumentRepository(session)
    source = source_repository.get(decision.tender_id, decision.source_document_id)
    if (
        source is None
        or source.kind != DocumentKind.AMENDMENT
        or source.content_sha256 != decision.source_sha256
        or source not in sources
    ):
        raise OperationResolutionError("amendment_source_mismatch")
    inputs = decision.verification_inputs
    proposal = load_amendment_proposal(session, source, inputs)
    if proposal_fingerprint(proposal) != decision.proposal_sha256:
        raise OperationResolutionError("proposal_fingerprint_mismatch")
    execution = VerificationExecutionRepository(session).get(
        decision.tender_id, decision.verification_execution_id
    )
    if execution is None or execution.verification.inputs != inputs:
        raise OperationResolutionError("verification_mismatch")
    verification = execution.verification
    if (
        verification.resolution.status != "resolved"
        or verification.source_match.status != "unique"
        or len(verification.source_match.locations) != 1
        or inputs.candidate.evidence_index is None
        or inputs.candidate.evidence_index >= len(proposal.evidence)
        or not proposal.evidence[inputs.candidate.evidence_index].quote
    ):
        raise OperationResolutionError("evidence_unverified")
    location = verification.source_match.locations[0]
    if location.representation == "table_cell":
        evidence_location = EvidenceLocation(page=location.location.page)
    elif location.representation == "page_text":
        evidence_location = location.location
    else:
        raise OperationResolutionError("evidence_source_mismatch")
    if (
        location.source_document_id != source.id
        or inputs.parse_artifact is None
        or location.parse_run_id != inputs.parse_artifact.run_id
        or location.parse_artifact_sha256 != inputs.parse_artifact.artifact_sha256
    ):
        raise OperationResolutionError("evidence_source_mismatch")
    quote = proposal.evidence[inputs.candidate.evidence_index].quote
    evidence_id = _id(
        "evidence",
        str(decision.tender_id),
        str(source.id),
        source.content_sha256,
        str(inputs.extraction_run_id),
        inputs.extraction_artifact_sha256,
        inputs.candidate.model_dump(mode="json"),
        evidence_location.model_dump(mode="json"),
        quote,
    )
    evidence = EvidenceSpan(
        id=evidence_id,
        tender_id=decision.tender_id,
        source_document_id=source.id,
        quote=quote,
        location=evidence_location,
    )
    name_matches = {
        item.id for item in prior_state.requirements if item.name == proposal.target_description
    }
    value_matches = {
        item.id
        for item in prior_state.requirements
        if proposal.previous_value is not None
        and isinstance(item.value, TextValue)
        and item.value.value == proposal.previous_value
    }
    candidates = tuple(sorted(name_matches | value_matches))

    def outcome(status: OperationResolutionStatus, reason: str) -> OperationResolution:
        issue = ReviewIssue(
            id=_id("issue", str(decision.id), status.value, reason),
            tender_id=decision.tender_id,
            kind=(
                "unresolved_target"
                if status == OperationResolutionStatus.UNRESOLVED_TARGET
                else "conflict"
                if status == OperationResolutionStatus.CONFLICT
                else "other"
            ),
            description=reason,
            source_document_ids=(source.id,),
            evidence_ids=(evidence.id,),
        )
        return OperationResolution(
            status=status,
            reason=reason,
            candidate_target_ids=candidates,
            evidence=evidence,
            issue=issue,
            decision_id=decision.id,
            verification_execution_id=execution.id,
            proposal_sha256=decision.proposal_sha256,
        )

    if decision.decision == AmendmentReviewKind.REJECT:
        return outcome(OperationResolutionStatus.REJECTED, "review_rejected")
    if decision.decision == AmendmentReviewKind.DEFER:
        return outcome(OperationResolutionStatus.DEFERRED, "review_deferred")
    # Page through the registered sources: a caller's plausible order-1 record is not evidence
    # that the registered predecessor exists, nor may a caller omit a registered predecessor.
    registered: list[SourceDocument] = []
    page_size = 100
    while True:
        page = source_repository.list_for_tender(
            decision.tender_id, limit=page_size, offset=len(registered)
        )
        registered.extend(page)
        if len(page) < page_size:
            break
    if any(source_repository.get(decision.tender_id, item.id) != item for item in sources):
        return outcome(OperationResolutionStatus.UNRESOLVED_ORDER, "source_sequence_unverified")
    registered_through_selected = {
        item.id: item
        for item in registered
        if item.kind == DocumentKind.ORIGINAL
        or (
            item.kind == DocumentKind.AMENDMENT
            and (
                # Immutable orders make later registrations irrelevant to applied order identity.
                (item.amendment_order is None and not historical_replay)
                or source.amendment_order is None
                or (
                    item.amendment_order is not None
                    and item.amendment_order <= source.amendment_order
                )
            )
        )
    }
    supplied_through_selected = {
        item.id: item
        for item in sources
        if item.kind == DocumentKind.ORIGINAL
        or (
            item.kind == DocumentKind.AMENDMENT
            and (
                item.amendment_order is None
                or source.amendment_order is None
                or item.amendment_order <= source.amendment_order
            )
        )
    }
    if registered_through_selected != supplied_through_selected:
        return outcome(OperationResolutionStatus.UNRESOLVED_ORDER, "source_sequence_incomplete")
    supplied_orders = [
        item.amendment_order
        for item in sources
        if item.kind == DocumentKind.AMENDMENT and item.amendment_order is not None
    ]
    earlier_orders = sorted(
        item.amendment_order
        for item in sources
        if item.kind == DocumentKind.AMENDMENT
        and item.amendment_order is not None
        and source.amendment_order is not None
        and item.amendment_order <= source.amendment_order
    )
    if (
        source.amendment_order is None
        or len(supplied_orders) != len(set(supplied_orders))
        or any(
            item.kind == DocumentKind.AMENDMENT and item.amendment_order is None for item in sources
        )
        or earlier_orders != list(range(1, source.amendment_order + 1))
        or prior_state.as_of_order not in {source.amendment_order - 1, source.amendment_order}
    ):
        return outcome(OperationResolutionStatus.UNRESOLVED_ORDER, "amendment_order_unresolved")
    intent = proposal.intent
    new_value = proposal.proposed_value
    if decision.resolved_intent is not None:
        if proposal.intent not in {"unresolved", "clarify"}:
            raise OperationResolutionError("resolved_intent_not_applicable")
        intent, new_value = decision.resolved_intent, quote
    if intent not in {OperationKind.ADD, OperationKind.UPDATE, OperationKind.REMOVE}:
        return outcome(OperationResolutionStatus.UNSUPPORTED, "operation_intent_unsupported")
    if name_matches and value_matches and not (name_matches & value_matches):
        return outcome(OperationResolutionStatus.UNRESOLVED_TARGET, "target_hints_conflict")
    if decision.selected_fact_id is not None:
        # Fact targets come only from the explicit selection; the requirement target hints and
        # candidate_target_ids above are reported unchanged and never select a fact.
        if intent != OperationKind.UPDATE:
            return outcome(
                OperationResolutionStatus.UNRESOLVED_TARGET, "fact_target_requires_update"
            )
        if decision.metadata_approval is not None:
            raise OperationResolutionError("metadata_not_applicable_to_fact")
        facts = [
            item for item in prior_state.accepted_facts if item.id == decision.selected_fact_id
        ]
        if len(facts) != 1:
            return outcome(OperationResolutionStatus.UNRESOLVED_TARGET, "selected_fact_unavailable")
        fact = facts[0]
        if not isinstance(fact.value, TextValue):
            return outcome(OperationResolutionStatus.UNSUPPORTED, "target_value_type_unsupported")
        if proposal.previous_value is not None and fact.value.value != proposal.previous_value:
            return outcome(OperationResolutionStatus.CONFLICT, "previous_value_mismatch")
        operation = UpdateAcceptedFact(
            id=_id("operation", str(decision.id), decision.proposal_sha256),
            tender_id=decision.tender_id,
            source_document_id=source.id,
            evidence_ids=(evidence.id,),
            kind=OperationKind.UPDATE,
            target_fact_id=fact.id,
            new_value=TextValue(value=new_value),
        )
    elif intent == OperationKind.ADD:
        if decision.selected_target_id is not None or not decision.approved_addition_name:
            return outcome(OperationResolutionStatus.UNRESOLVED_TARGET, "addition_name_required")
        requirement_id = _id("requirement", str(decision.id), decision.proposal_sha256)
        operation = AddRequirement(
            id=_id("operation", str(decision.id), decision.proposal_sha256),
            tender_id=decision.tender_id,
            source_document_id=source.id,
            evidence_ids=(evidence.id,),
            kind=OperationKind.ADD,
            requirement=Requirement(
                id=requirement_id,
                tender_id=decision.tender_id,
                name=decision.approved_addition_name,
                value=TextValue(value=new_value),
                evidence_ids=(evidence.id,),
            ),
        )
    else:
        if decision.approved_addition_name is not None or decision.selected_target_id is None:
            return outcome(OperationResolutionStatus.UNRESOLVED_TARGET, "selected_target_required")
        targets = [
            item for item in prior_state.requirements if item.id == decision.selected_target_id
        ]
        if len(targets) != 1:
            return outcome(
                OperationResolutionStatus.UNRESOLVED_TARGET, "selected_target_unavailable"
            )
        target = targets[0]
        if not isinstance(target.value, TextValue):
            return outcome(OperationResolutionStatus.UNSUPPORTED, "target_value_type_unsupported")
        if proposal.previous_value is not None and target.value.value != proposal.previous_value:
            return outcome(OperationResolutionStatus.CONFLICT, "previous_value_mismatch")
        common = {
            "id": _id("operation", str(decision.id), decision.proposal_sha256),
            "tender_id": decision.tender_id,
            "source_document_id": source.id,
            "evidence_ids": (evidence.id,),
            "target_requirement_id": target.id,
        }
        operation = (
            UpdateRequirement(
                kind=OperationKind.UPDATE,
                new_value=TextValue(value=new_value),
                **common,
            )
            if intent == OperationKind.UPDATE
            else RemoveRequirement(kind=OperationKind.REMOVE, **common)
        )
    metadata = None
    version = "1"
    fingerprint = operation_fingerprint(operation)
    if decision.metadata_approval is not None:
        if isinstance(operation, RemoveRequirement):
            raise OperationResolutionError("metadata_not_applicable_to_removal")
        approval = decision.metadata_approval
        category_choice = approval.category
        normalization_choice = approval.normalized
        prior_metadata = RequirementMetadata()
        prior_revision_id = None
        raw_changed = True
        if isinstance(operation, UpdateRequirement):
            prior_revision_id = TenderStateRepository(session).revision_map(
                decision.tender_id, prior_state.id
            )[operation.target_requirement_id]
            prior_metadata = (
                TenderStateRepository(session)
                .revision_metadata_map(decision.tender_id, prior_state.id)
                .get(operation.target_requirement_id, RequirementMetadata())
            )
            prior_value = next(
                item.value
                for item in prior_state.requirements
                if item.id == operation.target_requirement_id
            )
            raw_changed = prior_value != operation.new_value
            if category_choice is None:
                raise OperationResolutionError("category_decision_required")
            if normalization_choice is None:
                if raw_changed:
                    raise OperationResolutionError("normalization_decision_required")
                normalization_action = "inherit"
            else:
                normalization_action = normalization_choice.action
        else:
            normalization_action = (
                normalization_choice.action if normalization_choice else "unknown"
            )
        category_action = category_choice.action if category_choice else "unknown"
        if any(
            action == "inherit" for action in (category_action, normalization_action)
        ) and isinstance(operation, AddRequirement):
            raise OperationResolutionError("metadata_inheritance_unavailable")
        if raw_changed and normalization_action == "inherit":
            raise OperationResolutionError("normalization_inheritance_stale")
        category = (
            category_choice.value
            if category_action == "approved" and category_choice is not None
            else prior_metadata.category
            if category_action == "inherit"
            else None
        )
        normalized = (
            normalization_choice.value
            if normalization_action == "approved" and normalization_choice is not None
            else prior_metadata.normalized
            if normalization_action == "inherit"
            else NormalizedSemantics(status="unknown")
        )
        inherited = (
            prior_revision_id if "inherit" in {category_action, normalization_action} else None
        )
        metadata = RequirementMetadata(
            category=category,
            normalized=normalized,
            category_decision_id=(
                decision.id
                if category_action in {"approved", "unknown"} and category_choice is not None
                else prior_metadata.category_decision_id
            ),
            normalized_decision_id=(
                decision.id
                if normalization_action in {"approved", "unknown"}
                and normalization_choice is not None
                else prior_metadata.normalized_decision_id
            ),
            inherited_from_revision_id=inherited,
            category_content_sha256=(
                hashlib.sha256(
                    canonical_artifact_bytes(category_choice.model_dump(mode="json"))
                ).hexdigest()
                if category_choice is not None
                else prior_metadata.category_content_sha256
            ),
            normalized_content_sha256=(
                hashlib.sha256(
                    canonical_artifact_bytes(normalization_choice.model_dump(mode="json"))
                ).hexdigest()
                if normalization_choice is not None
                else prior_metadata.normalized_content_sha256
            ),
        )
        version = "2"
    authorization = AmendmentAuthorization(
        authorization_id=decision.id,
        authorization_version=decision.version,
        verification_id=execution.id,
        verification=inputs,
        superseded_review_decision_ids=decision.supersedes_review_decision_ids,
    )
    version = "3" if decision.supersedes_review_decision_ids else version
    if version == "3":
        fingerprint = superseded_operation_fingerprint(operation, metadata, authorization)
    elif metadata is not None:
        fingerprint = metadata_operation_fingerprint(operation, metadata, authorization)
    accepted = AcceptedAmendmentOperation(
        operation=operation,
        source_sha256=source.content_sha256,
        operation_version=version,
        operation_sha256=fingerprint,
        authorization=authorization,
        metadata=metadata,
    )
    return OperationResolution(
        status=OperationResolutionStatus.RESOLVED,
        reason="reviewed_operation_resolved",
        candidate_target_ids=candidates,
        accepted=accepted,
        evidence=evidence,
        decision_id=decision.id,
        verification_execution_id=execution.id,
        proposal_sha256=decision.proposal_sha256,
    )


__all__ = [
    "AmendmentReviewDecision",
    "AmendmentReviewKind",
    "OperationResolution",
    "OperationResolutionError",
    "OperationResolutionStatus",
    "proposal_fingerprint",
    "resolve_amendment_operation",
]
