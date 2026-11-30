import hashlib
import io
from types import SimpleNamespace

import pytest

from app.parsing import (
    BoundingBox,
    Coverage,
    GeometryMapping,
    ParsedPage,
    ParsingConfig,
    ParsingStatus,
    PDFParsingError,
    PDFSourceMismatchError,
    TextSpan,
    parse_pdf,
    pdfplumber_adapter,
    resolve_text_range,
)


def test_no_text_document_has_physical_pages_and_source_identity(pdf_factory) -> None:
    raw = pdf_factory(page_count=2)
    stream = io.BytesIO(raw)
    result = parse_pdf(stream)

    assert result.source_sha256 == hashlib.sha256(raw).hexdigest()
    assert [page.page_number for page in result.pages] == [1, 2]
    assert all(page.status == ParsingStatus.NO_TEXT for page in result.pages)
    assert stream.closed is False
    assert stream.tell() == len(raw)


def test_image_only_pdf_is_no_text_not_scanned_classification(pdf_factory) -> None:
    result = parse_pdf(io.BytesIO(pdf_factory(image_only=True)))
    assert result.status == ParsingStatus.NO_TEXT
    assert result.pages[0].text == ""


def test_real_text_map_offsets_and_character_geometry(pdf_factory) -> None:
    result = parse_pdf(io.BytesIO(pdf_factory(text="Requirement 1: Submit two copies.")))
    page = result.pages[0]
    assert page.text == "Requirement 1: Submit two copies."
    assert (
        "".join(page.text[span.start_offset : span.end_offset] for span in page.spans) == page.text
    )
    first = page.spans[0]
    assert first.bounding_box is not None
    assert first.bounding_box.x0 == pytest.approx(72)
    assert first.bounding_box.top == pytest.approx(62.5, abs=1)
    quote = page.text.index("two copies")
    geometry = resolve_text_range(page, quote, quote + len("two copies"))
    assert geometry.coverage == Coverage.COMPLETE
    assert geometry.bounding_boxes


def test_inferred_whitespace_has_no_fabricated_geometry(pdf_factory) -> None:
    page = parse_pdf(io.BytesIO(pdf_factory(text="Repeated repeated"))).pages[0]
    assert page.text.count("Repeated") == 1
    assert page.text.count("repeated") == 1
    # The renderer marks this separator as unmapped, so no box is fabricated.
    whitespace = page.text.index(" ")
    assert page.spans[whitespace].text == " "
    assert page.spans[whitespace].bounding_box is None
    assert not any(w.code == "unmapped_text" for w in page.warnings)


def test_unicode_text_uses_python_code_point_offsets(pdf_factory) -> None:
    page = parse_pdf(io.BytesIO(pdf_factory(text="Café requirement"))).pages[0]
    assert page.text == "Café requirement"
    assert len(page.text) == 16
    assert page.text[3] == "é"
    assert page.text[page.spans[3].start_offset : page.spans[3].end_offset] == "é"


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"media_box": (10, 20, 622, 812)}, (72.0, 62.5)),
        (
            {"crop_box": (50, 100, 550, 700)},
            (72.0, 62.5),
        ),
        (
            {"media_box": (10, 20, 622, 812), "crop_box": (50, 100, 550, 700), "rotation": 90},
            (717.516, 52.0),
        ),
    ],
)
def test_pdfplumber_normalized_frame_for_boxes_and_rotation(pdf_factory, options, expected) -> None:
    page = parse_pdf(io.BytesIO(pdf_factory(text="Origin", **options))).pages[0]
    box = page.spans[0].bounding_box
    assert box is not None
    assert box.x0 == pytest.approx(expected[0], abs=0.1)
    assert box.top == pytest.approx(expected[1], abs=0.1)
    assert box.x1 <= page.width
    assert box.bottom <= page.height


def test_rotated_text_on_unrotated_page_has_plausible_native_box(pdf_factory) -> None:
    page = parse_pdf(
        io.BytesIO(pdf_factory(text="Vertical", text_matrix=(0, 1, -1, 0, 200, 300)))
    ).pages[0]
    box = next(span.bounding_box for span in page.spans if span.text == "V")
    assert box is not None
    assert box.x0 == pytest.approx(190.484, abs=0.1)
    assert box.top == pytest.approx(483.996, abs=0.1)
    assert box.x1 <= page.width
    assert box.bottom <= page.height


def test_text_map_multi_codepoint_tuple_uses_python_offsets(pdf_factory, monkeypatch) -> None:
    from pdfplumber.page import Page

    def text_map(page, **kwargs):
        char = page.chars[0]
        return SimpleNamespace(tuples=[("e\u0301", char)], as_string="e\u0301")

    monkeypatch.setattr(Page, "_get_textmap", text_map)
    page = parse_pdf(io.BytesIO(pdf_factory(text="e"))).pages[0]
    assert page.text == "e\u0301"
    assert len(page.text) == 2
    assert page.spans[0].start_offset == 0
    assert page.spans[0].end_offset == 2
    assert page.spans[0].text == page.text


def test_invalid_source_geometry_is_explicitly_unavailable(pdf_factory, monkeypatch) -> None:
    from pdfplumber.page import Page

    def invalid_geometry(page, **kwargs):
        return SimpleNamespace(tuples=[("X", {"x0": float("nan")})], as_string="X")

    monkeypatch.setattr(Page, "_get_textmap", invalid_geometry)
    page = parse_pdf(io.BytesIO(pdf_factory(text="X"))).pages[0]
    assert page.spans[0].geometry_mapping == GeometryMapping.UNAVAILABLE
    assert page.spans[0].bounding_box is None
    assert page.warnings[0].code == "geometry_unavailable"
    assert resolve_text_range(page, 0, 1).coverage == Coverage.UNAVAILABLE


def test_bounded_page_traversal_stops_after_limit_plus_one(pdf_factory, monkeypatch) -> None:
    original = pdfplumber_adapter.PDFPage.create_pages
    yielded = 0

    def counted(document):
        nonlocal yielded
        for page in original(document):
            yielded += 1
            yield page

    monkeypatch.setattr(pdfplumber_adapter.PDFPage, "create_pages", counted)
    with pytest.raises(ValueError, match="page limit"):
        parse_pdf(io.BytesIO(pdf_factory(page_count=20)), max_pages=2)
    assert yielded == 3


def test_partial_page_failure_preserves_physical_order_and_status(pdf_factory, monkeypatch) -> None:
    from pdfplumber.page import Page
    from pdfplumber.utils.exceptions import PdfminerException

    original = Page._get_textmap

    def fail_second(page, **kwargs):
        if page.page_number == 2:
            raise PdfminerException("simulated malformed page content")
        return original(page, **kwargs)

    monkeypatch.setattr(Page, "_get_textmap", fail_second)
    result = parse_pdf(io.BytesIO(pdf_factory(page_count=3, text="Requirement 1")))
    assert result.status == ParsingStatus.PARTIAL
    assert [page.page_number for page in result.pages] == [1, 2, 3]
    assert result.pages[0].status == ParsingStatus.SUCCESS
    assert result.pages[1].status == ParsingStatus.FAILED
    assert result.pages[1].text == ""
    assert result.pages[1].warnings[0].code == "page_parse_failed"
    assert result.pages[1].warnings[0].message == "PdfminerException"
    assert result.pages[2].status == ParsingStatus.SUCCESS


def test_unexpected_page_error_is_not_suppressed(pdf_factory, monkeypatch) -> None:
    from pdfplumber.page import Page

    def explode(page, **kwargs):
        raise RuntimeError("programming error")

    monkeypatch.setattr(Page, "_get_textmap", explode)
    with pytest.raises(RuntimeError, match="programming error"):
        parse_pdf(io.BytesIO(pdf_factory(text="Text")))


def test_source_identity_is_verified_and_config_fingerprint_is_stable(pdf_factory) -> None:
    raw = pdf_factory()
    expected = hashlib.sha256(raw).hexdigest()
    first = parse_pdf(io.BytesIO(raw), expected_sha256=expected)
    second = parse_pdf(io.BytesIO(raw), expected_sha256=expected)
    changed = parse_pdf(io.BytesIO(raw), config=ParsingConfig(x_tolerance=4))
    assert first == second
    assert first.metadata.configuration_fingerprint != changed.metadata.configuration_fingerprint
    with pytest.raises(PDFSourceMismatchError):
        parse_pdf(io.BytesIO(raw), expected_sha256="0" * 64)


def test_parser_consumes_from_current_position_and_enforces_limits(pdf_factory) -> None:
    raw = pdf_factory(text="Deadline: 2026-12-01")
    stream = io.BytesIO(b"ignored" + raw)
    stream.seek(len(b"ignored"))
    result = parse_pdf(stream)
    assert result.source_sha256 == hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError, match="byte limit"):
        parse_pdf(io.BytesIO(raw), max_bytes=len(raw) - 1)
    with pytest.raises(ValueError, match="page limit"):
        parse_pdf(io.BytesIO(pdf_factory(page_count=2)), max_pages=1)


def test_malformed_pdf_is_an_input_error() -> None:
    with pytest.raises(PDFParsingError):
        parse_pdf(io.BytesIO(b"not a PDF"))


def test_range_geometry_distinguishes_unmapped_content(pdf_factory) -> None:
    original = parse_pdf(io.BytesIO(pdf_factory())).pages[0]
    page = ParsedPage(
        page_number=1,
        width=original.width,
        height=original.height,
        text="A B",
        spans=(
            TextSpan(
                start_offset=0,
                end_offset=1,
                text="A",
                bounding_box=None,
                geometry_mapping=GeometryMapping.UNAVAILABLE,
            ),
            TextSpan(
                start_offset=1,
                end_offset=2,
                text=" ",
                bounding_box=None,
                geometry_mapping=GeometryMapping.SYNTHETIC,
            ),
            TextSpan(
                start_offset=2,
                end_offset=3,
                text="B",
                bounding_box=None,
                geometry_mapping=GeometryMapping.UNAVAILABLE,
            ),
        ),
        status=ParsingStatus.SUCCESS,
    )
    assert resolve_text_range(page, 0, 3).coverage == Coverage.UNAVAILABLE
    with pytest.raises(ValueError):
        resolve_text_range(page, 0, 4)
    with pytest.raises(ValueError):
        resolve_text_range(page, 2, 2)


def test_range_coverage_ignores_synthetic_separators_but_tracks_missing_source() -> None:
    box = BoundingBox(x0=1, top=1, x1=2, bottom=2)
    page = ParsedPage(
        page_number=1,
        width=10,
        height=10,
        text="A B",
        spans=(
            TextSpan(start_offset=0, end_offset=1, text="A", bounding_box=box),
            TextSpan(
                start_offset=1,
                end_offset=2,
                text=" ",
                bounding_box=None,
                geometry_mapping=GeometryMapping.SYNTHETIC,
            ),
            TextSpan(
                start_offset=2,
                end_offset=3,
                text="B",
                bounding_box=None,
                geometry_mapping=GeometryMapping.UNAVAILABLE,
            ),
        ),
        status=ParsingStatus.SUCCESS,
    )
    assert resolve_text_range(page, 0, 2).coverage == Coverage.COMPLETE
    assert resolve_text_range(page, 0, 3).coverage == Coverage.PARTIAL
    assert resolve_text_range(page, 1, 2).coverage == Coverage.UNAVAILABLE


def test_processing_models_reject_invalid_geometry_and_offsets() -> None:
    with pytest.raises(ValueError):
        BoundingBox(x0=2, top=0, x1=1, bottom=1)
    with pytest.raises(ValueError):
        TextSpan(start_offset=0, end_offset=2, text="x", bounding_box=None)
    with pytest.raises(ValueError):
        ParsedPage(
            page_number=1,
            width=10,
            height=10,
            text="x",
            spans=(
                TextSpan(
                    start_offset=0,
                    end_offset=2,
                    text="xx",
                    bounding_box=BoundingBox(x0=0, top=0, x1=1, bottom=1),
                ),
            ),
            status=ParsingStatus.SUCCESS,
        )
