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
    ParsedDocument,
    ParsedPage,
    ParserMetadata,
    ParsingStatus,
    ParsingWarning,
    TextSpan,
)

_CHUNK_SIZE = 64 * 1024
_ARTIFACT_SCHEMA = "1"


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
        if rotation not in {0, 90, 180, 270}:
            warnings += (
                ParsingWarning(
                    code="unsupported_rotation",
                    message="Page rotation is not a right angle; geometry is unavailable",
                ),
            )
        return ParsedPage(
            page_number=page_number,
            width=float(page.mediabox[2] - page.mediabox[0]),
            height=float(page.mediabox[3] - page.mediabox[1]),
            rotation=rotation,
            text=text,
            spans=tuple(spans),
            status=ParsingStatus.SUCCESS if text else ParsingStatus.NO_TEXT,
            warnings=warnings,
        )
    except (PDFParsingError, ValidationError):
        raise
    except (pdfplumber.utils.exceptions.PdfminerException, ValueError, KeyError, IndexError) as exc:
        return ParsedPage(
            page_number=page_number,
            status=ParsingStatus.FAILED,
            error_code="page_parse_failed",
            warnings=(ParsingWarning(code="page_parse_failed", message=type(exc).__name__),),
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
        versions = {
            "x_tolerance": settings.x_tolerance,
            "y_tolerance": settings.y_tolerance,
            "use_text_flow": settings.use_text_flow,
            "expand_ligatures": settings.expand_ligatures,
            "line_dir": settings.line_dir,
            "char_dir": settings.char_dir,
            "line_dir_render": settings.line_dir_render,
            "char_dir_render": settings.char_dir_render,
        }
        metadata = ParserMetadata(
            parser="pdfplumber",
            parser_version=pdfplumber.__version__,
            pdfminer_version=pdfminer.__version__,
            configuration=tuple((k, v) for k, v in versions.items()),
            configuration_fingerprint=settings.fingerprint(),
            artifact_schema_version=_ARTIFACT_SCHEMA,
        )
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
