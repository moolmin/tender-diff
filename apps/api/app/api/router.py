import logging
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.config import DocumentAPISettings
from app.api.schemas import (
    DocumentResponse,
    ErrorResponse,
    ExtractionRunResponse,
    ParseRunResponse,
    document_response,
    extraction_run_response,
    parse_run_response,
)
from app.db.repositories import (
    DocumentParseRunRepository,
    ExtractionRunRepository,
    SourceDocumentRepository,
    TenderRepository,
)
from app.db.session import get_session_factory
from app.documents.config import DocumentStorageSettings
from app.documents.ingestion import (
    DocumentIngestionService,
    DocumentIngestionStorageError,
    DocumentPersistenceError,
    InvalidDocumentMetadataError,
    LogicalDocumentConflictError,
    TenderNotFoundError,
)
from app.documents.storage import (
    BlobIntegrityError,
    BlobNotFoundError,
    BlobSizeLimitError,
    BlobStorageError,
)
from app.documents.validation import (
    DocumentSizeLimitError,
    DocumentValidationError,
    UnsupportedDocumentTypeError,
)
from app.domain.models import DocumentKind
from app.extraction.provider import (
    ExtractionConfigurationError,
    LLMSettings,
    OpenAIExtractionProvider,
)
from app.extraction.service import (
    ExtractionArtifactIntegrityError,
    ExtractionServiceError,
    ProcurementExtractionService,
)
from app.parsing.models import ParsedDocument
from app.parsing.service import (
    DocumentParsingService,
    ParseArtifactIntegrityError,
    SourceDocumentNotFoundError,
)
from app.reconciliation.ordering import AmendmentOrderError, confirm_amendment_order

logger = logging.getLogger(__name__)


class AmendmentOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    amendment_order: int = Field(ge=1)


async def _strict_json_body(request: Request) -> AmendmentOrderRequest:
    content = await request.body()
    try:
        return AmendmentOrderRequest.model_validate_json(content, strict=True)
    except ValidationError as exc:
        errors = [{**error, "loc": ("body", *error["loc"])} for error in exc.errors()]
        raise RequestValidationError(errors, body=content) from exc


_AMENDMENT_ORDER_BODY = Depends(_strict_json_body)


def _service_settings(api_settings: DocumentAPISettings) -> DocumentStorageSettings:
    return DocumentStorageSettings(
        max_artifact_size_bytes=api_settings.artifact_limit_bytes,
    )


def _run_response(run) -> ParseRunResponse:
    return parse_run_response(run)


def create_document_router(
    settings: DocumentAPISettings, *, session_factory=None, storage=None, extraction_provider=None
) -> APIRouter:
    def factory():
        return session_factory if session_factory is not None else get_session_factory()

    blob_storage = storage

    def active_storage():
        return blob_storage if blob_storage is not None else _storage()

    router = APIRouter(
        prefix="/api", tags=["documents"], max_body_size=settings.request_body_limit_bytes
    )

    @router.post(
        "/tenders/{tender_id}/documents",
        status_code=201,
        response_model=DocumentResponse,
        responses={
            200: {"model": DocumentResponse},
            400: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            413: {"model": ErrorResponse},
            415: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        max_body_size=settings.upload_body_limit_bytes,
        form_limits={"max_files": 1, "max_fields": 3, "max_part_size": 4096},
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "multipart/form-data": {
                        "schema": {
                            "type": "object",
                            "required": ["file", "kind"],
                            "properties": {
                                "file": {"type": "string", "format": "binary"},
                                "kind": {"type": "string", "enum": ["original", "amendment"]},
                                "amendment_order": {"type": "integer", "minimum": 1},
                                "published_at": {"type": "string", "format": "date"},
                            },
                        },
                    }
                },
            }
        },
        summary="Upload a validated source PDF",
        description=(
            "Upload does not start parsing. Matching content and logical metadata are "
            "idempotently reused (200); new documents return 201."
        ),
    )
    async def upload_document(tender_id: UUID, request: Request) -> Response:
        try:
            if (
                request.headers.get("content-type", "").split(";", 1)[0].lower()
                != "multipart/form-data"
            ):
                return _error(415, "unsupported_media_type", "Upload requires multipart/form-data")
            async with request.form(max_files=1, max_fields=3, max_part_size=4096) as form:
                entries = list(form.multi_items())
                keys = [key for key, _ in entries]
                if sorted(keys) != sorted(set(keys)) or set(keys) - {
                    "file",
                    "kind",
                    "amendment_order",
                    "published_at",
                }:
                    return _error(
                        400,
                        "invalid_multipart_fields",
                        "Multipart fields are duplicate or unsupported",
                    )
                file_items = [value for key, value in entries if key == "file"]
                if len(file_items) != 1 or not isinstance(file_items[0], UploadFile):
                    return _error(400, "invalid_file_count", "Exactly one PDF file is required")
                upload = file_items[0]
                try:
                    kind = DocumentKind(form.get("kind"))
                    order_value = form.get("amendment_order")
                    amendment_order = int(order_value) if order_value is not None else None
                    published_value = form.get("published_at")
                    published_at = date.fromisoformat(published_value) if published_value else None
                except (ValueError, TypeError):
                    return _error(422, "invalid_document_metadata", "Document metadata is invalid")
                if not upload.filename:
                    return _error(422, "invalid_filename", "A filename is required")
                result = await run_in_threadpool(
                    _ingest,
                    tender_id,
                    upload.file,
                    upload.filename,
                    upload.content_type,
                    kind,
                    amendment_order,
                    published_at,
                    session_factory,
                    blob_storage,
                )
                response = document_response(result.document)
                return Response(
                    response.model_dump_json(),
                    status_code=201 if result.created else 200,
                    media_type="application/json",
                )
        except StarletteHTTPException as exc:
            if exc.status_code == 413:
                return _error(413, "request_too_large", "Request body exceeds the configured limit")
            return _error(400, "invalid_multipart", "Multipart request is invalid")
        except APIError as exc:
            return _error(exc.status, exc.code, exc.message)
        except TenderNotFoundError:
            return _error(404, "tender_not_found", "Tender does not exist")
        except LogicalDocumentConflictError:
            return _error(
                409, "document_conflict", "Document conflicts with existing tender content"
            )
        except InvalidDocumentMetadataError:
            return _error(422, "invalid_document_metadata", "Document metadata is invalid")
        except DocumentIngestionStorageError:
            logger.exception("Document storage failed")
            return _error(500, "storage_failure", "Could not store validated document")
        except DocumentPersistenceError:
            logger.exception("Document persistence failed")
            return _error(503, "persistence_unavailable", "Could not register document")
        except DocumentSizeLimitError:
            return _error(413, "file_too_large", "PDF exceeds the configured file limit")
        except UnsupportedDocumentTypeError:
            return _error(415, "unsupported_file_type", "Only PDF documents are supported")
        except DocumentValidationError:
            return _error(422, "invalid_pdf", "PDF or document metadata is invalid")
        except SQLAlchemyError:
            logger.exception("Document registration failed")
            return _error(503, "persistence_unavailable", "Could not register document")
        except Exception:
            logger.exception("Unexpected document ingestion failure")
            return _error(500, "internal_error", "Document upload failed")

    @router.get(
        "/tenders/{tender_id}/documents",
        response_model=list[DocumentResponse],
        responses={404: {"model": ErrorResponse}},
    )
    def list_documents(
        tender_id: UUID,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[DocumentResponse]:
        with factory()() as session:
            if TenderRepository(session).get(tender_id) is None:
                raise APIError(404, "tender_not_found", "Tender does not exist")
            return [
                document_response(item)
                for item in SourceDocumentRepository(session).list_for_tender(
                    tender_id, limit=limit, offset=offset
                )
            ]

    @router.put(
        "/tenders/{tender_id}/documents/{document_id}/amendment-order",
        response_model=DocumentResponse,
        responses={
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {"schema": AmendmentOrderRequest.model_json_schema()}
                },
            }
        },
        summary="Confirm an amendment order",
    )
    def set_amendment_order(
        tender_id: UUID,
        document_id: UUID,
        body: AmendmentOrderRequest = _AMENDMENT_ORDER_BODY,
    ) -> DocumentResponse:
        try:
            with factory()() as session:
                document = confirm_amendment_order(
                    session,
                    tender_id=tender_id,
                    document_id=document_id,
                    amendment_order=body.amendment_order,
                )
            return document_response(document)
        except AmendmentOrderError as exc:
            status = 404 if exc.code.endswith("not_found") else 409
            messages = {
                "tender_not_found": "Tender does not exist",
                "document_not_found": "Document does not exist",
                "document_not_amendment": "Document is not an amendment",
                "amendment_order_already_confirmed": "Amendment order is already confirmed",
                "amendment_order_precedes_applied_history": (
                    "Amendment order precedes applied history"
                ),
                "amendment_order_taken": "Amendment order is already assigned",
            }
            raise APIError(status, exc.code, messages[exc.code]) from exc
        except SQLAlchemyError as exc:
            logger.exception("Amendment order persistence failed")
            raise APIError(
                503, "persistence_unavailable", "Could not confirm amendment order"
            ) from exc

    @router.get(
        "/documents/{document_id}",
        response_model=DocumentResponse,
        responses={404: {"model": ErrorResponse}},
    )
    def get_document(document_id: UUID) -> DocumentResponse:
        with factory()() as session:
            document = SourceDocumentRepository(session).get_by_id(document_id)
        if document is None:
            raise APIError(404, "document_not_found", "Document does not exist")
        return document_response(document)

    @router.get(
        "/documents/{document_id}/content",
        response_class=Response,
        responses={
            200: {
                "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}
            },
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        summary="Read verified source PDF bytes",
    )
    def get_document_content(document_id: UUID) -> Response:
        try:
            with factory()() as session:
                document = SourceDocumentRepository(session).get_by_id(document_id)
        except SQLAlchemyError as exc:
            logger.exception("Source document lookup failed")
            raise APIError(503, "persistence_unavailable", "Could not read document") from exc
        if document is None:
            raise APIError(404, "document_not_found", "Document does not exist")
        try:
            content = active_storage().read_verified(
                document.content_sha256,
                max_bytes=DocumentStorageSettings().max_file_size_bytes,
            )
        except BlobNotFoundError as exc:
            raise APIError(
                409, "source_unavailable", "Source document content is unavailable"
            ) from exc
        except (BlobIntegrityError, BlobSizeLimitError) as exc:
            logger.warning("Source document integrity verification failed for %s", document_id)
            raise APIError(
                409,
                "source_integrity_failed",
                "Source document content failed integrity verification",
            ) from exc
        except (BlobStorageError, OSError) as exc:
            logger.exception("Source document storage read failed")
            raise APIError(
                500, "storage_failure", "Could not read source document content"
            ) from exc
        except Exception as exc:
            logger.exception("Unexpected source document read failure")
            raise APIError(
                500, "storage_failure", "Could not read source document content"
            ) from exc
        return Response(
            content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": "inline",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    @router.post(
        "/documents/{document_id}/parse-runs",
        status_code=201,
        response_model=ParseRunResponse,
        responses={
            404: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        description=(
            "Executes the server-configured parser and records a terminal outcome. "
            "A failed outcome is still a successfully recorded execution."
        ),
    )
    def create_parse_run(document_id: UUID) -> ParseRunResponse:
        service = DocumentParsingService(factory(), active_storage(), _service_settings(settings))
        try:
            return _run_response(service.parse(document_id).run)
        except SourceDocumentNotFoundError as exc:
            raise APIError(404, "document_not_found", "Document does not exist") from exc
        except SQLAlchemyError as exc:
            logger.exception("Parse run persistence failed")
            raise APIError(503, "persistence_unavailable", "Could not record parse run") from exc

    @router.get(
        "/documents/{document_id}/parse-runs",
        response_model=list[ParseRunResponse],
        responses={404: {"model": ErrorResponse}},
    )
    def list_parse_runs(
        document_id: UUID,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ParseRunResponse]:
        with factory()() as session:
            if SourceDocumentRepository(session).get_by_id(document_id) is None:
                raise APIError(404, "document_not_found", "Document does not exist")
            runs = DocumentParseRunRepository(session).history(
                document_id, limit=limit, offset=offset
            )
        return [_run_response(run) for run in runs]

    @router.get(
        "/parse-runs/{run_id}",
        response_model=ParseRunResponse,
        responses={404: {"model": ErrorResponse}},
    )
    def get_parse_run(run_id: UUID) -> ParseRunResponse:
        with factory()() as session:
            run = DocumentParseRunRepository(session).get(run_id)
        if run is None:
            raise APIError(404, "parse_run_not_found", "Parse run does not exist")
        return _run_response(run)

    @router.get(
        "/parse-runs/{run_id}/artifact",
        responses={
            200: {
                "content": {
                    "application/vnd.tenderdiff.parsed-document+json": {
                        "schema": ParsedDocument.model_json_schema()
                    }
                }
            },
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
        },
        description=(
            "Returns exact stored bytes after association, size, digest, schema, model, "
            "and outcome verification."
        ),
    )
    def get_artifact(run_id: UUID) -> Response:
        with factory()() as session:
            run = DocumentParseRunRepository(session).get(run_id)
        if run is None:
            raise APIError(404, "parse_run_not_found", "Parse run does not exist")
        if run.artifact_sha256 is None:
            raise APIError(409, "artifact_unavailable", "This parse run has no artifact")
        service = DocumentParsingService(factory(), active_storage(), _service_settings(settings))
        try:
            content = service.load_artifact_bytes(run)
        except ParseArtifactIntegrityError as exc:
            logger.warning("Artifact verification failed for run %s", run_id)
            raise APIError(409, "artifact_unavailable", "Verified artifact is unavailable") from exc
        return Response(content, media_type="application/vnd.tenderdiff.parsed-document+json")

    @router.post(
        "/documents/{document_id}/extraction-runs",
        status_code=201,
        response_model=ExtractionRunResponse,
        responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
        summary="Execute procurement extraction for a source document",
        description=(
            "Requires DOCUMENT_API_EXTRACTION_ENABLED=true and explicit LLM credentials. "
            "Candidate output remains unverified and does not update tender state."
        ),
    )
    def create_extraction_run(document_id: UUID) -> ExtractionRunResponse:
        if not settings.extraction_enabled:
            raise APIError(503, "extraction_disabled", "Procurement extraction is disabled")
        provider = extraction_provider
        if provider is None:
            try:
                llm_settings = LLMSettings()
                provider = OpenAIExtractionProvider(llm_settings)
            except ExtractionConfigurationError as exc:
                logger.info("Extraction provider configuration is incomplete: %s", exc.code)
            except ValidationError:
                logger.info("Extraction provider settings failed validation")
        service = ProcurementExtractionService(
            factory(), active_storage(), provider, _service_settings(settings)
        )
        try:
            result = service.extract(document_id)
        except ExtractionServiceError as exc:
            if exc.code == "source_document_not_found":
                raise APIError(404, "document_not_found", "Document does not exist") from exc
            if exc.code == "source_resolution_failure":
                raise APIError(
                    503, "persistence_unavailable", "Could not resolve source document"
                ) from exc
            if getattr(exc, "run", None) is not None:
                return extraction_run_response(exc.run)
            raise APIError(500, "extraction_failed", "Could not record extraction run") from exc
        except SQLAlchemyError as exc:
            logger.exception("Extraction run persistence failed")
            raise APIError(
                503, "persistence_unavailable", "Could not record extraction run"
            ) from exc
        if result.run is None:
            raise APIError(503, "persistence_unavailable", "Could not retrieve extraction run")
        return extraction_run_response(result.run)

    @router.get(
        "/documents/{document_id}/extraction-runs",
        response_model=list[ExtractionRunResponse],
        responses={404: {"model": ErrorResponse}},
    )
    def list_extraction_runs(
        document_id: UUID,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ExtractionRunResponse]:
        with factory()() as session:
            if SourceDocumentRepository(session).get_by_id(document_id) is None:
                raise APIError(404, "document_not_found", "Document does not exist")
            runs = ExtractionRunRepository(session).history(document_id, limit=limit, offset=offset)
        return [extraction_run_response(run) for run in runs]

    @router.get(
        "/extraction-runs/{run_id}",
        response_model=ExtractionRunResponse,
        responses={404: {"model": ErrorResponse}},
    )
    def get_extraction_run(run_id: UUID) -> ExtractionRunResponse:
        with factory()() as session:
            run = ExtractionRunRepository(session).get(run_id)
        if run is None:
            raise APIError(404, "extraction_run_not_found", "Extraction run does not exist")
        return extraction_run_response(run)

    @router.get(
        "/extraction-runs/{run_id}/artifact",
        responses={
            200: {"content": {"application/vnd.tenderdiff.extraction+json": {}}},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
        },
        description=(
            "Returns canonical persisted JSON after verifying its digest, size, schema, "
            "source identity, and associated run metadata."
        ),
    )
    def get_extraction_artifact(run_id: UUID) -> Response:
        with factory()() as session:
            run = ExtractionRunRepository(session).get(run_id)
            source = (
                SourceDocumentRepository(session).get_by_id(run.source_document_id)
                if run is not None
                else None
            )
        if run is None:
            raise APIError(404, "extraction_run_not_found", "Extraction run does not exist")
        if run.result_artifact is None:
            raise APIError(
                409, "artifact_unavailable", "This extraction run has no result artifact"
            )
        if (
            source is None
            or source.content_sha256 != run.source_sha256
            or source.kind.value != run.configuration.get("document_kind")
        ):
            raise APIError(409, "artifact_unavailable", "Verified artifact is unavailable")
        service = ProcurementExtractionService(
            factory(), active_storage(), None, _service_settings(settings)
        )
        try:
            content = service.load_artifact_bytes(run)
        except ExtractionArtifactIntegrityError as exc:
            logger.warning("Extraction artifact verification failed for run %s", run_id)
            raise APIError(409, "artifact_unavailable", "Verified artifact is unavailable") from exc
        return Response(content, media_type="application/vnd.tenderdiff.extraction+json")

    return router


def _default_storage():
    from app.documents.storage import LocalBlobStorage

    settings = DocumentStorageSettings()
    return LocalBlobStorage(settings.root)


def _storage():
    return _default_storage()


def _ingest(
    tender_id,
    source,
    filename,
    mime_type,
    kind,
    amendment_order,
    published_at,
    session_factory=None,
    storage=None,
):
    storage_settings = DocumentStorageSettings()
    session_factory = session_factory if session_factory is not None else get_session_factory()
    storage = storage if storage is not None else _storage()
    with session_factory() as session:
        if TenderRepository(session).get(tender_id) is None:
            raise TenderNotFoundError("Target tender does not exist")
    with session_factory() as session, session.begin():
        result = DocumentIngestionService(session, storage, storage_settings).ingest(
            source,
            tender_id=tender_id,
            kind=kind,
            filename=filename,
            amendment_order=amendment_order,
            published_at=published_at,
            mime_type=mime_type,
        )
    return result


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str) -> Response:
    from app.api.schemas import ErrorDetail

    return Response(
        ErrorResponse(error=ErrorDetail(code=code, message=message)).model_dump_json(),
        status_code=status,
        media_type="application/json",
    )
