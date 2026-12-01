"""Application service for unverified procurement extraction candidates."""

import hashlib
import json
import time
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.db.repositories import ExtractionRunRepository, SourceDocumentRepository
from app.documents.config import DocumentStorageSettings
from app.documents.storage import (
    BlobIntegrityError,
    BlobNotFoundError,
    BlobSizeLimitError,
    BlobStorageError,
    LocalBlobStorage,
)
from app.domain.models import DocumentKind, SourceDocument
from app.extraction.inputs import InputPreparationError, prepare_extraction_input
from app.extraction.instructions import (
    CONTRACT_FINGERPRINT,
    INPUT_INSTRUCTIONS,
    PROMPT_VERSION,
    prompt,
    prompt_fingerprint,
)
from app.extraction.models import (
    AmendmentDocumentExtraction,
    ExtractionOutput,
    OriginalDocumentExtraction,
)
from app.extraction.normalization import (
    NORMALIZATION_VERSION,
    NormalizedExtraction,
    normalize_extraction,
)
from app.extraction.provider import (
    ExtractionConfigurationError,
    ExtractionMetadata,
    ExtractionOutputError,
    ExtractionProvider,
    ExtractionProviderError,
    ExtractionRequest,
    ExtractionRequestError,
    provider_schema_fingerprint,
)
from app.parsing.config import ParsingConfig
from app.parsing.models import ParserMetadata

_ORIGINAL_OUTPUT = TypeAdapter(OriginalDocumentExtraction)
_AMENDMENT_OUTPUT = TypeAdapter(AmendmentDocumentExtraction)
DEFAULT_EXTRACTION_STRATEGY = "native_pdf"


@dataclass(frozen=True, slots=True)
class ExtractionRun:
    id: UUID
    source_document_id: UUID
    source_sha256: str
    configuration: dict
    outcome: str
    result_artifact: dict | None
    failure: dict | None
    started_at: datetime
    finished_at: datetime


def _configuration(metadata: "ExtractionExecutionMetadata") -> dict:
    return {
        "document_kind": metadata.document_kind.value,
        "strategy": metadata.strategy,
        "prompt_version": metadata.prompt_version,
        "prompt_fingerprint": metadata.prompt_fingerprint,
        "normalization_version": NORMALIZATION_VERSION,
        "contract_fingerprint": metadata.contract_fingerprint,
        "provider_schema_fingerprint": metadata.provider_schema_fingerprint,
        "input_fingerprint": metadata.input_fingerprint,
        "input_preparation_seconds": metadata.input_preparation_seconds,
        "parser_metadata": metadata.parser_metadata.model_dump(mode="json")
        if metadata.parser_metadata
        else None,
        "provider_metadata": asdict(metadata.provider_metadata)
        if metadata.provider_metadata
        else None,
    }


def _artifact_bytes(artifact: dict) -> bytes:
    return json.dumps(
        artifact,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _json_value(value):
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "__dataclass_fields__"):
        from dataclasses import asdict

        return asdict(value)
    return str(value)


@dataclass(frozen=True, slots=True)
class ExtractionExecutionMetadata:
    source_document_id: UUID
    source_sha256: str
    document_kind: DocumentKind
    strategy: str
    prompt_version: str
    prompt_fingerprint: str
    contract_fingerprint: str
    provider_schema_fingerprint: str
    input_fingerprint: str | None
    input_preparation_seconds: float | None
    parser_metadata: ParserMetadata | None
    provider_metadata: ExtractionMetadata | None
    started_at: datetime
    finished_at: datetime

    @property
    def duration_seconds(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()


@dataclass(frozen=True, slots=True)
class ProcurementExtractionResult:
    source_document: SourceDocument
    output: ExtractionOutput
    metadata: ExtractionExecutionMetadata
    normalization: NormalizedExtraction
    run: ExtractionRun | None = None


class ExtractionServiceError(Exception):
    """Sanitized extraction failure with any provenance available at failure time."""

    def __init__(
        self,
        code: str,
        *,
        stage: str,
        metadata: ExtractionExecutionMetadata | None = None,
        validation_errors: list[dict] | None = None,
    ) -> None:
        self.code = code
        self.stage = stage
        self.metadata = metadata
        self.validation_errors = validation_errors or []
        super().__init__(code)


class ExtractionArtifactIntegrityError(ValueError):
    """A persisted result artifact does not match its run metadata."""


class ProcurementExtractionService:
    """Extract candidates from a registered immutable source without changing tender state."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        storage: LocalBlobStorage,
        provider: ExtractionProvider | None,
        settings: DocumentStorageSettings,
        *,
        strategy: str = DEFAULT_EXTRACTION_STRATEGY,
        parsing_config: ParsingConfig | None = None,
    ) -> None:
        if strategy not in INPUT_INSTRUCTIONS:
            raise ValueError("Unsupported extraction strategy")
        self.session_factory = session_factory
        self.storage = storage
        self.provider = provider
        self.settings = settings
        self.strategy = strategy
        self.parsing_config = parsing_config or ParsingConfig()

    def extract(self, source_document_id: UUID) -> ProcurementExtractionResult:
        try:
            result = self._extract(source_document_id)
        except ExtractionServiceError as exc:
            if exc.metadata is not None:
                run = ExtractionRun(
                    id=uuid4(),
                    source_document_id=exc.metadata.source_document_id,
                    source_sha256=exc.metadata.source_sha256,
                    configuration=_configuration(exc.metadata),
                    outcome="failed",
                    result_artifact=None,
                    failure={
                        "code": exc.code,
                        "stage": exc.stage,
                        "validation_errors": exc.validation_errors,
                    },
                    started_at=exc.metadata.started_at,
                    finished_at=exc.metadata.finished_at,
                )
                with self.session_factory.begin() as session:
                    ExtractionRunRepository(session).add(run)
                exc.run = run
            raise
        metadata = result.metadata
        artifact = {
            "schema_version": "1",
            "output": result.output.model_dump(mode="json"),
            "normalization": json.loads(json.dumps(result.normalization, default=_json_value)),
        }
        artifact_content = _artifact_bytes(artifact)
        run = ExtractionRun(
            id=uuid4(),
            source_document_id=result.source_document.id,
            source_sha256=result.source_document.content_sha256,
            configuration={
                **_configuration(metadata),
                "artifact_sha256": hashlib.sha256(artifact_content).hexdigest(),
                "artifact_size_bytes": len(artifact_content),
            },
            outcome="success",
            result_artifact=artifact,
            failure=None,
            started_at=metadata.started_at,
            finished_at=metadata.finished_at,
        )
        with self.session_factory.begin() as session:
            ExtractionRunRepository(session).add(run)
        return replace(result, run=run)

    def load_artifact_bytes(self, run: ExtractionRun) -> bytes:
        """Return canonical persisted JSON after validating schema and run provenance."""
        if run.outcome != "success" or run.result_artifact is None:
            raise ExtractionArtifactIntegrityError("Extraction run has no artifact")
        artifact = run.result_artifact
        try:
            if not isinstance(artifact, dict):
                raise ValueError("artifact must be an object")
            if artifact.get("schema_version") != "1":
                raise ValueError
            output = artifact["output"]
            normalization = artifact["normalization"]
            kind = run.configuration["document_kind"]
            contract = _ORIGINAL_OUTPUT if kind == "original" else _AMENDMENT_OUTPUT
            contract.validate_json(_artifact_bytes(output))
            if (
                output["document_kind"] != kind
                or normalization["document_kind"] != kind
                or normalization["source_document_id"] != str(run.source_document_id)
                or normalization["source_sha256"] != run.source_sha256
                or normalization["version"] != "procurement-values-v1"
            ):
                raise ValueError("provenance")
            content = _artifact_bytes(artifact)
            if (
                len(content) != run.configuration["artifact_size_bytes"]
                or hashlib.sha256(content).hexdigest() != run.configuration["artifact_sha256"]
            ):
                raise ValueError("digest")
        except (KeyError, TypeError, ValueError) as exc:
            raise ExtractionArtifactIntegrityError(
                str(exc) or "Extraction artifact is inconsistent"
            ) from exc
        if len(content) > self.settings.max_artifact_size_bytes:
            raise ExtractionArtifactIntegrityError("Extraction artifact exceeds configured limit")
        return content

    def _extract(self, source_document_id: UUID) -> ProcurementExtractionResult:
        started = datetime.now(UTC)
        try:
            with self.session_factory() as session:
                source = SourceDocumentRepository(session).get_by_id(source_document_id)
        except SQLAlchemyError as exc:
            raise ExtractionServiceError(
                "source_resolution_failure", stage="source_resolution"
            ) from exc
        if source is None:
            raise ExtractionServiceError("source_document_not_found", stage="source_resolution")

        try:
            stored = self.storage.open(
                source.content_sha256, max_bytes=self.settings.max_file_size_bytes
            )
            with stored:
                content = stored.read(self.settings.max_file_size_bytes + 1)
        except BlobNotFoundError as exc:
            raise self._failure(source, started, "source_blob_missing", "source_storage") from exc
        except BlobSizeLimitError as exc:
            raise self._failure(
                source, started, "source_size_limit_exceeded", "source_storage"
            ) from exc
        except BlobIntegrityError as exc:
            raise self._failure(
                source, started, "source_integrity_failure", "source_storage"
            ) from exc
        except BlobStorageError as exc:
            raise self._failure(
                source, started, "source_storage_failure", "source_storage"
            ) from exc
        except OSError as exc:
            raise self._failure(
                source, started, "source_storage_failure", "source_storage"
            ) from exc
        if len(content) > self.settings.max_file_size_bytes:
            raise self._failure(source, started, "source_size_limit_exceeded", "source_storage")
        if not source.filename.lower().endswith(".pdf") or not content.startswith(b"%PDF-"):
            raise self._failure(source, started, "unsupported_document_input", "input_validation")

        preparation_started = time.monotonic()
        try:
            prepared = prepare_extraction_input(
                self.strategy,
                content,
                source.content_sha256,
                source.filename,
                self.parsing_config,
                max_bytes=self.settings.max_file_size_bytes,
                max_pages=self.settings.max_pdf_pages,
            )
        except InputPreparationError as exc:
            code = (
                "unsupported_document_input"
                if exc.code
                in {"source_is_not_pdf", "unsupported_document_input", "invalid_strategy"}
                else exc.code
            )
            raise self._failure(source, started, code, "input_preparation") from exc

        parser_metadata = (
            prepared.parsed_document.metadata if prepared.parsed_document is not None else None
        )
        preparation_seconds = time.monotonic() - preparation_started
        metadata = self._metadata(
            source,
            started,
            input_fingerprint=prepared.fingerprint,
            input_preparation_seconds=preparation_seconds,
            parser_metadata=parser_metadata,
        )
        if self.provider is None:
            raise self._failure(
                source,
                started,
                "provider_not_configured",
                "provider_configuration",
                metadata=metadata,
            )

        try:
            result = self.provider.extract(
                ExtractionRequest(
                    instructions=prompt(self.strategy),
                    input=prepared.input,
                )
            )
        except ExtractionOutputError as exc:
            code = (
                "domain_contract_validation_failure"
                if exc.stage == "cross_field_validation"
                else "invalid_structured_output"
            )
            raise self._failure(
                source,
                started,
                code,
                exc.stage,
                metadata=self._with_provider_metadata(metadata, exc.metadata),
                validation_errors=exc.errors,
            ) from exc
        except ExtractionConfigurationError as exc:
            raise self._failure(
                source,
                started,
                exc.code,
                "provider_configuration",
                metadata=self._with_provider_metadata(metadata, exc.metadata),
                validation_errors=exc.errors,
            ) from exc
        except ExtractionRequestError as exc:
            code = (
                "unsupported_document_input"
                if exc.code == "input_size_limit_exceeded"
                else exc.code
            )
            raise self._failure(
                source,
                started,
                code,
                "request_validation",
                metadata=self._with_provider_metadata(metadata, exc.metadata),
                validation_errors=exc.errors,
            ) from exc
        except ExtractionProviderError as exc:
            raise self._failure(
                source,
                started,
                exc.code,
                "provider_execution",
                metadata=self._with_provider_metadata(metadata, exc.metadata),
                validation_errors=exc.errors,
            ) from exc
        except ValidationError:
            raise self._failure(
                source,
                started,
                "domain_contract_validation_failure",
                "domain_contract_validation",
                metadata=metadata,
                validation_errors=[{"code": "extraction_output_validation", "path": []}],
            ) from None
        except Exception:
            raise self._failure(
                source,
                started,
                "provider_failure",
                "provider_execution",
                metadata=metadata,
            ) from None

        metadata = self._with_provider_metadata(metadata, result.metadata)
        if getattr(result.output, "document_kind", None) != source.kind.value:
            raise self._failure(
                source,
                started,
                "document_kind_mismatch",
                "domain_contract_validation",
                metadata=metadata,
                validation_errors=[{"code": "document_kind_mismatch", "path": ["document_kind"]}],
            )
        try:
            contract = (
                _ORIGINAL_OUTPUT if source.kind == DocumentKind.ORIGINAL else _AMENDMENT_OUTPUT
            )
            output = contract.validate_python(result.output)
        except ValidationError:
            raise self._failure(
                source,
                started,
                "domain_contract_validation_failure",
                "domain_contract_validation",
                metadata=metadata,
                validation_errors=[{"code": "extraction_output_validation", "path": []}],
            ) from None
        finished = datetime.now(UTC)
        return ProcurementExtractionResult(
            source_document=source,
            output=output,
            metadata=self._replace_finished(metadata, finished),
            normalization=normalize_extraction(
                output, source_document_id=source.id, source_sha256=source.content_sha256
            ),
        )

    def _metadata(
        self,
        source: SourceDocument,
        started: datetime,
        *,
        input_fingerprint: str | None = None,
        input_preparation_seconds: float | None = None,
        parser_metadata: ParserMetadata | None = None,
        provider_metadata: ExtractionMetadata | None = None,
    ) -> ExtractionExecutionMetadata:
        return ExtractionExecutionMetadata(
            source_document_id=source.id,
            source_sha256=source.content_sha256,
            document_kind=source.kind,
            strategy=self.strategy,
            prompt_version=PROMPT_VERSION,
            prompt_fingerprint=prompt_fingerprint(self.strategy),
            contract_fingerprint=CONTRACT_FINGERPRINT,
            provider_schema_fingerprint=provider_schema_fingerprint(),
            input_fingerprint=input_fingerprint,
            input_preparation_seconds=input_preparation_seconds,
            parser_metadata=parser_metadata,
            provider_metadata=provider_metadata,
            started_at=started,
            finished_at=datetime.now(UTC),
        )

    def _failure(
        self,
        source: SourceDocument,
        started: datetime,
        code: str,
        stage: str,
        *,
        metadata: ExtractionExecutionMetadata | None = None,
        validation_errors: list[dict] | None = None,
    ) -> ExtractionServiceError:
        failure_metadata = metadata or self._metadata(source, started)
        return ExtractionServiceError(
            code,
            stage=stage,
            metadata=self._replace_finished(failure_metadata, datetime.now(UTC)),
            validation_errors=validation_errors,
        )

    @staticmethod
    def _with_provider_metadata(
        metadata: ExtractionExecutionMetadata,
        provider_metadata: ExtractionMetadata | None,
    ) -> ExtractionExecutionMetadata:
        return replace(metadata, provider_metadata=provider_metadata)

    @staticmethod
    def _replace_finished(
        metadata: ExtractionExecutionMetadata, finished: datetime
    ) -> ExtractionExecutionMetadata:
        return replace(metadata, finished_at=finished)
