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
    configuration: dict
    outcome: str
    failure: dict | None
    started_at: datetime
    finished_at: datetime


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
    return ExtractionRunResponse(
        id=run.id,
        source_document_id=run.source_document_id,
        source_sha256=run.source_sha256,
        configuration=run.configuration,
        outcome=run.outcome,
        failure=run.failure,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
