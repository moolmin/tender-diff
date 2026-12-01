import hashlib
import io
import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.documents.config import DocumentStorageSettings
from app.documents.storage import (
    BlobIntegrityError,
    BlobNotFoundError,
    BlobSizeLimitError,
    LocalBlobStorage,
)
from app.domain.models import ParseRun
from app.parsing.artifacts import (
    ArtifactError,
    UnsupportedArtifactSchemaError,
    deserialize_parsed_document,
    serialize_parsed_document,
)
from app.parsing.models import (
    GeometryMapping,
    OCRAssessment,
    OCRAssessmentStatus,
    ParsedDocument,
    ParsedPage,
    ParsingStatus,
    ParsingWarning,
    TableExtractionStatus,
    TextSpan,
)
from app.parsing.pdfplumber_adapter import parse_pdf
from app.parsing.service import DocumentParsingService


def test_artifact_encoding_is_deterministic_and_preserves_unicode_offsets(pdf_factory) -> None:
    base = parse_pdf(io.BytesIO(pdf_factory()))
    canonical_text = "Café 日本語 — deadline"
    document = ParsedDocument(
        source_sha256=base.source_sha256,
        metadata=base.metadata,
        status=ParsingStatus.SUCCESS,
        pages=(
            ParsedPage(
                page_number=1,
                text=canonical_text,
                spans=(
                    TextSpan(
                        start_offset=0,
                        end_offset=len(canonical_text),
                        text=canonical_text,
                        bounding_box=None,
                        geometry_mapping=GeometryMapping.UNAVAILABLE,
                    ),
                ),
                status=ParsingStatus.SUCCESS,
            ),
        ),
    )
    first = serialize_parsed_document(document)
    second = serialize_parsed_document(document)

    assert first.content == second.content
    assert first.sha256 == hashlib.sha256(first.content).hexdigest()
    restored = deserialize_parsed_document(first.content)
    assert restored == document
    assert restored.pages[0].text == document.pages[0].text
    assert restored.pages[0].spans == document.pages[0].spans
    assert b"Caf\xc3\xa9" in first.content


def test_artifact_rejects_bad_json_schema_and_nonfinite_numbers(pdf_factory) -> None:
    document = parse_pdf(io.BytesIO(pdf_factory()))
    encoded = serialize_parsed_document(document).content
    payload = json.loads(encoded)
    payload["metadata"]["artifact_schema_version"] = "999"
    with pytest.raises(UnsupportedArtifactSchemaError):
        deserialize_parsed_document(json.dumps(payload).encode())
    with pytest.raises(ArtifactError):
        deserialize_parsed_document(b"{broken")
    payload["metadata"]["artifact_schema_version"] = "2"
    payload["pages"][0]["width"] = float("nan")
    with pytest.raises(ArtifactError):
        deserialize_parsed_document(json.dumps(payload, allow_nan=True).encode())
    assert b'"x_tolerance",3.0' in encoded
    with pytest.raises(ArtifactError):
        deserialize_parsed_document(encoded.replace(b'"x_tolerance",3.0', b'"x_tolerance",1e999'))

    payload = json.loads(encoded)
    payload["metadata"]["configuration_fingerprint"] = "0" * 64
    with pytest.raises(ArtifactError):
        deserialize_parsed_document(json.dumps(payload).encode())


def test_schema_two_artifact_without_adapter_revision_remains_readable(pdf_factory) -> None:
    document = parse_pdf(io.BytesIO(pdf_factory()))
    payload = json.loads(serialize_parsed_document(document).content)
    del payload["metadata"]["adapter_revision"]
    restored = deserialize_parsed_document(json.dumps(payload).encode())
    assert restored.metadata.adapter_revision == "unknown"


def test_artifact_round_trip_preserves_table_and_ocr_assessment(pdf_factory) -> None:
    table_document = parse_pdf(io.BytesIO(pdf_factory(ruled_table=True, empty_table_cell=True)))
    table_page = table_document.pages[0]
    assert table_page.tables
    assert any(cell.status.value == "empty" for cell in table_page.tables[0].cells)
    assert (
        deserialize_parsed_document(serialize_parsed_document(table_document).content)
        == table_document
    )

    image_document = parse_pdf(io.BytesIO(pdf_factory(image_only=True)))
    assert (
        deserialize_parsed_document(serialize_parsed_document(image_document).content)
        == image_document
    )

    irregular_document = parse_pdf(io.BytesIO(pdf_factory(ruled_table=True, irregular_table=True)))
    assert any(
        cell.status.value == "missing" for cell in irregular_document.pages[0].tables[0].cells
    )
    assert (
        deserialize_parsed_document(serialize_parsed_document(irregular_document).content)
        == irregular_document
    )


def test_artifact_round_trip_preserves_partial_and_failed_outcomes(pdf_factory) -> None:
    base = parse_pdf(io.BytesIO(pdf_factory(page_count=2, text="Page content")))
    failed_page = ParsedPage(
        page_number=1,
        status=ParsingStatus.FAILED,
        error_code="page_parse_failed",
        warnings=(ParsingWarning(code="page_parse_failed", message="ValueError"),),
        table_extraction_status=TableExtractionStatus.FAILED,
        table_warnings=(
            ParsingWarning(code="table_extraction_unavailable", message="page failed"),
        ),
        ocr_assessment=OCRAssessment(
            status=OCRAssessmentStatus.UNKNOWN,
            non_whitespace_text_characters=None,
            image_count=None,
            image_coverage_ratio=None,
            reason_codes=("page_parse_failed",),
        ),
    )
    partial = ParsedDocument(
        source_sha256=base.source_sha256,
        metadata=base.metadata,
        status=ParsingStatus.PARTIAL,
        pages=(failed_page, base.pages[1]),
    )
    assert deserialize_parsed_document(serialize_parsed_document(partial).content) == partial

    failed = ParsedDocument(
        source_sha256=base.source_sha256,
        metadata=base.metadata,
        status=ParsingStatus.FAILED,
        pages=(failed_page,),
    )
    assert deserialize_parsed_document(serialize_parsed_document(failed).content) == failed


def test_service_reads_artifacts_with_a_fixed_byte_bound(tmp_path, pdf_factory) -> None:
    class ReadTrackingFile:
        def __init__(self, wrapped, requests):
            self.wrapped = wrapped
            self.requests = requests

        def read(self, size=-1):
            self.requests.append(size)
            return self.wrapped.read(size)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.wrapped.close()

    class ReadTrackingStorage(LocalBlobStorage):
        requests = []

        def open(self, digest, *, max_bytes=None):
            return ReadTrackingFile(super().open(digest, max_bytes=max_bytes), self.requests)

    document = parse_pdf(io.BytesIO(pdf_factory(text="Bounded artifact read")))
    artifact = serialize_parsed_document(document)
    storage = ReadTrackingStorage(tmp_path)
    stored = storage.store(io.BytesIO(artifact.content), max_bytes=len(artifact.content))
    run = ParseRun(
        source_document_id=uuid4(),
        source_sha256=document.source_sha256,
        metadata=document.metadata,
        outcome=document.status,
        artifact_sha256=stored.sha256,
        artifact_size_bytes=stored.size_bytes,
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    service = DocumentParsingService(
        lambda: None,
        storage,
        DocumentStorageSettings(
            root=tmp_path,
            max_artifact_size_bytes=len(artifact.content),
        ),
    )

    assert service.load_artifact(run) == document
    assert storage.requests == [len(artifact.content) + 1]


def test_artifact_blob_publication_deduplicates_and_detects_corruption(tmp_path) -> None:
    storage = LocalBlobStorage(tmp_path)
    raw = b'{"schema":"2","text":"unicode: \xe2\x98\x83"}'
    first = storage.store(io.BytesIO(raw), max_bytes=len(raw))
    second = storage.store(io.BytesIO(raw), max_bytes=len(raw))
    assert first == second
    assert len(list((tmp_path / "blobs").rglob(first.sha256))) == 1
    with pytest.raises(BlobSizeLimitError):
        storage.open(first.sha256, max_bytes=len(raw) - 1)

    path = tmp_path / first.storage_key
    path.chmod(0o644)
    path.write_bytes(b"corrupted")
    with pytest.raises(BlobIntegrityError):
        storage.open(first.sha256)
    with pytest.raises(BlobNotFoundError):
        storage.open("0" * 64)
