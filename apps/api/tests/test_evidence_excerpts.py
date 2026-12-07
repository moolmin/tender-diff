from app.parsing.models import (
    BoundingBox,
    ParsedPage,
    ParsedTable,
    ParsedTableCell,
    ParsingStatus,
    TableCellStatus,
    TableExtractionStatus,
)
from app.verification.excerpts import MAX_CONTEXT_CHARS, source_excerpt, table_cell_excerpt

TEXT = "Title\nl1\nl2\nSubmit by 12:00 ACST.\nl4\nl5\nl6"


def page(text=TEXT, status=ParsingStatus.SUCCESS):
    return ParsedPage(
        page_number=1,
        text="" if status == ParsingStatus.FAILED else text,
        status=status,
        error_code="parse_error" if status == ParsingStatus.FAILED else None,
    )


def highlighted(excerpt):
    return excerpt.text[excerpt.quote_start : excerpt.quote_end]


def test_recorded_offsets_win_and_window_spans_two_lines_each_side():
    start = TEXT.index("12:00")
    excerpt = source_excerpt(page(), "12:00", start, start + 5)
    assert excerpt.status == "at_recorded_offsets"
    assert excerpt.text == "l1\nl2\nSubmit by 12:00 ACST.\nl4\nl5"
    assert highlighted(excerpt) == "12:00"
    assert excerpt.truncated_before and excerpt.truncated_after


def test_stale_offsets_fall_back_to_a_unique_exact_match():
    excerpt = source_excerpt(page(), "12:00", 0, 5)
    assert excerpt.status == "unique_text_match"
    assert highlighted(excerpt) == "12:00"


def test_whitespace_matched_recorded_offsets_render_original_page_text():
    excerpt = source_excerpt(page("begin\nservice"), "begin service", 0, len("begin\nservice"))
    assert excerpt.status == "at_recorded_offsets"
    assert highlighted(excerpt) == "begin\nservice"


def test_window_stops_at_page_edges():
    excerpt = source_excerpt(page(), "Title", None, None)
    assert excerpt.text == "Title\nl1\nl2"
    assert not excerpt.truncated_before
    excerpt = source_excerpt(page(), "l6", None, None)
    assert excerpt.text == "l4\nl5\nl6"
    assert not excerpt.truncated_after


def test_unmatched_ambiguous_and_failed_pages_return_no_text():
    assert source_excerpt(page(), "missing", None, None).status == "quote_not_found"
    assert source_excerpt(page("a x a"), "a", None, None).status == "ambiguous_text_match"
    failed = source_excerpt(page(status=ParsingStatus.FAILED), "a", None, None)
    assert failed.status == "page_failed"
    assert failed.text is None


def table_page(page_number=1, cells=("Before 12:00\nACST after",)):
    parsed_cells = tuple(
        ParsedTableCell(
            row_index=0,
            column_index=index,
            text=text,
            bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
            status=TableCellStatus.TEXT,
        )
        for index, text in enumerate(cells)
    )
    return ParsedPage(
        page_number=page_number,
        text="other page text",
        status=ParsingStatus.SUCCESS,
        tables=(
            ParsedTable(
                page_number=page_number,
                table_index=0,
                bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                row_count=1,
                column_count=len(cells),
                cells=parsed_cells,
            ),
        ),
        table_extraction_status=TableExtractionStatus.SUCCESS,
    )


def test_table_cell_only_quote_is_relocated_and_highlighted():
    excerpt = source_excerpt(table_page(), "12:00 ACST", None, None, relocate_cells=True)
    assert excerpt.status == "table_cell_match"
    assert excerpt.table_cell.model_dump() == {
        "table_index": 0,
        "row_index": 0,
        "column_index": 0,
        "basis": "relocated",
    }
    assert highlighted(excerpt) == "12:00\nACST"


def test_table_cell_relocation_is_conservative_and_page_local():
    assert (
        source_excerpt(
            table_page(cells=("12:00 ACST", "12:00 ACST")),
            "12:00 ACST",
            None,
            None,
            relocate_cells=True,
        ).status
        == "ambiguous_text_match"
    )
    page_with_text_match = table_page().model_copy(update={"text": "12:00\tACST"})
    assert (
        source_excerpt(page_with_text_match, "12:00 ACST", None, None, relocate_cells=True).status
        == "ambiguous_text_match"
    )
    other_page = table_page(page_number=2)
    span_page = ParsedPage(
        page_number=1,
        text="No matching quote on this page",
        status=ParsingStatus.SUCCESS,
    )
    assert (
        source_excerpt(other_page, "12:00 ACST", None, None, relocate_cells=True).status
        == "table_cell_match"
    )
    assert (
        source_excerpt(span_page, "12:00 ACST", None, None, relocate_cells=True).status
        == "quote_not_found"
    )


def test_verified_table_cell_excerpt_requires_the_recorded_slice():
    excerpt = table_cell_excerpt(table_page(), "12:00 ACST", 0, 0, 0, 7, 17, "verification_lineage")
    assert excerpt.status == "table_cell_match"
    assert excerpt.table_cell.basis == "verification_lineage"
    assert (
        table_cell_excerpt(
            table_page(), "different quote", 0, 0, 0, 7, 17, "verification_lineage"
        ).status
        == "lineage_unavailable"
    )


def test_long_lines_are_clipped_around_the_quote():
    text = "x" * 1000 + "QUOTE" + "y" * 1000
    excerpt = source_excerpt(page(text), "QUOTE", None, None)
    assert len(excerpt.text) == 2 * MAX_CONTEXT_CHARS + 5
    assert highlighted(excerpt) == "QUOTE"
