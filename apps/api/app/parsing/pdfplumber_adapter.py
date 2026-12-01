"""The only module that depends on pdfplumber's private text-map API."""

import hashlib
import math
import tempfile
from typing import BinaryIO

import pdfminer
import pdfplumber
from pdfminer.pdfpage import PDFPage
from pdfplumber.page import Page
from pydantic import ValidationError

from app.parsing.config import ParsingConfig
from app.parsing.models import (
    BoundingBox,
    GeometryMapping,
    OCRAssessment,
    OCRAssessmentStatus,
    ParsedDocument,
    ParsedPage,
    ParsedTable,
    ParsedTableCell,
    ParserMetadata,
    ParsingStatus,
    ParsingWarning,
    TableCellStatus,
    TableExtractionStatus,
    TextSpan,
)

_CHUNK_SIZE = 64 * 1024
_ARTIFACT_SCHEMA = "2"
_ADAPTER_REVISION = "1"


class PDFParsingError(ValueError):
    """Input cannot be parsed as a supported unencrypted PDF."""


class PDFSourceMismatchError(ValueError):
    """The computed source identity differs from an expected content digest."""


class PDFSizeLimitError(ValueError):
    """The bounded source exceeds the configured parsing size."""


def _geometry(char: dict) -> BoundingBox | None:
    try:
        # pdfplumber already normalizes character boxes to the MediaBox frame,
        # including its origin and page rotation; a second transform is wrong.
        x0, top = float(char["x0"]), float(char["top"])
        x1, bottom = float(char["x1"]), float(char["bottom"])
        if not all(math.isfinite(v) for v in (x0, x1, top, bottom)):
            return None
        return BoundingBox(x0=x0, top=top, x1=x1, bottom=bottom)
    except (KeyError, TypeError, ValueError, ValidationError):
        return None


def _box(values) -> BoundingBox | None:
    try:
        x0, top, x1, bottom = map(float, values)
        return BoundingBox(x0=x0, top=top, x1=x1, bottom=bottom)
    except (TypeError, ValueError, ValidationError):
        return None


def _union_area(boxes: list[BoundingBox]) -> float:
    # Sweep disjoint x intervals so overlapping image objects count once.
    xs = sorted({v for b in boxes for v in (b.x0, b.x1)})
    area = 0.0
    for left, right in zip(xs, xs[1:], strict=False):
        intervals = sorted((b.top, b.bottom) for b in boxes if b.x0 < right and b.x1 > left)
        end = None
        height = 0.0
        for top, bottom in intervals:
            if end is None or top > end:
                height += bottom - top
                end = bottom
            elif bottom > end:
                height += bottom - end
                end = bottom
        area += (right - left) * height
    return area


def _assess_ocr(page: Page, text: str, config: ParsingConfig) -> OCRAssessment:
    chars = sum(not char.isspace() for char in text)
    try:
        width = float(page.mediabox[2] - page.mediabox[0])
        height = float(page.mediabox[3] - page.mediabox[1])
        if not math.isfinite(width * height) or width <= 0 or height <= 0:
            raise ValueError
        frame = BoundingBox(x0=0, top=0, x1=width, bottom=height)
        images = page.images
        boxes = []
        for image in images:
            raw = _box((image["x0"], image["top"], image["x1"], image["bottom"]))
            if raw is None:
                raise ValueError
            clipped = _box(
                (
                    max(frame.x0, raw.x0),
                    max(frame.top, raw.top),
                    min(frame.x1, raw.x1),
                    min(frame.bottom, raw.bottom),
                )
            )
            if clipped and clipped.x1 > clipped.x0 and clipped.bottom > clipped.top:
                boxes.append(clipped)
        coverage = min(1.0, _union_area(boxes) / (width * height))
        if chars < config.ocr_sparse_text_chars and coverage >= config.ocr_large_image_coverage:
            status, reasons = (
                OCRAssessmentStatus.LIKELY_REQUIRED,
                ("sparse_text", "large_image_coverage"),
            )
        elif coverage >= config.ocr_mixed_image_coverage:
            status, reasons = OCRAssessmentStatus.POSSIBLY_REQUIRED, ("substantial_image_coverage",)
        elif chars < config.ocr_sparse_text_chars:
            status, reasons = (
                OCRAssessmentStatus.UNKNOWN,
                ("insufficient_text", "no_substantial_image_coverage"),
            )
        else:
            status, reasons = (
                OCRAssessmentStatus.NOT_INDICATED,
                ("native_text_or_low_image_coverage",),
            )
        return OCRAssessment(
            status=status,
            non_whitespace_text_characters=chars,
            image_count=len(images),
            image_coverage_ratio=coverage,
            reason_codes=reasons,
        )
    except (
        pdfplumber.utils.exceptions.PdfminerException,
        KeyError,
        TypeError,
        ValueError,
        ValidationError,
    ):
        return OCRAssessment(
            status=OCRAssessmentStatus.UNKNOWN,
            non_whitespace_text_characters=chars,
            image_count=None,
            image_coverage_ratio=None,
            reason_codes=("image_geometry_unavailable",),
        )


def _extract_tables(page: Page, page_number: int, config: ParsingConfig):
    if not config.table_extraction_enabled:
        return (), TableExtractionStatus.DISABLED, ()
    try:
        found = page.find_tables(
            table_settings={
                "vertical_strategy": config.table_strategy,
                "horizontal_strategy": config.table_strategy,
                "snap_tolerance": config.table_snap_tolerance,
                "join_tolerance": config.table_join_tolerance,
                "intersection_tolerance": config.table_intersection_tolerance,
                "edge_min_length": config.table_edge_min_length,
                "min_words_vertical": config.table_min_words_vertical,
                "min_words_horizontal": config.table_min_words_horizontal,
                "text_x_tolerance": config.x_tolerance,
                "text_y_tolerance": config.y_tolerance,
            }
        )
        output = []
        warnings = []
        for index, table in enumerate(
            sorted(found, key=lambda t: (t.bbox[1], t.bbox[0], t.bbox[3], t.bbox[2]))
        ):
            try:
                rows, values = table.rows, table.extract()
                cells = []
                columns = max((len(row.cells) for row in rows), default=0)
                for ri, row in enumerate(rows):
                    for ci in range(columns):
                        raw = row.cells[ci] if ci < len(row.cells) else None
                        value = (
                            values[ri][ci] if ri < len(values) and ci < len(values[ri]) else None
                        )
                        box = _box(raw) if raw is not None else None
                        state = (
                            TableCellStatus.MISSING
                            if raw is None
                            else TableCellStatus.UNAVAILABLE
                            if box is None
                            else TableCellStatus.EMPTY
                            if value == ""
                            else TableCellStatus.TEXT
                        )
                        cells.append(
                            ParsedTableCell(
                                row_index=ri,
                                column_index=ci,
                                text=value if value is not None else None,
                                bounding_box=box,
                                status=state,
                            )
                        )
                box = _box(table.bbox)
                if box is None or not rows or not columns:
                    raise ValueError("invalid table geometry")
                output.append(
                    ParsedTable(
                        page_number=page_number,
                        table_index=index,
                        bounding_box=box,
                        row_count=len(rows),
                        column_count=columns,
                        cells=tuple(cells),
                    )
                )
            except (
                pdfplumber.utils.exceptions.PdfminerException,
                ValueError,
                KeyError,
                IndexError,
                ValidationError,
            ) as exc:
                warnings.append(
                    ParsingWarning(code="table_extraction_failed", message=type(exc).__name__)
                )
        return (
            tuple(output),
            TableExtractionStatus.PARTIAL
            if warnings and output
            else TableExtractionStatus.FAILED
            if warnings
            else TableExtractionStatus.SUCCESS
            if output
            else TableExtractionStatus.NO_TABLES,
            tuple(warnings),
        )
    except (
        pdfplumber.utils.exceptions.PdfminerException,
        ValueError,
        KeyError,
        IndexError,
        ValidationError,
    ) as exc:
        return (
            (),
            TableExtractionStatus.FAILED,
            (ParsingWarning(code="table_extraction_failed", message=type(exc).__name__),),
        )


def _parse_page(page: Page, page_number: int, config: ParsingConfig) -> ParsedPage:
    try:
        # pdfplumber 0.11.11 exposes this as private; text and geometry must come
        # from the same tuples because layout can add unmapped code points.
        text_map = page._get_textmap(
            layout=False,
            x_tolerance=config.x_tolerance,
            y_tolerance=config.y_tolerance,
            use_text_flow=config.use_text_flow,
            expand_ligatures=config.expand_ligatures,
            line_dir=config.line_dir,
            char_dir=config.char_dir,
            line_dir_render=config.line_dir_render,
            char_dir_render=config.char_dir_render,
        )
        tuples = text_map.tuples
        text = text_map.as_string
        if "".join(unit for unit, _ in tuples) != text:
            raise PDFParsingError("pdfplumber text map does not align with rendered text")
        spans: list[TextSpan] = []
        offset = 0
        for unit, char in tuples:
            # A tuple may contain multiple Unicode code points for one glyph.
            box = _geometry(char) if char is not None else None
            mapping = (
                GeometryMapping.SOURCE
                if box is not None
                else GeometryMapping.UNAVAILABLE
                if char is not None or not unit.isspace()
                else GeometryMapping.SYNTHETIC
            )
            spans.append(
                TextSpan(
                    start_offset=offset,
                    end_offset=offset + len(unit),
                    text=unit,
                    bounding_box=box,
                    geometry_mapping=mapping,
                )
            )
            offset += len(unit)
        warnings = ()
        if any(span.geometry_mapping == GeometryMapping.UNAVAILABLE for span in spans):
            warnings = (
                ParsingWarning(
                    code="geometry_unavailable",
                    message="Some rendered text has no reliable source geometry",
                ),
            )
        rotation = int(page.rotation or 0) % 360
        coordinate_frame = "full_physical_page_top_left"
        if rotation not in {0, 90, 180, 270}:
            warnings += (
                ParsingWarning(
                    code="unsupported_rotation",
                    message="Page rotation is not a right angle; geometry is unavailable",
                ),
            )
        raw_user_unit = page.page_obj.attrs.get("UserUnit", 1)
        try:
            user_unit = float(raw_user_unit)
        except (TypeError, ValueError):
            user_unit = math.nan
        if not math.isfinite(user_unit) or user_unit <= 0 or user_unit != 1:
            coordinate_frame = "pdf_user_space_top_left"
            warnings += (
                ParsingWarning(
                    code="unsupported_user_unit",
                    message=(
                        "Geometry remains in PDF user-space units; physical scaling is unsupported"
                    ),
                ),
            )
        tables, table_status, table_warnings = _extract_tables(page, page_number, config)
        assessment = _assess_ocr(page, text, config)
        return ParsedPage(
            page_number=page_number,
            width=float(page.mediabox[2] - page.mediabox[0]),
            height=float(page.mediabox[3] - page.mediabox[1]),
            rotation=rotation,
            coordinate_frame=coordinate_frame,
            text=text,
            spans=tuple(spans),
            status=ParsingStatus.SUCCESS if text else ParsingStatus.NO_TEXT,
            warnings=warnings,
            tables=tables,
            table_extraction_status=table_status,
            table_warnings=table_warnings,
            ocr_assessment=assessment,
        )
    except (PDFParsingError, ValidationError):
        raise
    except (pdfplumber.utils.exceptions.PdfminerException, ValueError, KeyError, IndexError) as exc:
        return ParsedPage(
            page_number=page_number,
            status=ParsingStatus.FAILED,
            error_code="page_parse_failed",
            warnings=(ParsingWarning(code="page_parse_failed", message=type(exc).__name__),),
            table_extraction_status=TableExtractionStatus.FAILED,
            table_warnings=(
                ParsingWarning(code="table_extraction_unavailable", message="page parsing failed"),
            ),
            ocr_assessment=OCRAssessment(
                status=OCRAssessmentStatus.UNKNOWN,
                non_whitespace_text_characters=None,
                image_count=None,
                image_coverage_ratio=None,
                reason_codes=("page_parse_failed",),
            ),
        )


def parse_pdf(
    source: BinaryIO,
    *,
    expected_sha256: str | None = None,
    max_bytes: int = 25 * 1024 * 1024,
    max_pages: int = 300,
    config: ParsingConfig | None = None,
) -> ParsedDocument:
    """Parse caller-owned bytes without closing them; consume from current offset to EOF."""
    if max_bytes <= 0 or max_pages <= 0:
        raise ValueError("Parsing limits must be positive")
    settings = config or ParsingConfig()
    digest = hashlib.sha256()
    size = 0
    with tempfile.TemporaryFile(mode="w+b") as staged:
        while True:
            chunk = source.read(min(_CHUNK_SIZE, max_bytes - size + 1))
            if not isinstance(chunk, bytes):
                raise PDFParsingError("Source stream must return bytes")
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise PDFSizeLimitError(f"PDF exceeds {max_bytes}-byte limit")
            staged.write(chunk)
            digest.update(chunk)
        source_sha256 = digest.hexdigest()
        if expected_sha256 is not None and expected_sha256 != source_sha256:
            raise PDFSourceMismatchError("Computed PDF identity does not match expected digest")
        staged.seek(0)
        try:
            document = pdfplumber.open(staged, password="")
        except (pdfplumber.utils.exceptions.PdfminerException, ValueError, OSError) as exc:
            raise PDFParsingError("PDF is malformed, encrypted, or unsupported") from exc
        pages: list[ParsedPage] = []
        created_pages: list[Page] = []
        try:
            # pdfplumber's document.pages property eagerly caches every page;
            # walk pdfminer page objects directly so the configured bound is real.
            for number, page_object in enumerate(PDFPage.create_pages(document.doc), start=1):
                if number > max_pages:
                    raise PDFSizeLimitError(f"PDF exceeds {max_pages}-page limit")
                page = Page(document, page_object, page_number=number)
                created_pages.append(page)
                pages.append(_parse_page(page, number, settings))
        finally:
            for page in created_pages:
                page.close()
            # document.close() accesses .pages and would enumerate the whole file.
            document.flush_cache()
        metadata = parser_metadata(settings)
        failed = any(page.status == ParsingStatus.FAILED for page in pages)
        status = (
            ParsingStatus.PARTIAL
            if failed and any(page.status != ParsingStatus.FAILED for page in pages)
            else ParsingStatus.FAILED
            if failed
            else ParsingStatus.SUCCESS
            if any(p.text for p in pages)
            else ParsingStatus.NO_TEXT
        )
        return ParsedDocument(
            source_sha256=source_sha256, metadata=metadata, status=status, pages=tuple(pages)
        )


def parser_metadata(settings: ParsingConfig) -> ParserMetadata:
    versions = {
        "x_tolerance": settings.x_tolerance,
        "y_tolerance": settings.y_tolerance,
        "use_text_flow": settings.use_text_flow,
        "expand_ligatures": settings.expand_ligatures,
        "line_dir": settings.line_dir,
        "char_dir": settings.char_dir,
        "line_dir_render": settings.line_dir_render,
        "char_dir_render": settings.char_dir_render,
        "table_strategy": settings.table_strategy,
        "table_extraction_enabled": settings.table_extraction_enabled,
        "table_snap_tolerance": settings.table_snap_tolerance,
        "table_join_tolerance": settings.table_join_tolerance,
        "table_intersection_tolerance": settings.table_intersection_tolerance,
        "table_edge_min_length": settings.table_edge_min_length,
        "table_min_words_vertical": settings.table_min_words_vertical,
        "table_min_words_horizontal": settings.table_min_words_horizontal,
        "ocr_sparse_text_chars": settings.ocr_sparse_text_chars,
        "ocr_large_image_coverage": settings.ocr_large_image_coverage,
        "ocr_mixed_image_coverage": settings.ocr_mixed_image_coverage,
    }
    return ParserMetadata(
        parser="pdfplumber",
        parser_version=pdfplumber.__version__,
        pdfminer_version=pdfminer.__version__,
        adapter_revision=_ADAPTER_REVISION,
        configuration=tuple(versions.items()),
        configuration_fingerprint=settings.fingerprint(),
        artifact_schema_version=_ARTIFACT_SCHEMA,
    )
