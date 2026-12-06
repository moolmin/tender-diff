"""Trusted-local, read-only analysis endpoint."""

import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from app.analysis.actions import ActionScope, DerivedAction, derive_actions
from app.analysis.context import AnalysisContextError, load_analysis_context
from app.analysis.contracts import AppliedRevisionEvent, CanonicalFinding, Coverage
from app.analysis.materiality import (
    aggregate_coverage,
    assemble_observations,
    build_applied_revision_events,
    build_canonical_findings,
)
from app.analysis.summaries import AnalysisSummary, build_analysis_summary
from app.api.config import DocumentAPISettings
from app.api.router import APIError
from app.api.schemas import ErrorResponse
from app.db.repositories import PersistedDataIntegrityError, TenderStateRepository
from app.db.session import get_session_factory
from app.domain.models import ReviewIssue
from app.extraction.models import AmendmentProposal
from app.reconciliation.reconstruction import DocumentCoverage

logger = logging.getLogger(__name__)


class AnalysisRequest(BaseModel):
    baseline_state_id: UUID
    target_state_id: UUID
    proposal_artifact_run_ids: tuple[UUID, ...] = Field(default=())

    @model_validator(mode="after")
    def explicit_distinct_range(self) -> "AnalysisRequest":
        if self.baseline_state_id == self.target_state_id:
            raise ValueError("Analysis snapshots must be distinct")
        if len(set(self.proposal_artifact_run_ids)) != len(self.proposal_artifact_run_ids):
            raise ValueError("Proposal artifact run identities must be unique")
        return self


class SelectedProposalResponse(BaseModel):
    identity: str
    run_id: UUID
    source_document_id: UUID
    proposal_index: int
    application_status: Literal["unknown"] = "unknown"
    review_status: Literal["unknown"] = "unknown"
    proposal: AmendmentProposal


class ProposalSelectionResponse(BaseModel):
    status: Literal["not_requested", "selected"]
    items: tuple[SelectedProposalResponse, ...] = ()


class AnalysisResponse(BaseModel):
    tender_id: UUID
    baseline_state_id: UUID
    baseline_version: int
    target_state_id: UUID
    target_version: int
    finding_scope: Literal["current", "historical"]
    applied_revision_events: tuple[AppliedRevisionEvent, ...]
    findings: tuple[CanonicalFinding, ...]
    summary: AnalysisSummary
    actions: tuple[DerivedAction, ...]
    current_issues: tuple[ReviewIssue, ...]
    current_coverage: tuple[DocumentCoverage, ...]
    historical_issue_coverage: Coverage
    historical_document_coverage: Coverage
    proposal_selection: ProposalSelectionResponse


def create_analysis_router(settings: DocumentAPISettings, *, session_factory=None) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["analysis"])

    def factory():
        return session_factory if session_factory is not None else get_session_factory()

    @router.post(
        "/tenders/{tender_id}/analysis",
        response_model=AnalysisResponse,
        responses={
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        summary="Analyze an explicit tender snapshot range",
        description=(
            "Runs deterministic analysis inside a PostgreSQL repeatable-read, read-only "
            "transaction. Proposal artifacts are included only when explicitly selected."
        ),
    )
    def analyze(tender_id: UUID, body: AnalysisRequest) -> AnalysisResponse:
        try:
            with factory()() as session:
                # This must be the first database interaction; it establishes the snapshot.
                context = load_analysis_context(
                    session,
                    tender_id=tender_id,
                    baseline_state_id=body.baseline_state_id,
                    target_state_id=body.target_state_id,
                )
                findings = build_canonical_findings(context)
                applied_revision_events = build_applied_revision_events(context)
                latest = TenderStateRepository(session).get(tender_id)
                if latest is None:
                    raise AnalysisContextError("selected_snapshot_missing")
                finding_scope = (
                    ActionScope.CURRENT
                    if latest.version == context.target.version
                    else ActionScope.HISTORICAL
                )
                observations = assemble_observations(
                    session,
                    context,
                    unresolved_artifact_ids=body.proposal_artifact_run_ids,
                )
                coverage = aggregate_coverage(observations.current_coverage)
                summary = build_analysis_summary(
                    findings,
                    coverage=coverage,
                    review_issues=observations.current_issues,
                )
                actions = derive_actions(
                    findings,
                    review_issues=observations.current_issues,
                    finding_scope=finding_scope,
                    issue_scope=ActionScope.CURRENT,
                )
                proposal_items = tuple(
                    SelectedProposalResponse(
                        identity=(f"{artifact.run_id}:{artifact.source_document_id}:{index}"),
                        run_id=artifact.run_id,
                        source_document_id=artifact.source_document_id,
                        proposal_index=index,
                        proposal=proposal,
                    )
                    for artifact in observations.selected_proposal_artifacts
                    for index, proposal in enumerate(artifact.proposals)
                )
                return AnalysisResponse(
                    tender_id=tender_id,
                    baseline_state_id=context.baseline.id,
                    baseline_version=context.baseline.version,
                    target_state_id=context.target.id,
                    target_version=context.target.version,
                    finding_scope=finding_scope,
                    applied_revision_events=applied_revision_events,
                    findings=findings,
                    summary=summary,
                    actions=actions.actions,
                    current_issues=observations.current_issues,
                    current_coverage=observations.current_coverage,
                    historical_issue_coverage=observations.historical_issue_coverage,
                    historical_document_coverage=observations.historical_document_coverage,
                    proposal_selection=ProposalSelectionResponse(
                        status=("selected" if body.proposal_artifact_run_ids else "not_requested"),
                        items=proposal_items,
                    ),
                )
        except APIError:
            raise
        except AnalysisContextError as exc:
            raise _analysis_error(str(exc)) from exc
        except SQLAlchemyError as exc:
            logger.exception("Analysis persistence read failed")
            raise APIError(503, "persistence_unavailable", "Analysis data is unavailable") from exc
        except PersistedDataIntegrityError:
            logger.exception("Persisted data integrity failure during analysis")
            raise
        except ValueError as exc:
            raise APIError(
                422, "analysis_invalid", "Analysis request could not be evaluated"
            ) from exc

    return router


def _analysis_error(reason: str) -> APIError:
    if reason == "selected_snapshot_missing":
        return APIError(404, "snapshot_not_found", "A selected snapshot does not exist")
    if reason == "selected_snapshot_tender_mismatch":
        return APIError(404, "snapshot_not_found", "A selected snapshot does not exist")
    if reason == "invalid_snapshot_range":
        return APIError(422, "invalid_snapshot_range", "The selected snapshot range is invalid")
    if reason.startswith("broken_history:"):
        return APIError(409, "broken_history", "The selected tender history is incomplete")
    if reason == "selected_unresolved_artifact_missing":
        return APIError(
            404, "proposal_artifact_not_found", "A selected proposal artifact is unavailable"
        )
    if reason == "selected_unresolved_artifact_tender_mismatch":
        return APIError(
            404, "proposal_artifact_not_found", "A selected proposal artifact is unavailable"
        )
    if reason in {
        "selected_unresolved_artifact_invalid",
        "selected_unresolved_artifact_unavailable",
    }:
        return APIError(
            409, "proposal_artifact_unavailable", "A selected proposal artifact is unavailable"
        )
    if reason == "analysis_session_transaction_already_started":
        return APIError(
            409, "analysis_transaction_invalid", "Analysis transaction could not be started"
        )
    return APIError(422, "analysis_invalid", "Analysis request could not be evaluated")
