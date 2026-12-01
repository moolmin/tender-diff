"""Coordinate synchronous parsing, immutable artifacts, and terminal history."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID, uuid4

from sqlalchemy.orm import Session, sessionmaker

from app.db.repositories import (
    DocumentParseRunRepository,
    SourceDocumentRepository,
)
from app.documents.config import DocumentStorageSettings
from app.documents.storage import (
    BlobNotFoundError,
    BlobSizeLimitError,
    BlobStorageError,
    LocalBlobStorage,
)
from app.domain.models import ParseRun
from app.parsing.artifacts import (
    ArtifactError,
    deserialize_parsed_document,
    serialize_parsed_document,
)
from app.parsing.config import ParsingConfig
from app.parsing.models import ParsedDocument, ParsingStatus
from app.parsing.pdfplumber_adapter import (
    PDFParsingError,
    PDFSizeLimitError,
    PDFSourceMismatchError,
    parse_pdf,
    parser_metadata,
)


class SourceDocumentNotFoundError(LookupError):
    """The requested logical source document is not registered."""


class ParseArtifactIntegrityError(ValueError):
    """A stored artifact does not match its immutable run metadata."""


@dataclass(frozen=True, slots=True)
class ParseExecutionResult:
    run: ParseRun
    document: ParsedDocument | None


class DocumentParsingService:
    """The service owns short database transactions around expensive work."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        storage: LocalBlobStorage,
        settings: DocumentStorageSettings,
        config: ParsingConfig | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.storage = storage
        self.settings = settings
        self.config = config or ParsingConfig()

    def parse(self, source_document_id: UUID) -> ParseExecutionResult:
        started_at = datetime.now(UTC)
        with self.session_factory() as session:
            source = SourceDocumentRepository(session).get_by_id(source_document_id)
        if source is None:
            raise SourceDocumentNotFoundError("Source document does not exist")

        metadata = parser_metadata(self.config)
        document: ParsedDocument | None = None
        artifact_sha256 = None
        artifact_size = None
        failure_code = None
        try:
            original = self.storage.open(
                source.content_sha256, max_bytes=self.settings.max_file_size_bytes
            )
        except BlobNotFoundError:
            failure_code = "source_blob_missing"
        except BlobSizeLimitError:
            failure_code = "source_size_limit_exceeded"
        except BlobStorageError:
            failure_code = "source_blob_integrity_failed"
        else:
            try:
                with original:
                    document = parse_pdf(
                        original,
                        expected_sha256=source.content_sha256,
                        max_bytes=self.settings.max_file_size_bytes,
                        max_pages=self.settings.max_pdf_pages,
                        config=self.config,
                    )
            except (PDFParsingError, PDFSourceMismatchError):
                failure_code = "pdf_parsing_failed"
            except PDFSizeLimitError:
                failure_code = "source_size_limit_exceeded"

        if document is not None:
            metadata = document.metadata
            try:
                artifact = serialize_parsed_document(document)
                if len(artifact.content) > self.settings.max_artifact_size_bytes:
                    raise BlobSizeLimitError("Serialized parsing artifact exceeds configured limit")
                published = self.storage.store(
                    BytesIO(artifact.content), max_bytes=self.settings.max_artifact_size_bytes
                )
                if published.sha256 != artifact.sha256 or published.size_bytes != len(
                    artifact.content
                ):
                    raise BlobStorageError("Published parsing artifact metadata is inconsistent")
                artifact_sha256 = published.sha256
                artifact_size = published.size_bytes
                if document.status == ParsingStatus.FAILED:
                    failure_code = "document_parse_failed"
            except BlobSizeLimitError:
                failure_code = "artifact_size_limit_exceeded"
                document = None
            except BlobStorageError:
                failure_code = "artifact_storage_failed"
                document = None
            except ArtifactError:
                failure_code = "artifact_serialization_failed"
                document = None
        outcome = document.status if document is not None else ParsingStatus.FAILED
        if outcome == ParsingStatus.FAILED and failure_code is None:
            failure_code = "document_parse_failed"
        run = ParseRun(
            id=uuid4(),
            source_document_id=source.id,
            source_sha256=source.content_sha256,
            metadata=metadata,
            outcome=outcome,
            artifact_sha256=artifact_sha256,
            artifact_size_bytes=artifact_size,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            failure_code=failure_code,
        )
        # Filesystem publication precedes this short transaction; rollback can leave a shared blob.
        with self.session_factory.begin() as session:
            DocumentParseRunRepository(session).add(run)
        return ParseExecutionResult(run=run, document=document)

    def load_artifact(self, run: ParseRun) -> ParsedDocument:
        _, document = self._load_verified_artifact(run)
        return document

    def load_artifact_bytes(self, run: ParseRun) -> bytes:
        """Return the exact verified artifact representation recorded by a run."""
        content, _ = self._load_verified_artifact(run)
        return content

    def _load_verified_artifact(self, run: ParseRun) -> tuple[bytes, ParsedDocument]:
        try:
            if run.artifact_sha256 is None or run.artifact_size_bytes is None:
                raise ParseArtifactIntegrityError("Parse run has no artifact")
            if run.artifact_size_bytes > self.settings.max_artifact_size_bytes:
                raise ParseArtifactIntegrityError("Recorded artifact exceeds configured limit")
            with self.storage.open(
                run.artifact_sha256, max_bytes=self.settings.max_artifact_size_bytes
            ) as artifact_file:
                content = artifact_file.read(self.settings.max_artifact_size_bytes + 1)
        except (BlobStorageError, OSError) as exc:
            raise ParseArtifactIntegrityError(
                "Stored parsing artifact is unavailable or invalid"
            ) from exc
        if (
            len(content) != run.artifact_size_bytes
            or hashlib.sha256(content).hexdigest() != run.artifact_sha256
        ):
            raise ParseArtifactIntegrityError("Stored parsing artifact metadata does not match")
        try:
            document = deserialize_parsed_document(content)
        except ArtifactError as exc:
            raise ParseArtifactIntegrityError("Stored parsing artifact is malformed") from exc
        if (
            document.source_sha256 != run.source_sha256
            or document.metadata != run.metadata
            or document.status != run.outcome
        ):
            raise ParseArtifactIntegrityError(
                "Parsing artifact disagrees with its execution record"
            )
        return content, document

    def load_run(self, run_id: UUID) -> ParseExecutionResult:
        with self.session_factory() as session:
            run = DocumentParseRunRepository(session).get(run_id)
        if run is None:
            raise LookupError("Parse run does not exist")
        document = self.load_artifact(run) if run.artifact_sha256 else None
        return ParseExecutionResult(run=run, document=document)
