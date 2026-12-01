"""Construct an evidence-backed original tender state from exact persisted decisions."""

import hashlib
import json
from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator
from sqlalchemy.orm import Session

from app.db.repositories import (
    ExtractionRunRepository,
    ReviewDecisionRepository,
    SourceDocumentRepository,
    VerificationExecutionRepository,
)
from app.domain.models import (
    AcceptedFact,
    DocumentKind,
    DomainModel,
    EvidenceSpan,
    Requirement,
    TenderState,
    TextValue,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import CandidateStatus, OriginalDocumentExtraction
from app.extraction.normalization import NORMALIZATION_VERSION, NormalizationStatus
from app.reconciliation.models import OriginalCandidateAcceptance
from app.verification.models import CandidateReference, SourceMatchStatus
from app.verification.policy import AcceptancePolicyStatus, HumanDecisionKind


class BaselineError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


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


class BaselineResult(DomainModel):
    schema_version: str = Field(default="1", pattern=r"^1$")
    request: BaselineRequest
    state: TenderState
    evidence: tuple[EvidenceSpan, ...]
    revisions: tuple[BaselineRevision, ...]
    lineage: tuple[BaselineLineage, ...]
    coverage: BaselineCoverage
    unresolved_candidates: tuple[CandidateReference, ...]

    @property
    def revision_ids(self) -> dict[UUID, UUID]:
        return {item.requirement_id: item.revision_id for item in self.revisions}

    @property
    def revision_sources(self) -> dict[UUID, UUID]:
        return {item.requirement_id: item.source_document_id for item in self.revisions}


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
    values: dict[tuple[str, str], str] = {}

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
        decision = ReviewDecisionRepository(session).get(request.tender_id, accepted.decision_id)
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
        location = verification.source_match.locations[0]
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
            if (
                normalized["candidate"] != candidate.model_dump(mode="json")
                or normalized["value"]["status"] != NormalizationStatus.NORMALIZED.value
            ):
                raise ValueError
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise BaselineError("normalization_mismatch") from exc
        field = (path.collection, candidate.name)
        previous = values.setdefault(field, candidate.extracted_value)
        if previous != candidate.extracted_value:
            raise BaselineError("accepted_value_conflict")
        identity = (
            str(request.tender_id),
            str(source.id),
            source.content_sha256,
            str(run.id),
            request.extraction_artifact_sha256,
            path.collection,
            path.candidate_index,
            path.evidence_index,
            location.location.model_dump(mode="json"),
            clue.quote,
        )
        evidence_id = _identity("evidence", *identity)
        domain_id = _identity(path.collection, *identity)
        evidence.append(
            EvidenceSpan(
                id=evidence_id,
                tender_id=request.tender_id,
                source_document_id=source.id,
                quote=clue.quote,
                location=location.location,
            )
        )
        if path.collection == "requirements":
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
        accepted_facts=tuple(facts),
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


__all__ = [
    "BaselineCoverage",
    "BaselineError",
    "BaselineLineage",
    "BaselineRequest",
    "BaselineResult",
    "BaselineRevision",
    "build_baseline",
]
