"""Prepare the shared PDF and parsed-document extraction inputs."""

import hashlib
import json
import time
from dataclasses import dataclass
from io import BytesIO

from app.extraction.provider import PdfExtractionInput, TextExtractionInput
from app.parsing.config import ParsingConfig
from app.parsing.models import ParsedDocument
from app.parsing.pdfplumber_adapter import (
    PDFParsingError,
    PDFSizeLimitError,
    PDFSourceMismatchError,
    parse_pdf,
)

SERIALIZATION_VERSION = "parsed-document-input-v1"


class InputPreparationError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class PreparedExtractionInput:
    input: PdfExtractionInput | TextExtractionInput
    duration_seconds: float
    parsed_document: ParsedDocument | None = None

    @property
    def fingerprint(self) -> str:
        content = (
            self.input.content
            if isinstance(self.input, PdfExtractionInput)
            else self.input.text.encode()
        )
        return hashlib.sha256(content).hexdigest()

    def experiment_metadata(self) -> dict | None:
        document = self.parsed_document
        if document is None:
            return None
        return {
            "duration_seconds": self.duration_seconds,
            "metadata": document.metadata.model_dump(mode="json"),
            "status": document.status.value,
            "page_coverage": {
                "represented_pages": len(document.pages),
                "text_pages": sum(bool(page.text) for page in document.pages),
                "failed_pages": [
                    page.page_number for page in document.pages if page.status.value == "failed"
                ],
                "page_assessments": [
                    {
                        "physical_page": page.page_number,
                        "status": page.status.value,
                        "table_status": page.table_extraction_status.value,
                        "ocr_assessment": page.ocr_assessment.status.value
                        if page.ocr_assessment
                        else "unknown",
                    }
                    for page in document.pages
                ],
            },
            "prepared_sha256": hashlib.sha256(
                serialize_parsed_document(document).encode()
            ).hexdigest(),
        }


def serialize_parsed_document(document: ParsedDocument) -> str:
    """Serialize parser output without adding semantic interpretations or OCR text."""
    pages = []
    for page in document.pages:
        pages.append(
            {
                "physical_page": page.page_number,
                "status": page.status.value,
                "canonical_text": page.text if page.status.value != "failed" else None,
                "text_available": bool(page.text) and page.status.value != "failed",
                "tables": [
                    {
                        "table_index": table.table_index + 1,
                        "status": page.table_extraction_status.value,
                        "cells": [
                            {
                                "row": cell.row_index + 1,
                                "column": cell.column_index + 1,
                                "status": cell.status.value,
                                "text": cell.text,
                            }
                            for cell in table.cells
                        ],
                    }
                    for table in page.tables
                ],
                "table_content_unavailable": page.table_extraction_status.value
                in {"failed", "partial"},
                "ocr_assessment": page.ocr_assessment.status.value
                if page.ocr_assessment
                else "unknown",
            }
        )
    return json.dumps(
        {
            "format": SERIALIZATION_VERSION,
            "source_sha256": document.source_sha256,
            "document_status": document.status.value,
            "pages": pages,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def prepare_extraction_input(
    strategy: str,
    content: bytes,
    expected_sha256: str,
    filename: str,
    parsing_config: ParsingConfig | None = None,
    *,
    max_bytes: int = 25 * 1024 * 1024,
    max_pages: int = 300,
) -> PreparedExtractionInput:
    if hashlib.sha256(content).hexdigest() != expected_sha256:
        raise InputPreparationError("source_integrity_failure")
    if strategy == "native_pdf":
        if not content.startswith(b"%PDF-"):
            raise InputPreparationError("source_is_not_pdf")
        return PreparedExtractionInput(
            PdfExtractionInput(filename=filename, content=content), duration_seconds=0.0
        )
    if strategy != "parsed_document":
        raise InputPreparationError("invalid_strategy")
    started = time.monotonic()
    try:
        document = parse_pdf(
            BytesIO(content),
            expected_sha256=expected_sha256,
            max_bytes=max_bytes,
            max_pages=max_pages,
            config=parsing_config,
        )
    except PDFSourceMismatchError as exc:
        raise InputPreparationError("source_integrity_failure") from exc
    except PDFSizeLimitError as exc:
        raise InputPreparationError("source_size_limit_exceeded") from exc
    except PDFParsingError as exc:
        raise InputPreparationError("unsupported_document_input") from exc
    except Exception as exc:
        raise InputPreparationError("parsing_failure") from exc
    prepared = serialize_parsed_document(document)
    return PreparedExtractionInput(
        TextExtractionInput(text=prepared),
        duration_seconds=time.monotonic() - started,
        parsed_document=document,
    )
