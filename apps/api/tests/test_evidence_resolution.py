import hashlib
import io
from contextlib import nullcontext
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.documents.config import DocumentStorageSettings
from app.documents.storage import LocalBlobStorage
from app.domain.models import DocumentKind, ParseRun, SourceDocument
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.inputs import serialize_parsed_document
from app.extraction.models import (
    CandidateEvidenceReference,
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.service import ExtractionRun, ProcurementExtractionService
from app.parsing.artifacts import serialize_parsed_document as serialize_artifact
from app.parsing.models import (
    BoundingBox,
    OCRAssessment,
    OCRAssessmentStatus,
    ParsedTable,
    ParsedTableCell,
    ParsingStatus,
    TableCellStatus,
    TableExtractionStatus,
)
from app.parsing.pdfplumber_adapter import parse_pdf
from app.parsing.service import DocumentParsingService
from app.verification.matching import match_evidence
from app.verification.models import CandidateReference, ParseArtifactReference, VerificationInputs
from app.verification.resolution import resolve_evidence


@pytest.fixture
def case(monkeypatch, tmp_path, pdf_factory):
    from app.verification import resolution

    storage = LocalBlobStorage(tmp_path)
    pdf = pdf_factory(page_texts=("Evidence on page one", "Evidence on page two"), page_count=2)
    source_blob = storage.store(io.BytesIO(pdf), max_bytes=len(pdf))
    source = SourceDocument(
        tender_id=uuid4(),
        kind=DocumentKind.ORIGINAL,
        filename="source.pdf",
        content_sha256=source_blob.sha256,
    )
    evidence = CandidateEvidenceReference(page_number=2, quote="Evidence on page two")
    candidate = InformationCandidate(
        category=ProcurementCategory.MANDATORY_REQUIREMENT,
        name="quantity",
        status=CandidateStatus.EXTRACTED,
        extracted_value="10 units",
        evidence=(evidence,),
    )
    output = OriginalDocumentExtraction(requirements=(candidate,))
    artifact = {
        "schema_version": "1",
        "output": output.model_dump(mode="json"),
        "normalization": {
            "document_kind": "original",
            "source_document_id": str(source.id),
            "source_sha256": source.content_sha256,
            "version": "procurement-values-v1",
            "metadata": [],
            "requirements": [
                {"candidate": candidate.model_dump(mode="json"), "value": {"status": "normalized"}}
            ],
            "proposals": [],
            "instructions": [],
        },
    }
    content = canonical_artifact_bytes(artifact)
    now = datetime.now(UTC)
    extraction = ExtractionRun(
        uuid4(),
        source.id,
        source.content_sha256,
        {
            "document_kind": "original",
            "strategy": "native_pdf",
            "input_fingerprint": source.content_sha256,
            "artifact_sha256": hashlib.sha256(content).hexdigest(),
            "artifact_size_bytes": len(content),
        },
        "success",
        artifact,
        None,
        now,
        now,
    )
    document = parse_pdf(
        io.BytesIO(pdf), expected_sha256=source.content_sha256, max_bytes=len(pdf), max_pages=2
    )
    serialized = serialize_artifact(document)
    storage.store(io.BytesIO(serialized.content), max_bytes=len(serialized.content))
    parse = ParseRun(
        source_document_id=source.id,
        source_sha256=source.content_sha256,
        metadata=document.metadata,
        outcome=document.status,
        artifact_sha256=serialized.sha256,
        artifact_size_bytes=len(serialized.content),
        started_at=now,
        finished_at=now,
    )
    records = {"source": source, "extraction": extraction, "parse": parse}

    class SourceRepo:
        def __init__(self, _session):
            pass

        def get_by_id(self, key):
            return records["source"] if records["source"] and records["source"].id == key else None

    class RunRepo:
        field = ""

        def __init__(self, _session):
            pass

        def get(self, key):
            record = records[self.field]
            return record if record and record.id == key else None

    monkeypatch.setattr(resolution, "SourceDocumentRepository", SourceRepo)
    monkeypatch.setattr(
        resolution,
        "ExtractionRunRepository",
        type("ExtractionRepo", (RunRepo,), {"field": "extraction"}),
    )
    monkeypatch.setattr(
        resolution, "DocumentParseRunRepository", type("ParseRepo", (RunRepo,), {"field": "parse"})
    )

    class Sessions:
        def __call__(self):
            return nullcontext(object())

    settings = DocumentStorageSettings(_env_file=None, root=tmp_path)
    readers = {
        "session_factory": Sessions(),
        "extraction_reader": ProcurementExtractionService(Sessions(), storage, None, settings),
        "parsing_reader": DocumentParsingService(Sessions(), storage, settings),
        "storage": storage,
    }
    inputs = VerificationInputs(
        extraction_run_id=extraction.id,
        extraction_artifact_sha256=extraction.configuration["artifact_sha256"],
        document_kind="original",
        candidate=CandidateReference(
            collection="requirements", candidate_index=0, evidence_index=0
        ),
        source_document_id=source.id,
        source_sha256=source.content_sha256,
        parse_artifact=ParseArtifactReference(run_id=parse.id, artifact_sha256=serialized.sha256),
    )
    return inputs, readers, records, document


def test_resolves_selected_page_and_preserves_provenance_without_matching(case):
    inputs, readers, _, document = case
    first = resolve_evidence(inputs, **readers)
    assert first == resolve_evidence(inputs, **readers)
    assert first.resolution.status == "resolved"
    assert first.inputs == inputs
    assert first.evidence["quote"] == "Evidence on page two"
    assert first.candidate == first.normalization["candidate"]
    assert first.page == document.pages[1]
    assert not hasattr(first, "source_match")
    assert not hasattr(first, "semantic")
    assert not hasattr(first, "accepted")


@pytest.mark.parametrize(
    "change, status",
    [
        (
            {
                "candidate": CandidateReference(
                    collection="requirements", candidate_index=3, evidence_index=0
                )
            },
            "invalid_reference",
        ),
        (
            {
                "candidate": CandidateReference(
                    collection="requirements", candidate_index=0, evidence_index=2
                )
            },
            "invalid_reference",
        ),
        (
            {"candidate": CandidateReference(collection="requirements", candidate_index=0)},
            "invalid_reference",
        ),
        ({"parse_artifact": None}, "invalid_reference"),
        ({"source_document_id": uuid4()}, "artifact_unavailable"),
        ({"source_sha256": "f" * 64}, "identity_mismatch"),
        ({"extraction_artifact_sha256": "f" * 64}, "identity_mismatch"),
    ],
)
def test_invalid_inputs(case, change, status):
    inputs, readers, _, _ = case
    result = resolve_evidence(inputs.model_copy(update=change), **readers)
    assert result.resolution.status == status
    assert result.page is None


def test_missing_runs_and_cross_document_selection(case):
    inputs, readers, records, _ = case
    for field in ("extraction", "parse"):
        saved = records[field]
        records[field] = None
        assert resolve_evidence(inputs, **readers).resolution.status == "artifact_unavailable"
        records[field] = saved
    records["parse"] = records["parse"].model_copy(update={"source_document_id": uuid4()})
    assert resolve_evidence(inputs, **readers).resolution.status == "identity_mismatch"
    records["parse"] = saved
    other_source = records["source"].model_copy(update={"id": uuid4()})
    records["source"] = other_source
    selected = inputs.model_copy(update={"source_document_id": other_source.id})
    assert resolve_evidence(selected, **readers).resolution.status == "identity_mismatch"


def test_missing_artifacts(case):
    inputs, readers, records, _ = case
    run = records["extraction"]
    records["extraction"] = ExtractionRun(
        run.id,
        run.source_document_id,
        run.source_sha256,
        run.configuration,
        run.outcome,
        None,
        None,
        run.started_at,
        run.finished_at,
    )
    assert resolve_evidence(inputs, **readers).resolution.status == "artifact_unavailable"
    records["extraction"] = run
    parse = records["parse"]
    missing_digest = "e" * 64
    records["parse"] = parse.model_copy(update={"artifact_sha256": missing_digest})
    selected = inputs.model_copy(
        update={
            "parse_artifact": ParseArtifactReference(
                run_id=parse.id, artifact_sha256=missing_digest
            )
        }
    )
    assert resolve_evidence(selected, **readers).resolution.status == "artifact_unavailable"


def test_extraction_input_identity(case):
    inputs, readers, records, _ = case
    run = records["extraction"]
    records["extraction"] = ExtractionRun(
        run.id,
        run.source_document_id,
        run.source_sha256,
        {**run.configuration, "input_fingerprint": "f" * 64},
        run.outcome,
        run.result_artifact,
        None,
        run.started_at,
        run.finished_at,
    )
    assert resolve_evidence(inputs, **readers).resolution.status == "identity_mismatch"


def test_integrity_and_page_availability(case):
    inputs, readers, records, _ = case
    extraction = records["extraction"]
    changed = extraction.result_artifact.copy()
    changed["normalization"] = {**changed["normalization"], "requirements": []}
    records["extraction"] = ExtractionRun(
        extraction.id,
        extraction.source_document_id,
        extraction.source_sha256,
        extraction.configuration,
        extraction.outcome,
        changed,
        None,
        extraction.started_at,
        extraction.finished_at,
    )
    assert resolve_evidence(inputs, **readers).resolution.status == "artifact_unavailable"
    records["extraction"] = extraction
    artifact = extraction.result_artifact
    clue = artifact["output"]["requirements"][0]["evidence"][0]
    for page, status in [(3, "invalid_reference"), (None, "unsupported_source")]:
        modified = {
            **artifact,
            "output": {
                **artifact["output"],
                "requirements": [
                    {
                        **artifact["output"]["requirements"][0],
                        "evidence": [{**clue, "page_number": page}],
                    }
                ],
            },
        }
        modified["normalization"] = {
            **artifact["normalization"],
            "requirements": [
                {
                    **artifact["normalization"]["requirements"][0],
                    "candidate": modified["output"]["requirements"][0],
                }
            ],
        }
        content = canonical_artifact_bytes(modified)
        records["extraction"] = ExtractionRun(
            extraction.id,
            extraction.source_document_id,
            extraction.source_sha256,
            {
                **extraction.configuration,
                "artifact_sha256": hashlib.sha256(content).hexdigest(),
                "artifact_size_bytes": len(content),
            },
            extraction.outcome,
            modified,
            None,
            extraction.started_at,
            extraction.finished_at,
        )
        selected = inputs.model_copy(
            update={
                "extraction_artifact_sha256": records["extraction"].configuration["artifact_sha256"]
            }
        )
        assert resolve_evidence(selected, **readers).resolution.status == status


def test_explicit_run_and_parsed_input_fingerprint(case):
    inputs, readers, records, document = case
    original = records["extraction"]
    records["extraction"] = ExtractionRun(
        original.id,
        original.source_document_id,
        original.source_sha256,
        {
            **original.configuration,
            "strategy": "parsed_document",
            "parser_metadata": document.metadata.model_dump(mode="json"),
            "input_fingerprint": hashlib.sha256(
                serialize_parsed_document(document).encode()
            ).hexdigest(),
        },
        original.outcome,
        original.result_artifact,
        None,
        original.started_at,
        original.finished_at,
    )
    assert resolve_evidence(inputs, **readers).resolution.status == "resolved"
    records["extraction"] = ExtractionRun(
        original.id,
        original.source_document_id,
        original.source_sha256,
        {**records["extraction"].configuration, "input_fingerprint": "f" * 64},
        original.outcome,
        original.result_artifact,
        None,
        original.started_at,
        original.finished_at,
    )
    assert resolve_evidence(inputs, **readers).resolution.status == "identity_mismatch"
    another = records["parse"].model_copy(update={"id": uuid4()})
    records["parse"] = another
    assert resolve_evidence(inputs, **readers).resolution.status == "artifact_unavailable"


def test_unavailable_ocr_page_and_selected_parse_artifact(case):
    inputs, readers, records, document = case
    selected = records["parse"]
    unavailable_page = document.pages[1].model_copy(
        update={
            "text": "",
            "spans": (),
            "status": ParsingStatus.NO_TEXT,
            "ocr_assessment": OCRAssessment(
                status=OCRAssessmentStatus.LIKELY_REQUIRED,
                non_whitespace_text_characters=0,
                image_count=1,
                image_coverage_ratio=0.9,
                reason_codes=("image_dominant",),
            ),
        }
    )
    other_document = document.model_copy(update={"pages": (document.pages[0], unavailable_page)})
    other_artifact = serialize_artifact(other_document)
    readers["storage"].store(
        io.BytesIO(other_artifact.content), max_bytes=len(other_artifact.content)
    )
    other = selected.model_copy(
        update={
            "id": uuid4(),
            "artifact_sha256": other_artifact.sha256,
            "artifact_size_bytes": len(other_artifact.content),
        }
    )
    assert resolve_evidence(inputs, **readers).resolution.status == "resolved"
    records["parse"] = other
    selected_inputs = inputs.model_copy(
        update={
            "parse_artifact": ParseArtifactReference(
                run_id=other.id, artifact_sha256=other_artifact.sha256
            )
        }
    )
    result = resolve_evidence(selected_inputs, **readers)
    assert result.resolution.status == "resolved"
    assert result.page.status == ParsingStatus.NO_TEXT


def test_cell_match_never_searches_a_table_on_another_page(case):
    inputs, readers, records, document = case
    quote = "Evidence on page two"
    box = BoundingBox(x0=0, top=0, x1=10, bottom=10)
    cell = ParsedTableCell(
        row_index=0,
        column_index=0,
        text=quote,
        bounding_box=box,
        status=TableCellStatus.TEXT,
    )
    table = ParsedTable(
        page_number=1,
        table_index=0,
        bounding_box=box,
        row_count=1,
        column_count=1,
        cells=(cell,),
    )
    first = document.pages[0].model_copy(
        update={"tables": (table,), "table_extraction_status": TableExtractionStatus.SUCCESS}
    )
    selected = document.pages[1].model_copy(update={"text": "Other page content", "spans": ()})
    other_document = document.model_copy(update={"pages": (first, selected)})
    artifact = serialize_artifact(other_document)
    readers["storage"].store(io.BytesIO(artifact.content), max_bytes=len(artifact.content))
    parse = records["parse"].model_copy(
        update={
            "id": uuid4(),
            "artifact_sha256": artifact.sha256,
            "artifact_size_bytes": len(artifact.content),
        }
    )
    records["parse"] = parse
    selected_inputs = inputs.model_copy(
        update={
            "parse_artifact": ParseArtifactReference(
                run_id=parse.id, artifact_sha256=artifact.sha256
            )
        }
    )
    resolved = resolve_evidence(selected_inputs, **readers)
    matched = match_evidence(resolved)
    assert resolved.page.page_number == 2
    assert matched.status == "not_matched"
    assert matched.diagnostic == "quote_not_found"


def test_missing_or_corrupt_source_blob(case):
    inputs, readers, _, _ = case
    path = readers["storage"]._path_for(inputs.source_sha256)
    path.write_bytes(b"corrupt")
    assert resolve_evidence(inputs, **readers).resolution.diagnostic == "source_blob_invalid"
    path.unlink()
    assert resolve_evidence(inputs, **readers).resolution.diagnostic == "source_blob_missing"
