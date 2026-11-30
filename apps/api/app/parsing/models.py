"""Parser-independent, immutable PDF processing artifacts."""

import math
import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
        return self


class ParserMetadata(ParsingModel):
    parser: str
    parser_version: str
    pdfminer_version: str
    configuration: tuple[tuple[str, str | int | float | bool], ...]
    configuration_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_schema_version: str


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
