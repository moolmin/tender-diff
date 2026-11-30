"""Deterministic, provenance-preserving PDF text parsing."""

from app.parsing.config import ParsingConfig
from app.parsing.models import (
    BoundingBox,
    Coverage,
    GeometryMapping,
    ParsedDocument,
    ParsedPage,
    ParserMetadata,
    ParsingStatus,
    ParsingWarning,
    RangeGeometry,
    TextSpan,
    resolve_text_range,
)
from app.parsing.pdfplumber_adapter import (
    PDFParsingError,
    PDFSizeLimitError,
    PDFSourceMismatchError,
    parse_pdf,
)

__all__ = [
    "BoundingBox",
    "Coverage",
    "GeometryMapping",
    "PDFParsingError",
    "PDFSizeLimitError",
    "PDFSourceMismatchError",
    "ParsedDocument",
    "ParsedPage",
    "ParserMetadata",
    "ParsingConfig",
    "ParsingStatus",
    "ParsingWarning",
    "RangeGeometry",
    "TextSpan",
    "parse_pdf",
    "resolve_text_range",
]
