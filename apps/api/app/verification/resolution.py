"""Read-only resolution of an extraction clue to a verified parsing input."""

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.db.repositories import (
    DocumentParseRunRepository,
    ExtractionRunRepository,
    PersistedDataIntegrityError,
    RepositoryIntegrityError,
    SourceDocumentRepository,
)
from app.documents.storage import BlobNotFoundError, BlobStorageError, LocalBlobStorage
from app.extraction.inputs import serialize_parsed_document
from app.extraction.service import ExtractionArtifactIntegrityError, ProcurementExtractionService
from app.parsing.models import ParsedDocument, ParsedPage, ParsingStatus
from app.parsing.service import DocumentParsingService, ParseArtifactIntegrityError
from app.verification.models import EvidenceResolution, EvidenceResolutionStatus, VerificationInputs


@dataclass(frozen=True, slots=True)
class ResolvedEvidence:
    inputs: VerificationInputs
    resolution: EvidenceResolution
    candidate: dict | None = None
    normalization: dict | None = None
    evidence: dict | None = None
    page: ParsedPage | None = None
    normalization_version: str | None = None


def _outcome(
    inputs: VerificationInputs, status: EvidenceResolutionStatus, diagnostic: str
) -> ResolvedEvidence:
    return ResolvedEvidence(inputs, EvidenceResolution(status=status, diagnostic=diagnostic))


def resolve_evidence(
    inputs: VerificationInputs,
    *,
    session_factory: sessionmaker[Session],
    extraction_reader: ProcurementExtractionService,
    parsing_reader: DocumentParsingService,
    storage: LocalBlobStorage,
) -> ResolvedEvidence:
    """Resolve only the selected candidate and parse run; never select a run implicitly."""
    if inputs.candidate.evidence_index is None:
        return _outcome(
            inputs, EvidenceResolutionStatus.INVALID_REFERENCE, "evidence_index_required"
        )
    if inputs.parse_artifact is None:
        return _outcome(
            inputs, EvidenceResolutionStatus.INVALID_REFERENCE, "parse_artifact_required"
        )

    try:
        with session_factory() as session:
            source = SourceDocumentRepository(session).get_by_id(inputs.source_document_id)
            extraction = ExtractionRunRepository(session).get(inputs.extraction_run_id)
            parse = DocumentParseRunRepository(session).get(inputs.parse_artifact.run_id)
    except PersistedDataIntegrityError:
        raise
    except RepositoryIntegrityError:
        return _outcome(inputs, EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE, "run_record_invalid")

    if source is None:
        return _outcome(
            inputs, EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE, "source_document_missing"
        )
    if extraction is None:
        return _outcome(
            inputs, EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE, "extraction_run_missing"
        )
    if parse is None:
        return _outcome(inputs, EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE, "parse_run_missing")
    if (
        source.kind.value != inputs.document_kind
        or source.content_sha256 != inputs.source_sha256
        or extraction.source_document_id != source.id
        or extraction.source_sha256 != source.content_sha256
        or parse.source_document_id != source.id
        or parse.source_sha256 != source.content_sha256
    ):
        return _outcome(
            inputs, EvidenceResolutionStatus.IDENTITY_MISMATCH, "source_identity_mismatch"
        )
    if extraction.configuration.get("artifact_sha256") != inputs.extraction_artifact_sha256:
        return _outcome(
            inputs, EvidenceResolutionStatus.IDENTITY_MISMATCH, "extraction_artifact_mismatch"
        )
    if parse.artifact_sha256 != inputs.parse_artifact.artifact_sha256:
        return _outcome(
            inputs, EvidenceResolutionStatus.IDENTITY_MISMATCH, "parse_artifact_mismatch"
        )

    try:
        with storage.open(
            source.content_sha256, max_bytes=parsing_reader.settings.max_file_size_bytes
        ):
            pass
    except BlobNotFoundError:
        return _outcome(
            inputs, EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE, "source_blob_missing"
        )
    except BlobStorageError:
        return _outcome(
            inputs, EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE, "source_blob_invalid"
        )
    try:
        artifact = json.loads(extraction_reader.load_artifact_bytes(extraction))
        document = parsing_reader.load_artifact(parse)
    except (ExtractionArtifactIntegrityError, ParseArtifactIntegrityError):
        return _outcome(inputs, EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE, "artifact_invalid")
    strategy = extraction.configuration.get("strategy")
    if strategy not in {"native_pdf", "parsed_document"}:
        return _outcome(
            inputs, EvidenceResolutionStatus.UNSUPPORTED_SOURCE, "extraction_strategy_unknown"
        )
    if (
        strategy == "native_pdf"
        and extraction.configuration.get("input_fingerprint") != source.content_sha256
    ):
        return _outcome(
            inputs, EvidenceResolutionStatus.IDENTITY_MISMATCH, "extraction_input_mismatch"
        )
    if strategy == "parsed_document" and (
        extraction.configuration.get("parser_metadata") != document.metadata.model_dump(mode="json")
        or extraction.configuration.get("input_fingerprint")
        != hashlib.sha256(serialize_parsed_document(document).encode()).hexdigest()
    ):
        return _outcome(
            inputs, EvidenceResolutionStatus.IDENTITY_MISMATCH, "extraction_parse_input_mismatch"
        )
    return _resolve_candidate_page(
        inputs, artifact, document, extraction.configuration.get("normalization_version")
    )


def _resolve_candidate_page(
    inputs: VerificationInputs,
    artifact: dict,
    document: ParsedDocument,
    normalization_version: str | None,
) -> ResolvedEvidence:
    """Select a candidate and source representation without I/O or mutation."""
    path = inputs.candidate
    raw = artifact["output"].get(path.collection)
    normalized = artifact["normalization"].get(path.collection)
    if (
        artifact["output"]["document_kind"] != inputs.document_kind
        or not isinstance(raw, list)
        or not isinstance(normalized, list)
        or path.candidate_index >= len(raw)
        or path.candidate_index >= len(normalized)
    ):
        return _outcome(
            inputs, EvidenceResolutionStatus.INVALID_REFERENCE, "candidate_path_invalid"
        )
    candidate = raw[path.candidate_index]
    normalized_candidate = normalized[path.candidate_index]
    normalized_raw = (
        normalized_candidate.get("proposal" if path.collection == "proposals" else "candidate")
        if isinstance(normalized_candidate, dict)
        else None
    )
    if normalized_raw != candidate:
        return _outcome(
            inputs,
            EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE,
            "candidate_normalization_mismatch",
        )
    evidence_list = candidate["evidence"]
    if path.evidence_index >= len(evidence_list):
        return _outcome(inputs, EvidenceResolutionStatus.INVALID_REFERENCE, "evidence_path_invalid")
    evidence = evidence_list[path.evidence_index]
    page_number = evidence["page_number"]
    if page_number is None:
        return _outcome(
            inputs, EvidenceResolutionStatus.UNSUPPORTED_SOURCE, "physical_page_required"
        )
    page = next((item for item in document.pages if item.page_number == page_number), None)
    if page is None:
        return _outcome(inputs, EvidenceResolutionStatus.INVALID_REFERENCE, "physical_page_invalid")
    if page.status == ParsingStatus.FAILED:
        return _outcome(inputs, EvidenceResolutionStatus.UNSUPPORTED_SOURCE, "page_parsing_failed")
    if not page.text and not any(cell.text for table in page.tables for cell in table.cells):
        return _outcome(
            inputs, EvidenceResolutionStatus.UNSUPPORTED_SOURCE, "page_content_unavailable"
        )
    return ResolvedEvidence(
        inputs,
        EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
        candidate,
        normalized_candidate,
        evidence,
        page,
        normalization_version,
    )
