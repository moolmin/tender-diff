from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel

from app.domain.models import DocumentKind
from app.parsing.models import ParsingStatus


class DocumentResponse(BaseModel):
    id: UUID
    tender_id: UUID
    kind: DocumentKind
    amendment_order: int | None
    filename: str
    content_sha256: str
    published_at: date | None


class ParseRunResponse(BaseModel):
    id: UUID
    source_document_id: UUID
    source_sha256: str
    outcome: ParsingStatus
    parser: str
    configuration_fingerprint: str
    artifact_sha256: str | None
    artifact_size_bytes: int | None
    started_at: datetime
    finished_at: datetime
    failure_code: str | None


class ExtractionRunResponse(BaseModel):
    id: UUID
    source_document_id: UUID
    source_sha256: str
    document_kind: str | None
    strategy: str | None
    outcome: str
    prompt_version: str | None
    normalization_version: str | None
    requested_model: str | None
    returned_model: str | None
    started_at: datetime
    finished_at: datetime
    duration_seconds: float
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None
    reasoning_tokens: int | None
    total_tokens: int | None
    artifact_available: bool
    artifact_sha256: str | None
    artifact_size_bytes: int | None
    failure_code: str | None
    failure_stage: str | None
    failure_validation_errors: list[dict] | None


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


def document_response(document) -> DocumentResponse:
    return DocumentResponse.model_validate(document.model_dump())


def parse_run_response(run) -> ParseRunResponse:
    return ParseRunResponse(
        id=run.id,
        source_document_id=run.source_document_id,
        source_sha256=run.source_sha256,
        outcome=run.outcome,
        parser=run.metadata.parser,
        configuration_fingerprint=run.metadata.configuration_fingerprint,
        artifact_sha256=run.artifact_sha256,
        artifact_size_bytes=run.artifact_size_bytes,
        started_at=run.started_at,
        finished_at=run.finished_at,
        failure_code=run.failure_code,
    )


def extraction_run_response(run) -> ExtractionRunResponse:
    configuration = run.configuration
    provider = configuration.get("provider_metadata") or {}
    failure = run.failure or {}
    return ExtractionRunResponse(
        id=run.id,
        source_document_id=run.source_document_id,
        source_sha256=run.source_sha256,
        document_kind=configuration.get("document_kind"),
        strategy=configuration.get("strategy"),
        outcome=run.outcome,
        prompt_version=configuration.get("prompt_version"),
        normalization_version=configuration.get("normalization_version"),
        requested_model=provider.get("requested_model"),
        returned_model=provider.get("actual_model"),
        started_at=run.started_at,
        finished_at=run.finished_at,
        duration_seconds=(run.finished_at - run.started_at).total_seconds(),
        input_tokens=provider.get("input_tokens"),
        output_tokens=provider.get("output_tokens"),
        cached_input_tokens=provider.get("cached_input_tokens"),
        reasoning_tokens=provider.get("reasoning_tokens"),
        total_tokens=provider.get("total_tokens"),
        artifact_available=run.result_artifact is not None,
        artifact_sha256=configuration.get("artifact_sha256"),
        artifact_size_bytes=configuration.get("artifact_size_bytes"),
        failure_code=failure.get("code"),
        failure_stage=failure.get("stage"),
        failure_validation_errors=(failure.get("validation_errors") or [])[:20],
    )
