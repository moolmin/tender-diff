"""Parser-independent, immutable PDF processing artifacts."""

import math
import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.parsing.config import configuration_fingerprint

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ParsingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ParsingStatus(StrEnum):
    SUCCESS = "success"
    NO_TEXT = "no_text"
    PARTIAL = "partial"
    FAILED = "failed"


class Coverage(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class GeometryMapping(StrEnum):
    SOURCE = "source"
    SYNTHETIC = "synthetic"
    UNAVAILABLE = "unavailable"


class TableExtractionStatus(StrEnum):
    DISABLED = "disabled"
    NO_TABLES = "no_tables"
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


class TableCellStatus(StrEnum):
    TEXT = "text"
    EMPTY = "empty"
    MISSING = "missing"
    UNAVAILABLE = "unavailable"


class OCRAssessmentStatus(StrEnum):
    NOT_INDICATED = "not_indicated"
    LIKELY_REQUIRED = "likely_required"
    POSSIBLY_REQUIRED = "possibly_required"
    UNKNOWN = "unknown"


class ParsedTableCell(ParsingModel):
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    text: str | None
    bounding_box: "BoundingBox | None"
    status: TableCellStatus

    @model_validator(mode="after")
    def valid_cell(self) -> "ParsedTableCell":
        if self.status == TableCellStatus.MISSING and (
            self.text is not None or self.bounding_box is not None
        ):
            raise ValueError("Missing cells cannot contain extracted data")
        if self.status == TableCellStatus.EMPTY and self.text != "":
            raise ValueError("Empty cells require an extracted empty string")
        if self.status == TableCellStatus.EMPTY and self.bounding_box is None:
            raise ValueError("Empty cells require detected source geometry")
        if self.status == TableCellStatus.TEXT and (not self.text or self.bounding_box is None):
            raise ValueError("Text cells require text and source geometry")
        if self.status == TableCellStatus.UNAVAILABLE and self.bounding_box is not None:
            raise ValueError("Unavailable cells cannot claim reliable geometry")
        return self


class ParsedTable(ParsingModel):
    page_number: int = Field(ge=1)
    table_index: int = Field(ge=0)
    bounding_box: "BoundingBox"
    row_count: int = Field(ge=1)
    column_count: int = Field(ge=1)
    cells: tuple[ParsedTableCell, ...]
    warnings: tuple["ParsingWarning", ...] = ()

    @model_validator(mode="after")
    def valid_cells(self) -> "ParsedTable":
        positions = [(c.row_index, c.column_index) for c in self.cells]
        if len(positions) != len(set(positions)) or any(
            r >= self.row_count or c >= self.column_count for r, c in positions
        ):
            raise ValueError("Table cell positions must be unique and within dimensions")
        expected_positions = {
            (row, column) for row in range(self.row_count) for column in range(self.column_count)
        }
        if set(positions) != expected_positions:
            raise ValueError("Every table grid position must be represented, including gaps")
        return self


class OCRAssessment(ParsingModel):
    status: OCRAssessmentStatus
    non_whitespace_text_characters: int | None = Field(ge=0)
    image_count: int | None = Field(ge=0)
    image_coverage_ratio: float | None = Field(ge=0, le=1)
    reason_codes: tuple[str, ...]


class ParsingWarning(ParsingModel):
    code: str
    message: str


class BoundingBox(ParsingModel):
    x0: float
    top: float
    x1: float
    bottom: float

    @model_validator(mode="after")
    def valid_box(self) -> "BoundingBox":
        values = (self.x0, self.top, self.x1, self.bottom)
        if (
            not all(math.isfinite(value) for value in values)
            or self.x1 < self.x0
            or self.bottom < self.top
        ):
            raise ValueError("Bounding box coordinates must be finite and ordered")
        return self


class TextSpan(ParsingModel):
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    text: str
    bounding_box: BoundingBox | None
    geometry_mapping: GeometryMapping = GeometryMapping.SOURCE

    @model_validator(mode="after")
    def valid_range(self) -> "TextSpan":
        if (
            self.end_offset <= self.start_offset
            or len(self.text) != self.end_offset - self.start_offset
        ):
            raise ValueError("Text span offsets must match its code-point length")
        if (self.geometry_mapping == GeometryMapping.SOURCE) != (self.bounding_box is not None):
            raise ValueError(
                "Source geometry requires a box, and non-source mappings cannot have one"
            )
        return self


class ParsedPage(ParsingModel):
    page_number: int = Field(ge=1)
    width: float | None = None
    height: float | None = None
    rotation: int | None = None
    coordinate_frame: str = "full_physical_page_top_left"
    text: str = ""
    spans: tuple[TextSpan, ...] = ()
    status: ParsingStatus
    warnings: tuple[ParsingWarning, ...] = ()
    error_code: str | None = None
    tables: tuple[ParsedTable, ...] = ()
    table_extraction_status: TableExtractionStatus = TableExtractionStatus.DISABLED
    table_warnings: tuple[ParsingWarning, ...] = ()
    ocr_assessment: OCRAssessment | None = None

    @model_validator(mode="after")
    def valid_page(self) -> "ParsedPage":
        if (self.width is None) != (self.height is None):
            raise ValueError("Page dimensions must both be present or absent")
        if self.width is not None and (
            not math.isfinite(self.width)
            or not math.isfinite(self.height)
            or self.width <= 0
            or self.height <= 0
        ):
            raise ValueError("Page dimensions must be positive and finite")
        previous = 0
        for span in self.spans:
            if (
                span.start_offset < previous
                or span.end_offset > len(self.text)
                or self.text[span.start_offset : span.end_offset] != span.text
            ):
                raise ValueError("Text spans must be ordered, non-overlapping slices of page text")
            previous = span.end_offset
        if self.status == ParsingStatus.FAILED and not self.error_code:
            raise ValueError("Failed pages require an error code")
        if self.status == ParsingStatus.FAILED and (self.text or self.spans):
            raise ValueError("Failed pages cannot present partial text as successful content")
        indexes = [t.table_index for t in self.tables]
        if any(t.page_number != self.page_number for t in self.tables) or indexes != sorted(
            set(indexes)
        ):
            raise ValueError("Tables must have ordered page-local indexes and page association")
        has_tables = bool(self.tables)
        has_table_warnings = bool(self.table_warnings)
        valid_table_outcome = {
            TableExtractionStatus.DISABLED: not has_tables and not has_table_warnings,
            TableExtractionStatus.NO_TABLES: not has_tables and not has_table_warnings,
            TableExtractionStatus.SUCCESS: has_tables and not has_table_warnings,
            TableExtractionStatus.PARTIAL: has_tables and has_table_warnings,
            TableExtractionStatus.FAILED: not has_tables and has_table_warnings,
        }[self.table_extraction_status]
        if not valid_table_outcome:
            raise ValueError("Table extraction status must match results and warnings")
        if self.status == ParsingStatus.FAILED and self.ocr_assessment is not None:
            if self.ocr_assessment.status != OCRAssessmentStatus.UNKNOWN:
                raise ValueError("Failed pages require an unknown OCR assessment")
        return self


class ParserMetadata(ParsingModel):
    parser: str
    parser_version: str
    pdfminer_version: str
    adapter_revision: str = "unknown"
    configuration: tuple[tuple[str, str | int | float | bool], ...]
    configuration_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_schema_version: str

    @model_validator(mode="after")
    def valid_configuration_fingerprint(self) -> "ParserMetadata":
        if self.configuration_fingerprint != configuration_fingerprint(self.configuration):
            raise ValueError("Parser configuration fingerprint does not match its values")
        return self


class ParsedDocument(ParsingModel):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    metadata: ParserMetadata
    status: ParsingStatus
    pages: tuple[ParsedPage, ...]
    warnings: tuple[ParsingWarning, ...] = ()

    @model_validator(mode="after")
    def valid_document(self) -> "ParsedDocument":
        if not _SHA256.fullmatch(self.source_sha256):
            raise ValueError("Source identity must be lowercase SHA-256")
        numbers = [page.page_number for page in self.pages]
        if numbers != sorted(set(numbers)):
            raise ValueError("Physical page numbers must be unique and ordered")
        failed = any(page.status == ParsingStatus.FAILED for page in self.pages)
        has_successful_page = any(page.status != ParsingStatus.FAILED for page in self.pages)
        if failed:
            expected = ParsingStatus.PARTIAL if has_successful_page else ParsingStatus.FAILED
            if self.status != expected:
                raise ValueError("Document status must reflect failed page results")
        else:
            has_text = any(page.text for page in self.pages)
            expected = ParsingStatus.SUCCESS if has_text else ParsingStatus.NO_TEXT
            if self.status != expected:
                raise ValueError("Document status must reflect extracted page text")
        return self


class RangeGeometry(ParsingModel):
    coverage: Coverage
    bounding_boxes: tuple[BoundingBox, ...]


def resolve_text_range(page: ParsedPage, start_offset: int, end_offset: int) -> RangeGeometry:
    """Return available source boxes for a valid non-empty page-local text range."""
    if start_offset < 0 or end_offset <= start_offset or end_offset > len(page.text):
        raise ValueError("Range must be a non-empty slice within page text")
    relevant = [
        s for s in page.spans if s.start_offset < end_offset and s.end_offset > start_offset
    ]
    source_spans = [s for s in relevant if s.geometry_mapping != GeometryMapping.SYNTHETIC]
    requested_source_units = sum(
        max(0, min(end_offset, s.end_offset) - max(start_offset, s.start_offset))
        for s in source_spans
    )
    covered = sum(
        max(0, min(end_offset, s.end_offset) - max(start_offset, s.start_offset))
        for s in source_spans
        if s.bounding_box
    )
    boxes = tuple(s.bounding_box for s in relevant if s.bounding_box)
    coverage = (
        Coverage.UNAVAILABLE
        if not requested_source_units
        else Coverage.COMPLETE
        if covered == requested_source_units
        else Coverage.UNAVAILABLE
        if not covered
        else Coverage.PARTIAL
    )
    return RangeGeometry(coverage=coverage, bounding_boxes=boxes)
