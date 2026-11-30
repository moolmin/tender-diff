import hashlib
import io
from types import SimpleNamespace

import pytest

from app.parsing import (
    BoundingBox,
    Coverage,
    GeometryMapping,
    OCRAssessmentStatus,
    ParsedPage,
    ParsedTable,
    ParsedTableCell,
    ParsingConfig,
    ParsingStatus,
    PDFParsingError,
    PDFSourceMismatchError,
    TableCellStatus,
    TableExtractionStatus,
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
    assert result.pages[0].ocr_assessment.status == OCRAssessmentStatus.LIKELY_REQUIRED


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
    assert page.ocr_assessment.status == OCRAssessmentStatus.UNKNOWN


def test_real_pdf_native_text_without_images_is_not_indicated(pdf_factory) -> None:
    page = parse_pdf(
        io.BytesIO(pdf_factory(text="Native procurement text exceeding thirty characters."))
    ).pages[0]
    assert page.ocr_assessment.status == OCRAssessmentStatus.NOT_INDICATED
    assert page.ocr_assessment.image_count == 0
    assert page.ocr_assessment.image_coverage_ratio == 0


def test_real_pdf_native_text_with_small_image_is_not_indicated(pdf_factory) -> None:
    page = parse_pdf(
        io.BytesIO(pdf_factory(text="Native tender text with a readable deadline", image=True))
    ).pages[0]
    assert page.ocr_assessment.status == OCRAssessmentStatus.NOT_INDICATED
    assert page.ocr_assessment.image_count == 1
    assert page.ocr_assessment.image_coverage_ratio < 0.25


def test_real_pdf_sparse_text_with_large_image_is_likely(pdf_factory) -> None:
    page = parse_pdf(
        io.BytesIO(pdf_factory(text="Scan", image=True, image_box=(0, 0, 600, 700)))
    ).pages[0]
    assert page.ocr_assessment.status == OCRAssessmentStatus.LIKELY_REQUIRED


def test_real_pdf_substantial_text_with_large_image_is_possible(pdf_factory) -> None:
    page = parse_pdf(
        io.BytesIO(
            pdf_factory(
                text="Native procurement text with more than thirty readable characters.",
                image=True,
                image_box=(0, 0, 600, 700),
            )
        )
    ).pages[0]
    assert page.ocr_assessment.status == OCRAssessmentStatus.POSSIBLY_REQUIRED


def test_real_pdf_blank_page_is_unknown_not_proven_blank(pdf_factory) -> None:
    page = parse_pdf(io.BytesIO(pdf_factory())).pages[0]
    assert page.status == ParsingStatus.NO_TEXT
    assert page.ocr_assessment.status == OCRAssessmentStatus.UNKNOWN


def test_real_pdf_multipage_ocr_assessments_follow_each_page_type(pdf_factory) -> None:
    page_texts = (
        "This is enough native text to confidently exceed the sparse text threshold.",
        "Scan",
        None,
    )
    page_images = (None, (0, 0, 600, 700), None)
    result = parse_pdf(
        io.BytesIO(pdf_factory(page_count=3, page_texts=page_texts, page_image_boxes=page_images))
    )
    assert [page.ocr_assessment.status for page in result.pages] == [
        OCRAssessmentStatus.NOT_INDICATED,
        OCRAssessmentStatus.LIKELY_REQUIRED,
        OCRAssessmentStatus.UNKNOWN,
    ]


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
    assert result.pages[1].ocr_assessment.status == OCRAssessmentStatus.UNKNOWN
    assert result.pages[1].ocr_assessment.image_count is None
    assert result.pages[1].ocr_assessment.image_coverage_ratio is None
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
    assert first.metadata.artifact_schema_version == "2"
    assert (
        first.metadata.configuration_fingerprint
        != parse_pdf(
            io.BytesIO(raw), config=ParsingConfig(table_strategy="text")
        ).metadata.configuration_fingerprint
    )
    assert (
        first.metadata.configuration_fingerprint
        != parse_pdf(
            io.BytesIO(raw), config=ParsingConfig(ocr_sparse_text_chars=31)
        ).metadata.configuration_fingerprint
    )
    assert first == type(first).model_validate_json(first.model_dump_json())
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


def test_table_cells_distinguish_empty_and_missing_positions() -> None:
    box = BoundingBox(x0=1, top=1, x1=2, bottom=2)
    empty = ParsedTableCell(
        row_index=0, column_index=0, text="", bounding_box=box, status=TableCellStatus.EMPTY
    )
    missing = ParsedTableCell(
        row_index=0, column_index=1, text=None, bounding_box=None, status=TableCellStatus.MISSING
    )
    assert empty.text == "" and missing.text is None


def test_table_round_trip_preserves_empty_and_missing_cell_values() -> None:
    box = BoundingBox(x0=1, top=1, x1=2, bottom=2)
    table = ParsedTable(
        page_number=1,
        table_index=0,
        bounding_box=BoundingBox(x0=0, top=0, x1=4, bottom=2),
        row_count=1,
        column_count=2,
        cells=(
            ParsedTableCell(
                row_index=0,
                column_index=0,
                text="",
                bounding_box=box,
                status=TableCellStatus.EMPTY,
            ),
            ParsedTableCell(
                row_index=0,
                column_index=1,
                text=None,
                bounding_box=None,
                status=TableCellStatus.MISSING,
            ),
        ),
    )
    page = ParsedPage(
        page_number=1,
        text="",
        status=ParsingStatus.NO_TEXT,
        tables=(table,),
        table_extraction_status=TableExtractionStatus.SUCCESS,
    )
    decoded = ParsedPage.model_validate_json(page.model_dump_json())
    assert decoded.tables[0].cells[0].text == ""
    assert decoded.tables[0].cells[1].text is None
    assert decoded == page


def test_table_models_reject_duplicate_positions_and_inconsistent_outcomes() -> None:
    box = BoundingBox(x0=0, top=0, x1=2, bottom=2)
    cell = ParsedTableCell(
        row_index=0, column_index=0, text="Value", bounding_box=box, status=TableCellStatus.TEXT
    )
    with pytest.raises(ValueError, match="unique"):
        ParsedTable(
            page_number=1,
            table_index=0,
            bounding_box=box,
            row_count=1,
            column_count=1,
            cells=(cell, cell),
        )
    with pytest.raises(ValueError, match="status must match"):
        ParsedPage(
            page_number=1,
            status=ParsingStatus.NO_TEXT,
            tables=(
                ParsedTable(
                    page_number=1,
                    table_index=0,
                    bounding_box=box,
                    row_count=1,
                    column_count=1,
                    cells=(cell,),
                ),
            ),
            table_extraction_status=TableExtractionStatus.NO_TABLES,
        )


def test_real_pdf_ruled_table_preserves_text_and_geometry(pdf_factory) -> None:
    page = parse_pdf(io.BytesIO(pdf_factory(ruled_table=True))).pages[0]
    assert page.table_extraction_status.value == "success"
    assert len(page.tables) == 1
    table = page.tables[0]
    assert table.row_count == 3
    assert table.column_count == 2
    cells = [cell for cell in table.cells if cell.text]
    assert [cell.text.strip() for cell in cells] == ["Criterion", "Score", "Quality", "30"]
    assert all(cell.bounding_box is not None for cell in cells)
    assert "Criterion" in page.text
    first = table.cells[0]
    assert first.row_index == 0 and first.column_index == 0
    assert first.bounding_box == BoundingBox(x0=72, top=192, x1=180, bottom=222)


def test_real_pdf_multiple_tables_have_stable_page_local_indexes(pdf_factory) -> None:
    raw = pdf_factory(ruled_table=True, tables_per_page=2)
    first = parse_pdf(io.BytesIO(raw))
    second = parse_pdf(io.BytesIO(raw))
    assert first == second
    assert [(table.page_number, table.table_index) for table in first.pages[0].tables] == [
        (1, 0),
        (1, 1),
    ]
    assert [cell.text for table in first.pages[0].tables for cell in table.cells].count(
        "Score"
    ) == 2
    assert first.pages[0].tables[0].bounding_box.top < first.pages[0].tables[1].bounding_box.top


def test_real_pdf_tables_on_multiple_pages_remain_independent_fragments(pdf_factory) -> None:
    result = parse_pdf(io.BytesIO(pdf_factory(page_count=2, ruled_table=True)))
    assert [
        [(table.page_number, table.table_index) for table in page.tables] for page in result.pages
    ] == [
        [(1, 0)],
        [(2, 0)],
    ]


def test_real_pdf_table_preserves_multiline_and_empty_cells(pdf_factory) -> None:
    page = parse_pdf(
        io.BytesIO(pdf_factory(ruled_table=True, multiline_cell=True, empty_table_cell=True))
    ).pages[0]
    cells = {(cell.row_index, cell.column_index): cell for cell in page.tables[0].cells}
    assert cells[(0, 0)].text == "Criterion"
    assert cells[(0, 1)].text == "Score"
    assert cells[(1, 0)].text == "Line one\nLine two"
    assert cells[(1, 1)].text == ""
    assert cells[(1, 1)].status == TableCellStatus.EMPTY
    assert cells[(1, 1)].bounding_box is not None


def test_real_pdf_irregular_table_preserves_missing_grid_positions(pdf_factory) -> None:
    table = (
        parse_pdf(io.BytesIO(pdf_factory(ruled_table=True, irregular_table=True)))
        .pages[0]
        .tables[0]
    )
    missing = [cell for cell in table.cells if cell.status == TableCellStatus.MISSING]
    assert missing
    assert all(cell.text is None and cell.bounding_box is None for cell in missing)
    assert any(cell.text == "Quality 30" for cell in table.cells)


def test_real_pdf_borderless_table_uses_explicit_text_strategy(pdf_factory) -> None:
    config = ParsingConfig(table_strategy="text", table_min_words_vertical=1)
    page = parse_pdf(io.BytesIO(pdf_factory(borderless_table=True)), config=config).pages[0]
    assert page.table_extraction_status == TableExtractionStatus.SUCCESS
    assert [cell.text for cell in page.tables[0].cells if cell.text] == [
        "Criterion",
        "Score",
        "Quality",
        "30",
    ]


def test_real_pdf_page_without_tables_reports_empty_detection(pdf_factory) -> None:
    page = parse_pdf(io.BytesIO(pdf_factory(text="No table here"))).pages[0]
    assert page.tables == ()
    assert page.table_extraction_status == TableExtractionStatus.NO_TABLES


def test_real_pdf_table_geometry_respects_media_origin_crop_and_rotation(pdf_factory) -> None:
    page = parse_pdf(
        io.BytesIO(
            pdf_factory(
                ruled_table=True,
                media_box=(10, 20, 622, 812),
                crop_box=(50, 100, 550, 700),
                rotation=90,
            )
        )
    ).pages[0]
    assert (page.width, page.height) == (792, 612)
    assert page.tables[0].bounding_box == BoundingBox(x0=510, top=52, x1=600, bottom=280)
    assert page.tables[0].cells[0].bounding_box == BoundingBox(x0=510, top=52, x1=540, bottom=160)


def test_table_settings_do_not_change_canonical_text_or_geometry(pdf_factory) -> None:
    raw = pdf_factory(ruled_table=True, text="Café tender deadline")
    enabled = parse_pdf(io.BytesIO(raw), config=ParsingConfig())
    disabled = parse_pdf(io.BytesIO(raw), config=ParsingConfig(table_extraction_enabled=False))
    strategy_changed = parse_pdf(io.BytesIO(raw), config=ParsingConfig(table_strategy="text"))
    baseline = enabled.pages[0]
    for candidate in (disabled.pages[0], strategy_changed.pages[0]):
        assert candidate.text == baseline.text
        assert candidate.spans == baseline.spans
        assert [span.geometry_mapping for span in candidate.spans] == [
            span.geometry_mapping for span in baseline.spans
        ]
        assert resolve_text_range(candidate, 0, 4) == resolve_text_range(baseline, 0, 4)


def test_nondefault_user_unit_is_explicitly_warned_without_transform(pdf_factory) -> None:
    normal = parse_pdf(io.BytesIO(pdf_factory(text="Unit"))).pages[0]
    scaled = parse_pdf(io.BytesIO(pdf_factory(text="Unit", user_unit="2"))).pages[0]
    warning = next(w for w in scaled.warnings if w.code == "unsupported_user_unit")
    assert "physical scaling is unsupported" in warning.message
    assert scaled.coordinate_frame == "pdf_user_space_top_left"
    assert scaled.width == normal.width
    assert scaled.spans == normal.spans


def test_invalid_user_unit_is_explicitly_warned(pdf_factory) -> None:
    page = parse_pdf(io.BytesIO(pdf_factory(user_unit="-1"))).pages[0]
    assert any(w.code == "unsupported_user_unit" for w in page.warnings)


def test_recoverable_table_failure_preserves_native_text(pdf_factory, monkeypatch) -> None:
    from pdfplumber.page import Page
    from pdfplumber.utils.exceptions import PdfminerException

    def fail_tables(page, table_settings=None):
        raise PdfminerException("simulated table failure")

    monkeypatch.setattr(Page, "find_tables", fail_tables)
    raw = pdf_factory(text="Native tender text")
    page = parse_pdf(io.BytesIO(raw)).pages[0]
    baseline = parse_pdf(
        io.BytesIO(raw), config=ParsingConfig(table_extraction_enabled=False)
    ).pages[0]
    assert page.text == "Native tender text"
    assert page.spans == baseline.spans
    assert page.table_extraction_status.value == "failed"
    assert page.table_warnings[0].code == "table_extraction_failed"


def test_partial_table_failure_keeps_other_detected_tables(pdf_factory, monkeypatch) -> None:
    from pdfplumber.page import Page
    from pdfplumber.utils.exceptions import PdfminerException

    class GoodTable:
        bbox = (10, 10, 20, 20)
        rows = [SimpleNamespace(cells=[(10, 10, 20, 20)])]

        def extract(self):
            return [["Value"]]

    class BrokenTable:
        bbox = (30, 10, 40, 20)

        @property
        def rows(self):
            raise PdfminerException("simulated individual table failure")

    monkeypatch.setattr(Page, "find_tables", lambda *args, **kwargs: [GoodTable(), BrokenTable()])
    page = parse_pdf(io.BytesIO(pdf_factory(text="Native text"))).pages[0]
    assert page.text == "Native text"
    assert page.table_extraction_status == TableExtractionStatus.PARTIAL
    assert len(page.tables) == 1
    assert page.table_warnings[0].code == "table_extraction_failed"


def test_unreliable_cell_geometry_retains_text_as_unavailable(pdf_factory, monkeypatch) -> None:
    from pdfplumber.page import Page

    class Table:
        bbox = (0, 0, 2, 2)
        rows = [SimpleNamespace(cells=[(float("nan"), 0, 1, 1)])]

        def extract(self):
            return [["Value"]]

    monkeypatch.setattr(Page, "find_tables", lambda *args, **kwargs: [Table()])
    cell = parse_pdf(io.BytesIO(pdf_factory())).pages[0].tables[0].cells[0]
    assert cell.text == "Value"
    assert cell.bounding_box is None
    assert cell.status == TableCellStatus.UNAVAILABLE


def test_ocr_assessment_union_clips_and_does_not_double_count() -> None:
    from app.parsing.pdfplumber_adapter import _assess_ocr

    page = SimpleNamespace(
        mediabox=(0, 0, 100, 100),
        images=[
            {"x0": -10, "top": 0, "x1": 60, "bottom": 100},
            {"x0": 40, "top": 0, "x1": 110, "bottom": 100},
        ],
    )
    result = _assess_ocr(page, "", ParsingConfig())
    assert result.status == OCRAssessmentStatus.LIKELY_REQUIRED
    assert result.image_coverage_ratio == 1
    assert result.image_count == 2


def test_sparse_text_with_small_image_keeps_ocr_assessment_unknown() -> None:
    from app.parsing.pdfplumber_adapter import _assess_ocr

    page = SimpleNamespace(
        mediabox=(0, 0, 100, 100),
        images=[{"x0": 0, "top": 0, "x1": 10, "bottom": 10}],
    )
    result = _assess_ocr(page, "", ParsingConfig())
    assert result.image_coverage_ratio == pytest.approx(0.01)
    assert result.status == OCRAssessmentStatus.UNKNOWN


@pytest.mark.parametrize(
    ("text", "image_width", "expected"),
    [
        ("x" * 29, 60, OCRAssessmentStatus.LIKELY_REQUIRED),
        ("x" * 30, 60, OCRAssessmentStatus.POSSIBLY_REQUIRED),
        ("x" * 30, 25, OCRAssessmentStatus.POSSIBLY_REQUIRED),
        ("x" * 30, 24, OCRAssessmentStatus.NOT_INDICATED),
    ],
)
def test_ocr_assessment_threshold_boundaries(text, image_width, expected) -> None:
    from app.parsing.pdfplumber_adapter import _assess_ocr

    page = SimpleNamespace(
        mediabox=(0, 0, 100, 100),
        images=[{"x0": 0, "top": 0, "x1": image_width, "bottom": 100}],
    )
    assert _assess_ocr(page, text, ParsingConfig()).status == expected


def test_invalid_image_geometry_is_unknown_not_zero_coverage() -> None:
    from app.parsing.pdfplumber_adapter import _assess_ocr

    page = SimpleNamespace(
        mediabox=(0, 0, 100, 100),
        images=[{"x0": float("nan"), "top": 0, "x1": 10, "bottom": 10}],
    )
    result = _assess_ocr(page, "Readable native text beyond threshold", ParsingConfig())
    assert result.status == OCRAssessmentStatus.UNKNOWN
    assert result.image_count is None
    assert result.image_coverage_ratio is None


def test_unavailable_image_inspection_is_unknown() -> None:
    from app.parsing.pdfplumber_adapter import _assess_ocr

    class BrokenImagePage:
        mediabox = (0, 0, 100, 100)

        @property
        def images(self):
            raise pdfplumber_adapter.pdfplumber.utils.exceptions.PdfminerException("unavailable")

    result = _assess_ocr(
        BrokenImagePage(), "Readable native text beyond threshold", ParsingConfig()
    )
    assert result.status == OCRAssessmentStatus.UNKNOWN
    assert result.image_count is None
    assert result.image_coverage_ratio is None
