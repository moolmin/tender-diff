"""Construct an evidence-backed original tender state from exact persisted decisions."""

import hashlib
import json
from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    ReconciliationConflictDecisionRecord,
    ReconciliationConflictRecord,
    TenderRecord,
)
from app.db.repositories import (
    ExtractionRunRepository,
    PersistedDataIntegrityError,
    ReviewDecisionRepository,
    SourceDocumentRepository,
    VerificationExecutionRepository,
)
from app.domain.metadata import RequirementMetadata
from app.domain.models import (
    AcceptedFact,
    DocumentKind,
    DomainModel,
    EvidenceLocation,
    EvidenceSpan,
    Requirement,
    TenderState,
    TextValue,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import CandidateStatus, OriginalDocumentExtraction
from app.extraction.normalization import NORMALIZATION_VERSION, NormalizationStatus
from app.reconciliation.conflicts import BaselineConflict, BaselineConflictInput, record_conflict
from app.reconciliation.models import OriginalCandidateAcceptance
from app.verification.models import CandidateReference, SourceMatchStatus
from app.verification.policy import (
    TEXTUAL_EVIDENCE_REASON,
    TEXTUAL_POLICY_VERSIONS,
    AcceptancePolicyStatus,
    HumanDecisionKind,
)


class BaselineError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class BaselineConflictError(BaselineError):
    def __init__(
        self, conflicts: tuple[tuple[BaselineConflict, tuple[EvidenceSpan, ...]], ...]
    ) -> None:
        self.conflicts = conflicts
        self.conflict, self.evidence = conflicts[0]
        super().__init__("accepted_value_conflict")


class BaselineCoverage(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    UNKNOWN = "unknown"


class BaselineRequest(DomainModel):
    schema_version: str = Field(default="1", pattern=r"^1$")
    tender_id: UUID
    source_document_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    extraction_run_id: UUID
    extraction_artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    acceptances: tuple[OriginalCandidateAcceptance, ...] = ()

    @model_validator(mode="after")
    def exact_references(self) -> "BaselineRequest":
        paths = [item.verification.candidate for item in self.acceptances]
        if len(set(paths)) != len(paths):
            raise ValueError("Accepted candidate paths must be unique")
        if any(
            item.verification.source_document_id != self.source_document_id
            or item.verification.source_sha256 != self.source_sha256
            or item.verification.extraction_run_id != self.extraction_run_id
            or item.verification.extraction_artifact_sha256 != self.extraction_artifact_sha256
            for item in self.acceptances
        ):
            raise ValueError("Accepted references must bind the selected source and artifact")
        return self


class BaselineLineage(DomainModel):
    candidate: CandidateReference
    extraction_run_id: UUID
    extraction_artifact_sha256: str
    parse_run_id: UUID
    parse_artifact_sha256: str
    verification_id: UUID
    decision_id: UUID
    evidence_id: UUID
    domain_id: UUID


class BaselineRevision(DomainModel):
    requirement_id: UUID
    revision_id: UUID
    source_document_id: UUID
    metadata: RequirementMetadata | None = None


class BaselineResult(DomainModel):
    schema_version: str = Field(default="1", pattern=r"^1$")
    request: BaselineRequest
    state: TenderState
    evidence: tuple[EvidenceSpan, ...]
    revisions: tuple[BaselineRevision, ...]
    lineage: tuple[BaselineLineage, ...]
    coverage: BaselineCoverage
    unresolved_candidates: tuple[CandidateReference, ...]
    resolved_conflict_id: str | None = None
    selected_conflict_input_id: UUID | None = None
    resolved_conflict_ids: tuple[str, ...] = ()
    selected_conflict_input_ids: tuple[UUID, ...] = ()

    @property
    def revision_ids(self) -> dict[UUID, UUID]:
        return {item.requirement_id: item.revision_id for item in self.revisions}

    @property
    def revision_sources(self) -> dict[UUID, UUID]:
        return {item.requirement_id: item.source_document_id for item in self.revisions}

    @property
    def revision_metadata(self) -> dict[UUID, RequirementMetadata]:
        return {
            item.requirement_id: item.metadata
            for item in self.revisions
            if item.metadata is not None
        }


def _identity(*parts: object) -> UUID:
    return uuid5(
        NAMESPACE_URL, json.dumps(("tenderdiff-baseline-v1", *parts), separators=(",", ":"))
    )


def _path(reference: CandidateReference) -> tuple[str, int, int]:
    return reference.collection, reference.candidate_index, reference.evidence_index or 0


def build_baseline(
    session: Session, request: BaselineRequest, *, existing: BaselineResult | None = None
) -> BaselineResult:
    """Read exact immutable inputs; caller owns any transaction and persistence."""
    if session is not None:
        session.scalar(
            select(TenderRecord.id).where(TenderRecord.id == request.tender_id).with_for_update()
        )
    source = SourceDocumentRepository(session).get(request.tender_id, request.source_document_id)
    if (
        source is None
        or source.kind != DocumentKind.ORIGINAL
        or source.content_sha256 != request.source_sha256
    ):
        raise BaselineError("original_source_mismatch")
    run = ExtractionRunRepository(session).get(request.extraction_run_id)
    if (
        run is None
        or run.source_document_id != source.id
        or run.source_sha256 != source.content_sha256
        or run.outcome != "success"
        or run.result_artifact is None
        or run.configuration.get("document_kind") != "original"
    ):
        raise BaselineError("extraction_run_mismatch")
    artifact = run.result_artifact
    content = canonical_artifact_bytes(artifact)
    if (
        hashlib.sha256(content).hexdigest() != request.extraction_artifact_sha256
        or run.configuration.get("artifact_sha256") != request.extraction_artifact_sha256
        or run.configuration.get("artifact_size_bytes") != len(content)
        or artifact.get("schema_version") != "1"
    ):
        raise BaselineError("extraction_artifact_mismatch")
    try:
        output = OriginalDocumentExtraction.model_validate_json(
            canonical_artifact_bytes(artifact["output"])
        )
        if output.model_dump(mode="json") != artifact["output"]:
            raise ValueError
        normalization = artifact["normalization"]
        if (
            normalization["document_kind"] != "original"
            or normalization["source_document_id"] != str(source.id)
            or normalization["source_sha256"] != source.content_sha256
            or normalization["version"] != NORMALIZATION_VERSION
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise BaselineError("extraction_artifact_invalid") from exc

    candidates = {
        (collection, index): candidate
        for collection in ("metadata", "requirements")
        for index, candidate in enumerate(getattr(output, collection))
    }
    selected: set[tuple[str, int]] = set()
    evidence: list[EvidenceSpan] = []
    requirements: list[Requirement] = []
    facts: list[AcceptedFact] = []
    revisions: list[BaselineRevision] = []
    lineage: list[BaselineLineage] = []
    field_inputs: dict[
        tuple[str, str], list[tuple[UUID, object, UUID, OriginalCandidateAcceptance]]
    ] = {}

    for accepted in sorted(
        request.acceptances, key=lambda item: _path(item.verification.candidate)
    ):
        inputs = accepted.verification
        path = inputs.candidate
        key = (path.collection, path.candidate_index)
        candidate = candidates.get(key)
        if (
            candidate is None
            or candidate.status != CandidateStatus.EXTRACTED
            or candidate.extracted_value is None
        ):
            raise BaselineError("candidate_unavailable")
        if key in selected:
            raise BaselineError("candidate_duplicate")
        selected.add(key)
        execution = VerificationExecutionRepository(session).get(
            request.tender_id, accepted.verification_id
        )
        try:
            decision = ReviewDecisionRepository(session).require_effective_acceptance(
                request.tender_id, accepted.verification_id, accepted.decision_id
            )
        except PersistedDataIntegrityError:
            raise
        except ValueError as exc:
            raise BaselineError("acceptance_invalid") from exc
        if execution is None or decision is None:
            raise BaselineError("acceptance_missing")
        verification = execution.verification
        if (
            execution.tender_id != request.tender_id
            or verification.inputs != inputs
            or decision.tender_id != request.tender_id
            or decision.source_document_id != source.id
            or decision.verification_execution_id != execution.id
            or decision.decision.decision != HumanDecisionKind.ACCEPT
            or decision.decision.verification != verification
            or decision.decision.policy != execution.policy
            or execution.policy.status != AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
            or execution.policy.inputs != inputs
            or verification.source_match.status != SourceMatchStatus.UNIQUE
            or len(verification.source_match.locations) != 1
            or path.evidence_index is None
            or path.evidence_index >= len(candidate.evidence)
        ):
            raise BaselineError("acceptance_invalid")
        if decision.decision.metadata_approval is not None and path.collection != "requirements":
            raise BaselineError("metadata_approval_not_applicable")
        location = verification.source_match.locations[0]
        if location.representation == "table_cell":
            evidence_location = EvidenceLocation(page=location.location.page)
        elif location.representation == "page_text":
            evidence_location = location.location
        else:
            raise BaselineError("evidence_mismatch")
        clue = candidate.evidence[path.evidence_index]
        if (
            not clue.quote
            or location.source_document_id != source.id
            or inputs.parse_artifact is None
            or location.parse_run_id != inputs.parse_artifact.run_id
            or location.parse_artifact_sha256 != inputs.parse_artifact.artifact_sha256
        ):
            raise BaselineError("evidence_mismatch")
        try:
            normalized = normalization[path.collection][path.candidate_index]
            if normalized["candidate"] != candidate.model_dump(mode="json") or normalized["value"][
                "status"
            ] not in (
                {NormalizationStatus.NORMALIZED.value}
                | (
                    {NormalizationStatus.UNSUPPORTED.value}
                    if execution.policy.policy_version in TEXTUAL_POLICY_VERSIONS
                    and execution.policy.reason == TEXTUAL_EVIDENCE_REASON
                    else set()
                )
            ):
                raise ValueError
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise BaselineError("normalization_mismatch") from exc
        field = (path.collection, candidate.name)
        identity = (
            str(request.tender_id),
            str(source.id),
            source.content_sha256,
            str(run.id),
            request.extraction_artifact_sha256,
            path.collection,
            path.candidate_index,
            path.evidence_index,
            evidence_location.model_dump(mode="json"),
            clue.quote,
        )
        evidence_id = _identity("evidence", *identity)
        domain_id = _identity(path.collection, *identity)
        field_inputs.setdefault(field, []).append((domain_id, candidate, evidence_id, accepted))
        evidence.append(
            EvidenceSpan(
                id=evidence_id,
                tender_id=request.tender_id,
                source_document_id=source.id,
                quote=clue.quote,
                location=evidence_location,
            )
        )
        if path.collection == "requirements":
            approval = decision.decision.metadata_approval
            metadata = None
            if approval is not None:
                if any(
                    choice is not None and choice.action == "inherit"
                    for choice in (approval.category, approval.normalized)
                ):
                    raise BaselineError("baseline_metadata_inheritance_invalid")
                category_choice = approval.category
                normalization_choice = approval.normalized
                metadata = RequirementMetadata(
                    category=(
                        category_choice.value
                        if category_choice is not None and category_choice.action == "approved"
                        else None
                    ),
                    normalized=(
                        normalization_choice.value
                        if normalization_choice is not None
                        and normalization_choice.action == "approved"
                        else RequirementMetadata().normalized
                    ),
                    category_decision_id=(
                        decision.id
                        if category_choice is not None
                        and category_choice.action in {"approved", "unknown"}
                        else None
                    ),
                    normalized_decision_id=(
                        decision.id
                        if normalization_choice is not None
                        and normalization_choice.action in {"approved", "unknown"}
                        else None
                    ),
                    category_content_sha256=hashlib.sha256(
                        canonical_artifact_bytes(category_choice.model_dump(mode="json"))
                    ).hexdigest()
                    if category_choice is not None
                    else None,
                    normalized_content_sha256=(
                        hashlib.sha256(
                            canonical_artifact_bytes(normalization_choice.model_dump(mode="json"))
                        ).hexdigest()
                        if normalization_choice is not None
                        else None
                    ),
                )
            requirements.append(
                Requirement(
                    id=domain_id,
                    tender_id=request.tender_id,
                    name=candidate.name,
                    value=TextValue(value=candidate.extracted_value),
                    evidence_ids=(evidence_id,),
                )
            )
            revisions.append(
                BaselineRevision(
                    requirement_id=domain_id,
                    revision_id=_identity("revision", *identity),
                    source_document_id=source.id,
                    metadata=metadata,
                )
            )
        else:
            facts.append(
                AcceptedFact(
                    id=domain_id,
                    tender_id=request.tender_id,
                    field_name=candidate.name,
                    value=TextValue(value=candidate.extracted_value),
                    evidence_ids=(evidence_id,),
                )
            )
        lineage.append(
            BaselineLineage(
                candidate=path,
                extraction_run_id=run.id,
                extraction_artifact_sha256=request.extraction_artifact_sha256,
                parse_run_id=location.parse_run_id,
                parse_artifact_sha256=location.parse_artifact_sha256,
                verification_id=execution.id,
                decision_id=decision.id,
                evidence_id=evidence_id,
                domain_id=domain_id,
            )
        )

    conflicts: list[tuple[BaselineConflict, tuple[EvidenceSpan, ...]]] = []
    for (collection, name), competitors in sorted(field_inputs.items()):
        if len({item.extracted_value for _, item, _, _ in competitors}) <= 1:
            continue
        conflict = BaselineConflict(
            tender_id=request.tender_id,
            original_source_document_id=source.id,
            request_sha256=hashlib.sha256(
                canonical_artifact_bytes(
                    request.model_copy(
                        update={
                            "acceptances": tuple(
                                sorted(
                                    request.acceptances,
                                    key=lambda item: _path(item.verification.candidate),
                                )
                            )
                        }
                    ).model_dump(mode="json")
                )
            ).hexdigest(),
            field_key=f"{collection}:{name}",
            inputs=tuple(
                BaselineConflictInput(
                    input_id=domain_id,
                    fingerprint_sha256=hashlib.sha256(
                        canonical_artifact_bytes(candidate.model_dump(mode="json"))
                    ).hexdigest(),
                    value_sha256=hashlib.sha256(
                        canonical_artifact_bytes(
                            TextValue(value=candidate.extracted_value).model_dump(mode="json")
                        )
                    ).hexdigest(),
                    source_document_id=source.id,
                    source_sha256=source.content_sha256,
                    evidence_ids=(evidence_id,),
                    candidate=accepted.verification.candidate,
                    extraction_run_id=run.id,
                    extraction_artifact_sha256=request.extraction_artifact_sha256,
                    verification_id=accepted.verification_id,
                    decision_id=accepted.decision_id,
                )
                for domain_id, candidate, evidence_id, accepted in competitors
            ),
        )
        selected_evidence = tuple(
            item
            for item in evidence
            if item.id in {evidence_id for _, _, evidence_id, _ in competitors}
        )
        conflicts.append((conflict, selected_evidence))
    if conflicts:
        raise BaselineConflictError(tuple(conflicts))

    unresolved = tuple(
        CandidateReference(collection=collection, candidate_index=index)
        for collection, index in sorted(candidates)
        if (collection, index) not in selected
    )
    coverage = BaselineCoverage.INCOMPLETE if unresolved else BaselineCoverage.UNKNOWN
    state_identity = (
        str(request.tender_id),
        str(source.id),
        source.content_sha256,
        str(run.id),
        request.extraction_artifact_sha256,
        tuple(str(item.domain_id) for item in lineage),
        tuple(str(item.decision_id) for item in lineage),
    )
    state = TenderState(
        id=_identity("state", *state_identity),
        tender_id=request.tender_id,
        version=1,
        as_of_order=0,
        requirements=tuple(requirements),
        accepted_facts=tuple(sorted(facts, key=lambda item: item.id)),
    )
    canonical_request = request.model_copy(
        update={
            "acceptances": tuple(
                sorted(request.acceptances, key=lambda item: _path(item.verification.candidate))
            )
        }
    )
    result = BaselineResult(
        request=canonical_request,
        state=state,
        evidence=tuple(evidence),
        revisions=tuple(revisions),
        lineage=tuple(lineage),
        coverage=coverage,
        unresolved_candidates=unresolved,
    )
    if existing is not None and existing != result:
        raise BaselineError("existing_baseline_conflict")
    return existing or result


def build_or_record_baseline_conflicts(
    session: Session,
    *,
    request: BaselineRequest,
) -> BaselineResult | tuple[BaselineConflict, ...]:
    """Persist each independently reviewable original-value conflict."""
    with session.begin():
        if (
            session.scalar(
                select(TenderRecord.id)
                .where(TenderRecord.id == request.tender_id)
                .with_for_update()
            )
            is None
        ):
            raise BaselineError("tender_missing")
        try:
            return build_baseline(session, request=request)
        except BaselineConflictError as exc:
            for case, evidence in exc.conflicts:
                record_conflict(session, case, evidence)
            return tuple(case for case, _ in exc.conflicts)


def build_or_record_baseline_conflict(
    session: Session,
    *,
    request: BaselineRequest,
) -> BaselineResult | BaselineConflict:
    """Compatibility entry point that also records every discovered conflict."""
    result = build_or_record_baseline_conflicts(session, request=request)
    return result[0] if isinstance(result, tuple) else result


def build_baseline_from_conflict(
    session: Session,
    request: BaselineRequest,
    *,
    conflict_id: str,
    existing: BaselineResult | None = None,
) -> BaselineResult:
    """Compatibility entry point for one independently reviewed conflict."""
    return build_baseline_from_conflicts(
        session, request, conflict_ids=(conflict_id,), existing=existing
    )


def build_baseline_from_conflicts(
    session: Session,
    request: BaselineRequest,
    *,
    conflict_ids: tuple[str, ...],
    existing: BaselineResult | None = None,
) -> BaselineResult:
    """Replay one full request after every exact conflict has an individual ACCEPT."""
    try:
        build_baseline(session, request)
    except BaselineConflictError as exc:
        cases = tuple(case for case, _ in exc.conflicts)
    else:
        raise BaselineError("resolution_conflict_mismatch")
    case_ids = {case.identity for case in cases}
    if len(set(conflict_ids)) != len(conflict_ids) or set(conflict_ids) != case_ids:
        raise BaselineError("resolution_conflict_mismatch")
    selected_inputs = []
    competing_paths = set()
    for case in cases:
        conflict_id = case.identity
        record = session.get(ReconciliationConflictRecord, conflict_id)
        if (
            record is None
            or record.tender_id != request.tender_id
            or record.kind != "baseline"
            or record.status != "resolved"
            or BaselineConflict.model_validate_json(json.dumps(record.snapshot)).identity
            != case.identity
        ):
            raise BaselineError("resolution_missing_or_stale")
        decision = session.scalar(
            select(ReconciliationConflictDecisionRecord).where(
                ReconciliationConflictDecisionRecord.conflict_id == conflict_id,
                ReconciliationConflictDecisionRecord.tender_id == request.tender_id,
                ReconciliationConflictDecisionRecord.action.in_(("accept", "reject")),
            )
        )
        if (
            decision is None
            or decision.action != "accept"
            or decision.selected_input_id is None
            or decision.snapshot.get("conflict_id") != conflict_id
            or decision.snapshot.get("selected_input_id") != str(decision.selected_input_id)
        ):
            raise BaselineError("resolution_not_accepted")
        selected = next(
            (item for item in case.inputs if item.input_id == decision.selected_input_id), None
        )
        if selected is None:
            raise BaselineError("resolution_input_mismatch")
        selected_inputs.append(selected)
        competing_paths.update(item.candidate for item in case.inputs)
    selected_by_path = {item.candidate: item for item in selected_inputs}
    if len(selected_by_path) != len(selected_inputs):
        raise BaselineError("resolution_input_mismatch")
    filtered = request.model_copy(
        update={
            "acceptances": tuple(
                item
                for item in request.acceptances
                if item.verification.candidate not in competing_paths
                or (
                    item.verification.candidate in selected_by_path
                    and item.verification_id
                    == selected_by_path[item.verification.candidate].verification_id
                    and item.decision_id
                    == selected_by_path[item.verification.candidate].decision_id
                )
            )
        }
    )
    result = build_baseline(session, filtered)
    result = result.model_copy(
        update={
            "request": request.model_copy(
                update={
                    "acceptances": tuple(
                        sorted(
                            request.acceptances, key=lambda item: _path(item.verification.candidate)
                        )
                    )
                }
            ),
            "resolved_conflict_id": cases[0].identity if len(cases) == 1 else None,
            "selected_conflict_input_id": selected_inputs[0].input_id if len(cases) == 1 else None,
            "resolved_conflict_ids": tuple(sorted(case_ids)),
            "selected_conflict_input_ids": tuple(
                selected_by_path[item.candidate].input_id
                for item in sorted(selected_inputs, key=lambda item: _path(item.candidate))
            ),
        }
    )
    lineage_paths = {item.candidate for item in result.lineage}
    unresolved_paths = {
        (item.collection, item.candidate_index) for item in result.unresolved_candidates
    }
    excluded_paths = competing_paths - set(selected_by_path)
    if (
        result.coverage != BaselineCoverage.INCOMPLETE
        or not set(selected_by_path) <= lineage_paths
        or not {(item.collection, item.candidate_index) for item in excluded_paths}
        <= unresolved_paths
    ):
        raise BaselineError("resolution_candidate_coverage_invalid")
    if existing is not None and existing != result:
        raise BaselineError("existing_baseline_conflict")
    return existing or result


__all__ = [
    "BaselineConflictError",
    "build_or_record_baseline_conflict",
    "build_or_record_baseline_conflicts",
    "BaselineCoverage",
    "BaselineError",
    "BaselineLineage",
    "BaselineRequest",
    "BaselineResult",
    "BaselineRevision",
    "build_baseline",
    "build_baseline_from_conflict",
    "build_baseline_from_conflicts",
]
