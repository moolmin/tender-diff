"""Trusted-local endpoints for verification review and tender reconciliation."""

import json
import logging
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.router import APIError, _service_settings, _storage
from app.api.schemas import ErrorResponse
from app.db.models import (
    AmendmentAcceptanceRecord,
    AmendmentOperationEvidence,
    ReconciliationConflictRecord,
    TenderRecord,
)
from app.db.repositories import (
    AmendmentRepository,
    DocumentParseRunRepository,
    EvidenceRepository,
    ExtractionRunRepository,
    PersistedDataIntegrityError,
    PersistedVerificationExecution,
    RepositoryIntegrityError,
    ReviewDecisionRepository,
    ReviewIssueRepository,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.db.session import get_session_factory
from app.domain.models import DocumentKind, EvidenceSpan, ReviewIssue, TenderState
from app.extraction.models import AmendmentProposal
from app.extraction.service import ExtractionArtifactIntegrityError, ProcurementExtractionService
from app.parsing.service import DocumentParsingService, ParseArtifactIntegrityError
from app.reconciliation import (
    AmendmentReviewDecision,
    ApplicationBatchResult,
    ApplicationPreconditions,
    BaselineConflictInput,
    BaselineRequest,
    BaselineResult,
    BatchStatus,
    ConflictReview,
    CoverageStatus,
    DocumentCoverage,
    MetadataApproval,
    OperationResolution,
    OperationResolutionError,
    StateReference,
    apply_amendment,
    build_application_preconditions,
    build_baseline,
    build_baseline_from_conflicts,
    build_or_record_baseline_conflicts,
    resolve_amendment_operation,
    resolve_conflict,
)
from app.reconciliation.operations import load_amendment_proposal, proposal_fingerprint
from app.verification import (
    ACCEPTANCE_POLICY_VERSION,
    SOURCE_MATCH_POLICY_VERSION,
    VERIFICATION_IMPLEMENTATION_VERSION,
    HumanDecisionKind,
    VerificationInputs,
    assess_semantics,
    evaluate_acceptance_policy,
    match_evidence,
    resolve_evidence,
)
from app.verification.excerpts import SourceExcerpt, source_excerpt, table_cell_excerpt
from app.verification.models import CandidateReference, EvidenceVerification, SourceMatchStatus
from app.verification.policy import AcceptancePolicyResult, HumanReviewDecision

logger = logging.getLogger(__name__)


class VerifyRequest(BaseModel):
    inputs: VerificationInputs


class DecisionRequest(BaseModel):
    decision: HumanDecisionKind
    rationale: str = Field(min_length=1)
    decided_at: datetime
    metadata_approval: MetadataApproval | None = None

    @model_validator(mode="after")
    def timezone_aware(self):
        if self.decided_at.tzinfo is None or self.decided_at.utcoffset() is None:
            raise ValueError("Review timestamp must be timezone-aware")
        return self


class BaselineAPIRequest(BaseModel):
    request: BaselineRequest
    conflict_ids: tuple[str, ...] = ()


class ApplyRequest(BaseModel):
    expected: StateReference
    decisions: tuple[AmendmentReviewDecision, ...] = Field(min_length=1)
    preconditions: tuple[ApplicationPreconditions, ...]


class ResolveOperationRequest(BaseModel):
    prior_state: StateReference
    source_document_ids: tuple[UUID, ...] = Field(min_length=1)
    decision: AmendmentReviewDecision


class AmendmentProposalResponse(BaseModel):
    verification_execution_id: UUID
    tender_id: UUID
    source_document_id: UUID
    source_sha256: str
    verification_inputs: VerificationInputs
    proposal: AmendmentProposal
    proposal_sha256: str


class ResolveOperationResponse(OperationResolution):
    preconditions: ApplicationPreconditions | None = None


class ConflictDecisionRequest(BaseModel):
    review: ConflictReview


class BaselineConflictResponseItem(BaseModel):
    version: Literal["baseline-conflict-v1"]
    tender_id: UUID
    original_source_document_id: UUID
    request_sha256: str
    field_key: str
    inputs: tuple[BaselineConflictInput, ...]
    identity: str


class BaselineConflictResponse(BaseModel):
    status: Literal["conflict"]
    conflicts: tuple[BaselineConflictResponseItem, ...]


class InitializedBaselineResponse(BaseModel):
    status: Literal["initialized"]
    result: BaselineResult


BaselineResponse = BaselineConflictResponse | InitializedBaselineResponse


class VerificationExecutionResponse(BaseModel):
    id: UUID
    tender_id: UUID
    verification: EvidenceVerification
    policy: AcceptancePolicyResult
    record_sequence: int | None = None
    recorded_at: datetime | None = None


class VerificationHistoryCounts(BaseModel):
    total: int
    current_version: int
    earlier_version: int
    unsequenced: int
    decisions_on_other_executions: int


class VerificationResultItem(BaseModel):
    candidate: CandidateReference
    inputs: VerificationInputs
    current_state: Literal["current", "unordered", "none"]
    current_basis: Literal["recorded_order", "single_result"] | None
    current_execution: VerificationExecutionResponse | None
    reverification_eligible: bool
    reverification_reason: (
        Literal["not_verified", "earlier_policy_only", "current_policy_unordered"] | None
    )
    history: VerificationHistoryCounts


class VerificationResultVersions(BaseModel):
    verification_policy_version: str
    implementation_version: str
    acceptance_policy_version: str


class VerificationResultTotals(BaseModel):
    clues: int
    current: int
    unordered: int
    none: int
    reverification_eligible: int


class VerificationResultsResponse(BaseModel):
    extraction_run_id: UUID
    parse_run_id: UUID
    source_document_id: UUID
    document_kind: DocumentKind
    versions: VerificationResultVersions
    totals: VerificationResultTotals
    limit: int
    offset: int
    total_matching: int
    items: list[VerificationResultItem]


def _is_current_version(row: PersistedVerificationExecution) -> bool:
    return (
        row.verification.policy_version == SOURCE_MATCH_POLICY_VERSION
        and row.verification.implementation_version == VERIFICATION_IMPLEMENTATION_VERSION
        and row.policy.policy_version == ACCEPTANCE_POLICY_VERSION
    )


def _current_result(rows: tuple[PersistedVerificationExecution, ...]):
    current = tuple(row for row in rows if _is_current_version(row))
    sequenced = tuple(row for row in current if row.record_sequence is not None)
    if sequenced:
        return "current", "recorded_order", max(sequenced, key=lambda row: row.record_sequence)
    if len(current) == 1:
        return "current", "single_result", current[0]
    if len(current) > 1:
        return "unordered", None, None
    return "none", None, None


def _clue_candidates(output: dict, kind: DocumentKind):
    collections = (
        ("metadata", "requirements")
        if kind == DocumentKind.ORIGINAL
        else ("proposals", "instructions")
    )
    for collection in collections:
        candidates = output.get(collection, [])
        if not isinstance(candidates, list):
            continue
        for candidate_index, candidate in enumerate(candidates):
            evidence = candidate.get("evidence") if isinstance(candidate, dict) else None
            if isinstance(evidence, list):
                for evidence_index in range(len(evidence)):
                    yield CandidateReference(
                        collection=collection,
                        candidate_index=candidate_index,
                        evidence_index=evidence_index,
                    )


class EvidenceListResponse(BaseModel):
    evidence: list[EvidenceSpan]
    missing_ids: list[UUID]


class EvidenceExcerptItem(BaseModel):
    evidence: EvidenceSpan
    filename: str
    document_kind: DocumentKind
    amendment_order: int | None
    parse_run_id: UUID | None
    excerpt: SourceExcerpt


class EvidenceExcerptResponse(BaseModel):
    items: list[EvidenceExcerptItem]
    missing_ids: list[UUID]


class ReviewDecisionResponse(BaseModel):
    id: UUID
    tender_id: UUID
    source_document_id: UUID
    verification_execution_id: UUID
    decision: HumanReviewDecision


class EffectiveDecisionResponse(BaseModel):
    verification_execution_id: UUID
    status: Literal["none", "effective", "ambiguous"]
    decision: ReviewDecisionResponse | None


class AmendmentBlockersResponse(BaseModel):
    verification_execution_id: UUID
    status: Literal["clear", "blocked", "ambiguous"]
    blocking_decision_ids: tuple[UUID, ...] | None
    blocking_decisions: tuple[ReviewDecisionResponse, ...] | None
    reason_code: Literal["review_history_ambiguous"] | None = None


class AppliedAmendmentItem(BaseModel):
    operation_id: UUID
    decision_id: UUID
    verification_execution_id: UUID
    operation_kind: Literal["add", "update", "remove"]
    # Null for an accepted-fact update, which names the updated prior-state fact row instead.
    requirement_id: UUID | None
    accepted_fact_id: UUID | None = None
    change_id: UUID
    resulting_state: StateReference
    superseded_review_decision_ids: tuple[UUID, ...]


class AmendmentApplicationResponse(BaseModel):
    verification_execution_id: UUID
    status: Literal["not_applied", "applied", "ambiguous"]
    reason_code: Literal["application_identity_ambiguous"] | None
    applications: tuple[AppliedAmendmentItem, ...] | None


class ConflictResponseItem(BaseModel):
    id: str
    kind: str
    status: Literal["open", "resolved"]
    snapshot: dict[str, Any]


class ConflictDecisionResponse(BaseModel):
    status: Literal["recorded", "already_recorded"]


def _json_body(model: type[BaseModel]):
    async def validate(request: Request):
        content = await request.body()
        try:
            return model.model_validate_json(content, strict=True)
        except ValidationError as exc:
            errors = [{**error, "loc": ("body", *error["loc"])} for error in exc.errors()]
            raise RequestValidationError(errors, body=content) from exc

    return Depends(validate)


def _request_body_schema(model: type[BaseModel]) -> dict:
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": model.model_json_schema()}},
        }
    }


_VERIFY_BODY = _json_body(VerifyRequest)
_DECISION_BODY = _json_body(DecisionRequest)
_BASELINE_BODY = _json_body(BaselineAPIRequest)
_APPLY_BODY = _json_body(ApplyRequest)
_RESOLVE_BODY = _json_body(ResolveOperationRequest)
_CONFLICT_DECISION_BODY = _json_body(ConflictDecisionRequest)


def create_reconciliation_router(settings, *, session_factory=None, storage=None) -> APIRouter:
    router = APIRouter(
        prefix="/api/tenders/{tender_id}",
        tags=["verification and reconciliation"],
        max_body_size=settings.request_body_limit_bytes,
        responses={
            status: {"model": ErrorResponse}
            for status in (400, 403, 404, 409, 413, 415, 422, 500, 503)
        },
    )

    def factory():
        return session_factory if session_factory is not None else get_session_factory()

    def active_storage():
        return storage if storage is not None else _storage()

    @router.get("/evidence", response_model=EvidenceListResponse)
    def list_evidence(
        tender_id: UUID,
        ids: Annotated[list[UUID], Query(min_length=1, max_length=100)],
    ):
        requested_ids = tuple(dict.fromkeys(ids))
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                found = EvidenceRepository(session).list_by_ids(tender_id, requested_ids)
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Evidence retrieval failed")
            raise APIError(503, "persistence_unavailable", "Could not retrieve evidence") from exc
        by_id = {item.id: item for item in found}
        return EvidenceListResponse(
            evidence=[by_id[item_id] for item_id in requested_ids if item_id in by_id],
            missing_ids=[item_id for item_id in requested_ids if item_id not in by_id],
        )

    @router.get("/evidence/excerpts", response_model=EvidenceExcerptResponse)
    def list_evidence_excerpts(
        tender_id: UUID,
        ids: Annotated[list[UUID], Query(min_length=1, max_length=100)],
    ):
        """Show each stored quote inside its parsed page text; read-only, never re-verifies."""
        requested_ids = tuple(dict.fromkeys(ids))
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                found = EvidenceRepository(session).list_by_ids(tender_id, requested_ids)
                document_ids = {item.source_document_id for item in found}
                documents = {
                    item: SourceDocumentRepository(session).get(tender_id, item)
                    for item in document_ids
                }
                # ponytail: evidence spans do not record the parse run their offsets came from,
                # so the newest artifact is used and stale offsets fall back to exact search.
                runs = {
                    item: DocumentParseRunRepository(session).latest_with_artifact(item)
                    for item in document_ids
                }
                lineage = {}
                lineage_runs = {}
                if found:
                    rows = session.execute(
                        select(
                            AmendmentOperationEvidence.evidence_id,
                            AmendmentAcceptanceRecord.verification_execution_id,
                        )
                        .join(
                            AmendmentAcceptanceRecord,
                            (
                                AmendmentAcceptanceRecord.operation_id
                                == AmendmentOperationEvidence.operation_id
                            )
                            & (
                                AmendmentAcceptanceRecord.tender_id
                                == AmendmentOperationEvidence.tender_id
                            ),
                        )
                        .where(
                            AmendmentOperationEvidence.tender_id == tender_id,
                            AmendmentOperationEvidence.evidence_id.in_([item.id for item in found]),
                        )
                    ).all()
                    verification_repository = VerificationExecutionRepository(session)
                    executions = {}
                    for _, execution_id in rows:
                        if execution_id not in executions:
                            try:
                                executions[execution_id] = verification_repository.get(
                                    tender_id, execution_id
                                )
                            except PersistedDataIntegrityError:
                                executions[execution_id] = None
                    for evidence_id, execution_id in rows:
                        lineage.setdefault(evidence_id, []).append(executions[execution_id])
                    parse_repository = DocumentParseRunRepository(session)
                    for execution in executions.values():
                        if execution is not None and execution.verification.inputs.parse_artifact:
                            parse_run_id = execution.verification.inputs.parse_artifact.run_id
                            lineage_runs[parse_run_id] = parse_repository.get(parse_run_id)
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Evidence excerpt retrieval failed")
            raise APIError(503, "persistence_unavailable", "Could not retrieve evidence") from exc
        parser = DocumentParsingService(factory(), active_storage(), _service_settings(settings))
        parsed = {}
        for document_id, run in runs.items():
            try:
                parsed[document_id] = parser.load_artifact(run) if run else None
            except ParseArtifactIntegrityError:
                logger.warning("Parse artifact unavailable for run %s", run.id)
                parsed[document_id] = None
        by_id = {item.id: item for item in found}
        items = []
        for evidence_id in requested_ids:
            span = by_id.get(evidence_id)
            if span is None:
                continue
            document = documents[span.source_document_id]
            parsed_document = parsed[span.source_document_id]
            run = runs[span.source_document_id]
            used_run = run
            executions = lineage.get(span.id, [])
            verified_location = None
            lineage_invalid = bool(executions) and len(executions) != 1
            if len(executions) == 1:
                execution = executions[0]
                if execution is None:
                    lineage_invalid = True
                else:
                    verification = execution.verification
                    locations = verification.source_match.locations
                    if (
                        execution.tender_id == tender_id
                        and execution.verification.inputs.source_document_id
                        == span.source_document_id
                        and len(locations) == 1
                        and locations[0].location.page == span.location.page
                        and locations[0].location.page is not None
                        and locations[0].source_document_id == span.source_document_id
                    ):
                        verified_location = locations[0]
                    else:
                        lineage_invalid = True
            if lineage_invalid:
                excerpt = SourceExcerpt(status="lineage_unavailable")
                used_run = None
            elif verified_location is not None and verified_location.representation == "table_cell":
                location = verified_location
                specific = lineage_runs.get(location.parse_run_id)
                if (
                    specific is None
                    or specific.source_document_id != span.source_document_id
                    or specific.artifact_sha256 != location.parse_artifact_sha256
                ):
                    excerpt = SourceExcerpt(status="lineage_unavailable")
                    used_run = None
                else:
                    try:
                        specific_document = parser.load_artifact(specific)
                        specific_page = next(
                            p
                            for p in specific_document.pages
                            if p.page_number == span.location.page
                        )
                        cell = location.table_cell
                        excerpt = table_cell_excerpt(
                            specific_page,
                            span.quote,
                            cell.table_index,
                            cell.row_index,
                            cell.column_index,
                            cell.start_offset,
                            cell.end_offset,
                            "verification_lineage",
                        )
                        used_run = specific
                    except (ParseArtifactIntegrityError, StopIteration):
                        excerpt = SourceExcerpt(status="lineage_unavailable")
                        used_run = None
            else:
                page = (
                    next(
                        (p for p in parsed_document.pages if p.page_number == span.location.page),
                        None,
                    )
                    if parsed_document
                    else None
                )
                excerpt = (
                    SourceExcerpt(status="parse_unavailable")
                    if parsed_document is None
                    else SourceExcerpt(status="page_unavailable")
                    if page is None
                    else source_excerpt(
                        page,
                        span.quote,
                        span.location.start_offset,
                        span.location.end_offset,
                        relocate_cells=not executions,
                    )
                )
            items.append(
                EvidenceExcerptItem(
                    evidence=span,
                    filename=document.filename,
                    document_kind=document.kind,
                    amendment_order=document.amendment_order,
                    parse_run_id=(
                        used_run.id
                        if used_run and (parsed_document or used_run is not run)
                        else None
                    ),
                    excerpt=excerpt,
                )
            )
        return EvidenceExcerptResponse(
            items=items,
            missing_ids=[item_id for item_id in requested_ids if item_id not in by_id],
        )

    @router.get("/verification-executions", response_model=list[VerificationExecutionResponse])
    def list_verifications(
        tender_id: UUID,
        extraction_run_id: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                executions = VerificationExecutionRepository(session).list_for_tender(
                    tender_id,
                    extraction_run_id=extraction_run_id,
                    limit=limit,
                    offset=offset,
                )
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Verification history retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve verification history"
            ) from exc
        return executions

    @router.get("/verification-results", response_model=VerificationResultsResponse)
    def list_verification_results(
        tender_id: UUID,
        extraction_run_id: UUID,
        parse_run_id: UUID,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        current_state: Literal["current", "unordered", "none"] | None = None,
        source_match: SourceMatchStatus | None = None,
        reverification_eligible: bool | None = None,
    ):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                extraction = ExtractionRunRepository(session).get(extraction_run_id)
                if (
                    extraction is None
                    or SourceDocumentRepository(session).get(
                        tender_id, extraction.source_document_id
                    )
                    is None
                ):
                    raise APIError(404, "extraction_run_not_found", "Extraction run does not exist")
                parse = DocumentParseRunRepository(session).get(parse_run_id)
                if (
                    parse is None
                    or SourceDocumentRepository(session).get(tender_id, parse.source_document_id)
                    is None
                ):
                    raise APIError(404, "parse_run_not_found", "Parse run does not exist")
                document = SourceDocumentRepository(session).get(
                    tender_id, extraction.source_document_id
                )
                if parse.source_document_id != extraction.source_document_id:
                    raise APIError(409, "provenance_mismatch", "Runs belong to different documents")
                if (
                    extraction.outcome != "success"
                    or extraction.result_artifact is None
                    or not isinstance(extraction.configuration, dict)
                    or extraction.configuration.get("document_kind") != document.kind.value
                    or not extraction.configuration.get("artifact_sha256")
                ):
                    raise APIError(409, "provenance_mismatch", "Extraction artifact is unavailable")
                if (
                    parse.source_sha256 != extraction.source_sha256
                    or parse.outcome.value == "failed"
                    or parse.artifact_sha256 is None
                ):
                    raise APIError(409, "provenance_mismatch", "Run provenance is incomplete")
                executions = VerificationExecutionRepository(session).list_for_scope(
                    tender_id,
                    extraction.source_document_id,
                    extraction.id,
                    extraction.configuration["artifact_sha256"],
                    parse.id,
                    parse.artifact_sha256,
                )
                decision_counts = VerificationExecutionRepository(session).decision_counts(
                    tuple(item.id for item in executions)
                )
        except APIError:
            raise
        except (RepositoryIntegrityError, PersistedDataIntegrityError) as exc:
            logger.exception("Verification result scope is corrupt")
            raise APIError(409, "provenance_mismatch", "Selected run data is inconsistent") from exc
        except SQLAlchemyError as exc:
            logger.exception("Verification result retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve verification results"
            ) from exc

        storage = active_storage()
        extraction_reader = ProcurementExtractionService(
            factory(), storage, None, _service_settings(settings)
        )
        parser = DocumentParsingService(factory(), storage, _service_settings(settings))
        try:
            extraction_bytes = extraction_reader.load_artifact_bytes(extraction)
            parser.load_artifact_bytes(parse)
        except (ExtractionArtifactIntegrityError, ParseArtifactIntegrityError) as exc:
            raise APIError(409, "provenance_mismatch", "Selected artifact is unavailable") from exc
        output = json.loads(extraction_bytes)["output"]
        by_candidate: dict[tuple[str, int, int], list[PersistedVerificationExecution]] = {}
        for row in executions:
            inputs = row.verification.inputs
            by_candidate.setdefault(
                (
                    inputs.candidate.collection,
                    inputs.candidate.candidate_index,
                    inputs.candidate.evidence_index,
                ),
                [],
            ).append(row)
        items = []
        for candidate_ref in _clue_candidates(output, document.kind):
            collection = candidate_ref.collection
            candidate_index = candidate_ref.candidate_index
            evidence_index = candidate_ref.evidence_index
            assert evidence_index is not None
            inputs = VerificationInputs(
                extraction_run_id=extraction.id,
                extraction_artifact_sha256=extraction.configuration["artifact_sha256"],
                document_kind=document.kind.value,
                candidate=candidate_ref,
                source_document_id=document.id,
                source_sha256=document.content_sha256,
                parse_artifact={"run_id": parse.id, "artifact_sha256": parse.artifact_sha256},
            )
            history = tuple(by_candidate.get((collection, candidate_index, evidence_index), ()))
            state, basis, selected = _current_result(history)
            eligible = state in {"none", "unordered"}
            reason = (
                "not_verified"
                if not history
                else "earlier_policy_only"
                if state == "none"
                else "current_policy_unordered"
                if state == "unordered"
                else None
            )
            matching = source_match is None or (
                selected is not None and selected.verification.source_match.status == source_match
            )
            matching = matching and (current_state is None or current_state == state)
            matching = matching and (
                reverification_eligible is None or reverification_eligible == eligible
            )
            item = VerificationResultItem(
                candidate=candidate_ref,
                inputs=inputs,
                current_state=state,
                current_basis=basis,
                current_execution=(
                    VerificationExecutionResponse(
                        id=selected.id,
                        tender_id=selected.tender_id,
                        verification=selected.verification,
                        policy=selected.policy,
                        record_sequence=selected.record_sequence,
                        recorded_at=selected.recorded_at,
                    )
                    if selected
                    else None
                ),
                reverification_eligible=eligible,
                reverification_reason=reason,
                history=VerificationHistoryCounts(
                    total=len(history),
                    current_version=sum(_is_current_version(row) for row in history),
                    earlier_version=sum(not _is_current_version(row) for row in history),
                    unsequenced=sum(row.record_sequence is None for row in history),
                    decisions_on_other_executions=sum(
                        decision_counts.get(row.id, 0)
                        for row in history
                        if selected is None or row.id != selected.id
                    ),
                ),
            )
            items.append((item, matching))
        totals = {
            "clues": len(items),
            "current": sum(item.current_state == "current" for item, _ in items),
            "unordered": sum(item.current_state == "unordered" for item, _ in items),
            "none": sum(item.current_state == "none" for item, _ in items),
            "reverification_eligible": sum(item.reverification_eligible for item, _ in items),
        }
        matched = [item for item, include in items if include]
        return VerificationResultsResponse(
            extraction_run_id=extraction.id,
            parse_run_id=parse.id,
            source_document_id=document.id,
            document_kind=document.kind,
            versions=VerificationResultVersions(
                verification_policy_version=SOURCE_MATCH_POLICY_VERSION,
                implementation_version=VERIFICATION_IMPLEMENTATION_VERSION,
                acceptance_policy_version=ACCEPTANCE_POLICY_VERSION,
            ),
            totals=VerificationResultTotals(**totals),
            limit=limit,
            offset=offset,
            total_matching=len(matched),
            items=matched[offset : offset + limit],
        )

    @router.post(
        "/verification-executions",
        status_code=201,
        response_model=VerificationExecutionResponse,
        openapi_extra=_request_body_schema(VerifyRequest),
    )
    def verify(tender_id: UUID, request: VerifyRequest = _VERIFY_BODY):
        inputs = request.inputs
        storage = active_storage()
        extraction = ProcurementExtractionService(
            factory(), storage, None, _service_settings(settings)
        )
        parser = DocumentParsingService(factory(), storage, _service_settings(settings))
        try:
            resolved = resolve_evidence(
                inputs,
                session_factory=factory(),
                extraction_reader=extraction,
                parsing_reader=parser,
                storage=storage,
            )
        except SQLAlchemyError as exc:
            logger.exception("Verification input lookup failed")
            raise APIError(
                503, "persistence_unavailable", "Could not resolve verification inputs"
            ) from exc
        matched = match_evidence(resolved)
        verification = EvidenceVerification(
            policy_version=SOURCE_MATCH_POLICY_VERSION,
            implementation_version=VERIFICATION_IMPLEMENTATION_VERSION,
            inputs=inputs,
            resolution=resolved.resolution,
            source_match=matched,
            semantic=assess_semantics(resolved, matched),
        )
        policy = evaluate_acceptance_policy(resolved, verification)
        execution = PersistedVerificationExecution(uuid4(), tender_id, verification, policy)
        try:
            with factory()() as session, session.begin():
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                execution = VerificationExecutionRepository(session).add(execution)
        except APIError:
            raise
        except PersistedDataIntegrityError:
            logger.exception("Persisted verification data integrity failure")
            raise
        except RepositoryIntegrityError as exc:
            raise APIError(
                409, "provenance_mismatch", "Verification provenance is invalid"
            ) from exc
        except SQLAlchemyError as exc:
            logger.exception("Verification persistence failed")
            raise APIError(503, "persistence_unavailable", "Could not store verification") from exc
        return execution

    @router.get(
        "/verification-executions/{execution_id}", response_model=VerificationExecutionResponse
    )
    def get_verification(tender_id: UUID, execution_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                execution = VerificationExecutionRepository(session).get(tender_id, execution_id)
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Verification retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve verification"
            ) from exc
        if execution is None:
            raise APIError(404, "verification_not_found", "Verification execution does not exist")
        return execution

    @router.get(
        "/verification-executions/{execution_id}/amendment-proposal",
        response_model=AmendmentProposalResponse,
    )
    def get_amendment_proposal(tender_id: UUID, execution_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                execution = VerificationExecutionRepository(session).get(tender_id, execution_id)
                if execution is None:
                    raise APIError(
                        404, "verification_not_found", "Verification execution does not exist"
                    )
                inputs = execution.verification.inputs
                if (
                    inputs.document_kind != DocumentKind.AMENDMENT
                    or inputs.candidate.collection != "proposals"
                ):
                    raise APIError(
                        409,
                        "amendment_proposal_required",
                        "Verification execution is not an amendment proposal",
                    )
                source = SourceDocumentRepository(session).get(tender_id, inputs.source_document_id)
                if (
                    source is None
                    or source.kind != DocumentKind.AMENDMENT
                    or source.content_sha256 != inputs.source_sha256
                ):
                    raise APIError(
                        409,
                        "amendment_proposal_unavailable",
                        "Amendment proposal provenance is unavailable",
                    )
                proposal = load_amendment_proposal(session, source, inputs)
                return AmendmentProposalResponse(
                    verification_execution_id=execution.id,
                    tender_id=tender_id,
                    source_document_id=source.id,
                    source_sha256=source.content_sha256,
                    verification_inputs=inputs,
                    proposal=proposal,
                    proposal_sha256=proposal_fingerprint(proposal),
                )
        except APIError:
            raise
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except OperationResolutionError as exc:
            raise APIError(
                409,
                "amendment_proposal_unavailable",
                "Amendment proposal provenance is unavailable",
            ) from exc
        except SQLAlchemyError as exc:
            logger.exception("Amendment proposal retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve amendment proposal"
            ) from exc

    @router.get(
        "/verification-executions/{execution_id}/amendment-application",
        response_model=AmendmentApplicationResponse,
    )
    def get_amendment_application(tender_id: UUID, execution_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                execution = VerificationExecutionRepository(session).get(tender_id, execution_id)
                if execution is None:
                    raise APIError(
                        404, "verification_not_found", "Verification execution does not exist"
                    )
                inputs = execution.verification.inputs
                if (
                    inputs.document_kind != DocumentKind.AMENDMENT
                    or inputs.candidate.collection != "proposals"
                ):
                    raise APIError(
                        409,
                        "amendment_proposal_required",
                        "Verification execution is not an amendment proposal",
                    )
                source = SourceDocumentRepository(session).get(tender_id, inputs.source_document_id)
                if (
                    source is None
                    or source.kind != DocumentKind.AMENDMENT
                    or source.content_sha256 != inputs.source_sha256
                ):
                    raise APIError(
                        409,
                        "amendment_proposal_unavailable",
                        "Amendment proposal provenance is unavailable",
                    )
                try:
                    load_amendment_proposal(session, source, inputs)
                except OperationResolutionError as exc:
                    raise APIError(
                        409,
                        "amendment_proposal_unavailable",
                        "Amendment proposal provenance is unavailable",
                    ) from exc
                lookup = AmendmentRepository(session).proposal_applications(tender_id, inputs)
                if lookup.status == "ambiguous":
                    return AmendmentApplicationResponse(
                        verification_execution_id=execution.id,
                        status="ambiguous",
                        reason_code="application_identity_ambiguous",
                        applications=None,
                    )
                return AmendmentApplicationResponse(
                    verification_execution_id=execution.id,
                    status=lookup.status,
                    reason_code=None,
                    applications=tuple(
                        AppliedAmendmentItem(
                            operation_id=item.change.operation_id,
                            decision_id=item.decision.id,
                            verification_execution_id=item.decision.verification_execution_id,
                            operation_kind=item.change.kind,
                            requirement_id=item.change.requirement_id,
                            accepted_fact_id=item.change.accepted_fact_id,
                            change_id=item.change.id,
                            resulting_state=StateReference(
                                id=item.state_id,
                                version=item.state_version,
                                as_of_order=item.state_as_of_order,
                            ),
                            superseded_review_decision_ids=(
                                item.decision.supersedes_review_decision_ids
                            ),
                        )
                        for item in lookup.applications
                    ),
                )
        except APIError:
            raise
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except SQLAlchemyError as exc:
            logger.exception("Amendment application retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve amendment application"
            ) from exc

    @router.get(
        "/verification-executions/{execution_id}/amendment-blockers",
        response_model=AmendmentBlockersResponse,
    )
    def get_amendment_blockers(tender_id: UUID, execution_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                execution = VerificationExecutionRepository(session).get(tender_id, execution_id)
                if execution is None:
                    raise APIError(
                        404, "verification_not_found", "Verification execution does not exist"
                    )
                inputs = execution.verification.inputs
                if (
                    inputs.document_kind != DocumentKind.AMENDMENT
                    or inputs.candidate.collection != "proposals"
                ):
                    raise APIError(
                        409,
                        "amendment_proposal_required",
                        "Verification execution is not an amendment proposal",
                    )
                decisions = ReviewDecisionRepository(session)
                try:
                    blocker_ids = decisions.effective_amendment_blockers(tender_id, inputs)
                except PersistedDataIntegrityError:
                    raise
                except RepositoryIntegrityError:
                    return AmendmentBlockersResponse(
                        verification_execution_id=execution_id,
                        status="ambiguous",
                        blocking_decision_ids=None,
                        blocking_decisions=None,
                        reason_code="review_history_ambiguous",
                    )
                hydrated = tuple(decisions.get(tender_id, item) for item in blocker_ids)
                if any(item is None for item in hydrated):
                    raise PersistedDataIntegrityError("Blocking review decision is missing")
                return AmendmentBlockersResponse(
                    verification_execution_id=execution.id,
                    status="blocked" if blocker_ids else "clear",
                    blocking_decision_ids=blocker_ids,
                    blocking_decisions=tuple(
                        ReviewDecisionResponse(
                            id=item.id,
                            tender_id=item.tender_id,
                            source_document_id=item.source_document_id,
                            verification_execution_id=item.verification_execution_id,
                            decision=item.decision,
                        )
                        for item in hydrated
                    ),
                )
        except APIError:
            raise
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except SQLAlchemyError as exc:
            logger.exception("Amendment blocker retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve amendment blockers"
            ) from exc

    @router.get(
        "/verification-executions/{execution_id}/effective-decision",
        response_model=EffectiveDecisionResponse,
    )
    def get_effective_decision(tender_id: UUID, execution_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                execution = VerificationExecutionRepository(session).get(tender_id, execution_id)
                if execution is None:
                    raise APIError(
                        404, "verification_not_found", "Verification execution does not exist"
                    )
                status, item = ReviewDecisionRepository(session).effective_decision(
                    tender_id, execution_id
                )
                return EffectiveDecisionResponse(
                    verification_execution_id=execution_id,
                    status=status,
                    decision=(
                        ReviewDecisionResponse(
                            id=item.id,
                            tender_id=item.tender_id,
                            source_document_id=item.source_document_id,
                            verification_execution_id=item.verification_execution_id,
                            decision=item.decision,
                        )
                        if item
                        else None
                    ),
                )
        except APIError:
            raise
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except SQLAlchemyError as exc:
            logger.exception("Effective review decision retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve effective review decision"
            ) from exc

    @router.post(
        "/verification-executions/{execution_id}/decisions",
        status_code=201,
        response_model=ReviewDecisionResponse,
        openapi_extra=_request_body_schema(DecisionRequest),
    )
    def record_decision(
        tender_id: UUID,
        execution_id: UUID,
        request: DecisionRequest = _DECISION_BODY,
    ):
        try:
            with factory()() as session, session.begin():
                execution = VerificationExecutionRepository(session).get(tender_id, execution_id)
                if execution is None:
                    raise APIError(
                        404, "verification_not_found", "Verification execution does not exist"
                    )
                decision = HumanReviewDecision(
                    decision=request.decision,
                    rationale=request.rationale,
                    decided_at=request.decided_at,
                    policy=execution.policy,
                    verification=execution.verification,
                    metadata_approval=request.metadata_approval,
                )
                decision_id = ReviewDecisionRepository(session).append(
                    tender_id, execution_id, decision
                )
                result = ReviewDecisionRepository(session).get(tender_id, decision_id)
        except APIError:
            raise
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except ValueError as exc:
            raise APIError(
                409, "decision_not_allowed", "Decision does not satisfy review policy"
            ) from exc
        except SQLAlchemyError as exc:
            logger.exception("Review decision persistence failed")
            raise APIError(
                503, "persistence_unavailable", "Could not store review decision"
            ) from exc
        return result

    @router.get(
        "/verification-executions/{execution_id}/decisions",
        response_model=list[ReviewDecisionResponse],
    )
    def decision_history(tender_id: UUID, execution_id: UUID):
        try:
            with factory()() as session:
                if VerificationExecutionRepository(session).get(tender_id, execution_id) is None:
                    raise APIError(
                        404, "verification_not_found", "Verification execution does not exist"
                    )
                return ReviewDecisionRepository(session).history(tender_id, execution_id)
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Review decision history retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve review history"
            ) from exc

    @router.post(
        "/baseline",
        status_code=201,
        responses={201: {"model": BaselineResponse}},
        openapi_extra=_request_body_schema(BaselineAPIRequest),
    )
    def initialize_baseline(tender_id: UUID, body: BaselineAPIRequest = _BASELINE_BODY):
        request = body.request
        if request.tender_id != tender_id:
            raise APIError(422, "tender_mismatch", "Baseline tender does not match route")
        try:
            if not body.conflict_ids:
                with factory()() as session:
                    # This service owns the tender lock and transaction while recording conflicts.
                    conflicts = build_or_record_baseline_conflicts(session, request=request)
                    if isinstance(conflicts, tuple):
                        return {
                            "status": "conflict",
                            "conflicts": [
                                case.model_dump(mode="json") | {"identity": case.identity}
                                for case in conflicts
                            ],
                        }
            with factory()() as session, session.begin():
                if (
                    session.scalar(
                        select(TenderRecord.id)
                        .where(TenderRecord.id == tender_id)
                        .with_for_update()
                    )
                    is None
                ):
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                result = (
                    build_baseline_from_conflicts(session, request, conflict_ids=body.conflict_ids)
                    if body.conflict_ids
                    else build_baseline(session, request)
                )
                evidence = EvidenceRepository(session)
                for item in result.evidence:
                    if not evidence.list_by_ids(tender_id, (item.id,)):
                        evidence.add(item)
                TenderStateRepository(session).append(
                    result.state,
                    result.revision_ids,
                    result.revision_sources,
                    revision_metadata=result.revision_metadata,
                )
            return {"status": "initialized", "result": result}
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except ValueError as exc:
            logger.info("Baseline rejected: %s", type(exc).__name__)
            raise APIError(
                409, "baseline_unavailable", "Baseline references are invalid or unresolved"
            ) from exc
        except SQLAlchemyError as exc:
            logger.exception("Baseline persistence failed")
            raise APIError(503, "persistence_unavailable", "Could not initialize baseline") from exc

    @router.post(
        "/amendments/apply",
        responses={
            200: {"model": ApplicationBatchResult},
            409: {"model": ApplicationBatchResult | ErrorResponse},
        },
        openapi_extra=_request_body_schema(ApplyRequest),
    )
    def apply(tender_id: UUID, body: ApplyRequest = _APPLY_BODY):
        try:
            with factory()() as session:
                result = apply_amendment(
                    session,
                    tender_id=tender_id,
                    expected=body.expected,
                    decisions=body.decisions,
                    preconditions=body.preconditions,
                )
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except ValueError as exc:
            raise APIError(
                409, "amendment_unresolved", "Amendment references are unresolved"
            ) from exc
        except SQLAlchemyError as exc:
            logger.exception("Amendment application failed")
            raise APIError(503, "persistence_unavailable", "Could not apply amendment") from exc
        status = 200 if result.status in {BatchStatus.APPLIED, BatchStatus.ALREADY_APPLIED} else 409
        return _json_result(result, status)

    @router.post(
        "/amendments/resolve",
        response_model=ResolveOperationResponse,
        openapi_extra=_request_body_schema(ResolveOperationRequest),
    )
    def resolve_operation(tender_id: UUID, body: ResolveOperationRequest = _RESOLVE_BODY):
        try:
            with factory()() as session:
                state = TenderStateRepository(session).get(tender_id, body.prior_state.version)
                if (
                    state is None
                    or StateReference(
                        id=state.id, version=state.version, as_of_order=state.as_of_order
                    )
                    != body.prior_state
                ):
                    raise APIError(409, "stale_state", "The selected prior state is unavailable")
                repository = SourceDocumentRepository(session)
                sources = tuple(
                    source
                    for source_id in body.source_document_ids
                    if (source := repository.get(tender_id, source_id)) is not None
                )
                if len(sources) != len(body.source_document_ids):
                    raise APIError(404, "source_not_found", "A selected source does not exist")
                resolution = resolve_amendment_operation(
                    session,
                    decision=body.decision,
                    prior_state=state,
                    sources=sources,
                )
                preconditions = (
                    build_application_preconditions(session, state, resolution.accepted)
                    if resolution.accepted is not None
                    else None
                )
                return ResolveOperationResponse.model_validate(
                    resolution.model_dump(mode="python") | {"preconditions": preconditions}
                )
        except APIError:
            raise
        except OperationResolutionError as exc:
            raise APIError(409, "amendment_unresolved", "Amendment review is unresolved") from exc
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except ValueError as exc:
            raise APIError(409, "amendment_unresolved", "Amendment review is invalid") from exc
        except SQLAlchemyError as exc:
            logger.exception("Amendment resolution failed")
            raise APIError(503, "persistence_unavailable", "Could not resolve amendment") from exc

    @router.get("/state", response_model=TenderState)
    def current_state(tender_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                state = TenderStateRepository(session).get(tender_id)
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Tender state retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve tender state"
            ) from exc
        if state is None:
            raise APIError(404, "baseline_missing", "Tender has no initialized baseline")
        return state

    @router.get("/history", response_model=list[TenderState])
    def state_history(tender_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                repository = TenderStateRepository(session)
                current = repository.get(tender_id)
                if current is None:
                    return []
                history = [
                    repository.get(tender_id, version) for version in range(1, current.version + 1)
                ]
                if any(state is None for state in history):
                    raise APIError(503, "history_invalid", "Tender history is incomplete")
                return history
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Tender history retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve tender history"
            ) from exc

    @router.get("/conflicts", response_model=list[ConflictResponseItem])
    def conflicts(tender_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                rows = session.scalars(
                    select(ReconciliationConflictRecord)
                    .where(ReconciliationConflictRecord.tender_id == tender_id)
                    .order_by(ReconciliationConflictRecord.id)
                )
                return tuple(
                    {
                        "id": row.id,
                        "kind": row.kind,
                        "status": row.status,
                        "snapshot": row.snapshot,
                    }
                    for row in rows
                )
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Conflict retrieval failed")
            raise APIError(503, "persistence_unavailable", "Could not retrieve conflicts") from exc

    @router.post(
        "/conflicts/{conflict_id}/decisions",
        response_model=ConflictDecisionResponse,
        openapi_extra=_request_body_schema(ConflictDecisionRequest),
    )
    def decide_conflict(
        tender_id: UUID,
        conflict_id: str,
        body: ConflictDecisionRequest = _CONFLICT_DECISION_BODY,
    ):
        if body.review.conflict_id != conflict_id:
            raise APIError(
                422, "conflict_mismatch", "Conflict decision must identify the route conflict"
            )
        try:
            with factory()() as session:
                outcome = resolve_conflict(session, tender_id=tender_id, review=body.review)
            return {"status": outcome}
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure")
            raise
        except ValueError as exc:
            raise APIError(
                409, "conflict_unresolved", "Conflict decision is stale or invalid"
            ) from exc
        except SQLAlchemyError as exc:
            logger.exception("Conflict decision persistence failed")
            raise APIError(
                503, "persistence_unavailable", "Could not store conflict decision"
            ) from exc

    @router.get("/issues", response_model=list[ReviewIssue])
    def unresolved_issues(tender_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                return ReviewIssueRepository(session).list_unresolved(tender_id)
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Review issue retrieval failed")
            raise APIError(
                503, "persistence_unavailable", "Could not retrieve review issues"
            ) from exc

    @router.get("/coverage", response_model=list[DocumentCoverage])
    def coverage(tender_id: UUID):
        try:
            with factory()() as session:
                if TenderRepository(session).get(tender_id) is None:
                    raise APIError(404, "tender_not_found", "Tender does not exist")
                repository = SourceDocumentRepository(session)
                sources = []
                while True:
                    page = repository.list_for_tender(tender_id, limit=100, offset=len(sources))
                    sources.extend(page)
                    if len(page) < 100:
                        break
        except APIError:
            raise
        except SQLAlchemyError as exc:
            logger.exception("Coverage retrieval failed")
            raise APIError(503, "persistence_unavailable", "Could not retrieve coverage") from exc
        # Registration alone cannot prove coverage without an explicit processing selection.
        return tuple(
            DocumentCoverage(
                source_document_id=source.id,
                status=CoverageStatus.UNKNOWN,
                reason="explicit_processing_selection_required",
            )
            for source in sources
        )

    return router


def _json_result(result, status: int):
    from fastapi.responses import JSONResponse

    return JSONResponse(result.model_dump(mode="json"), status_code=status)
