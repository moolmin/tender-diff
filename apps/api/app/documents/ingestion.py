"""Coordinate validated PDF storage and logical source-document registration."""

from dataclasses import dataclass
from datetime import date
from typing import BinaryIO
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.repositories import (
    DocumentRegistrationConflict,
    MissingTenderError,
    SourceDocumentRepository,
)
from app.documents.config import DocumentStorageSettings
from app.documents.storage import BlobStorageError, LocalBlobStorage
from app.documents.validation import (
    stage_and_validate_pdf,
)
from app.domain.models import DocumentKind, SourceDocument


class DocumentIngestionError(Exception):
    """Base error for validated document ingestion."""


class InvalidDocumentMetadataError(DocumentIngestionError):
    """Logical document metadata does not satisfy the domain model."""


class DocumentIngestionStorageError(DocumentIngestionError):
    """Validated bytes could not be published to local storage."""


class DocumentPersistenceError(DocumentIngestionError):
    """Logical document registration failed in PostgreSQL."""


class LogicalDocumentConflictError(DocumentIngestionError):
    """Existing tender documents conflict with this registration."""


class TenderNotFoundError(DocumentIngestionError):
    """The target tender does not exist."""


@dataclass(frozen=True, slots=True)
class DocumentIngestionResult:
    document: SourceDocument
    created: bool


class DocumentIngestionService:
    def __init__(
        self,
        session: Session,
        storage: LocalBlobStorage,
        settings: DocumentStorageSettings | None = None,
    ) -> None:
        self.repository = SourceDocumentRepository(session)
        self.storage = storage
        self.settings = settings or DocumentStorageSettings()

    def ingest(
        self,
        source: BinaryIO,
        *,
        tender_id: UUID,
        kind: DocumentKind,
        filename: str,
        published_at: date | None = None,
        amendment_order: int | None = None,
        mime_type: str | None = None,
    ) -> DocumentIngestionResult:
        with stage_and_validate_pdf(
            source,
            filename=filename,
            max_file_size_bytes=self.settings.max_file_size_bytes,
            max_pdf_pages=self.settings.max_pdf_pages,
            mime_type=mime_type,
        ) as staged:
            try:
                # Validate existing domain rules before any validated bytes are published.
                candidate = SourceDocument(
                    tender_id=tender_id,
                    kind=kind,
                    filename=staged.filename,
                    content_sha256="0" * 64,
                    published_at=published_at,
                    amendment_order=amendment_order,
                )
            except ValidationError as exc:
                raise InvalidDocumentMetadataError("Document metadata is invalid") from exc

            try:
                blob = self.storage.store(
                    staged.stream, max_bytes=self.settings.max_file_size_bytes
                )
            except BlobStorageError as exc:
                raise DocumentIngestionStorageError("Could not store validated document") from exc

        document = candidate.model_copy(update={"content_sha256": blob.sha256})
        try:
            registered, created = self.repository.register(document)
        except MissingTenderError as exc:
            raise TenderNotFoundError("Target tender does not exist") from exc
        except DocumentRegistrationConflict as exc:
            raise LogicalDocumentConflictError(str(exc)) from exc
        except SQLAlchemyError as exc:
            raise DocumentPersistenceError("Could not register document with its tender") from exc
        return DocumentIngestionResult(registered, created)
