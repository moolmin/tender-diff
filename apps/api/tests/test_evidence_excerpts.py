from app.parsing.models import ParsedPage, ParsingStatus
from app.verification.excerpts import MAX_CONTEXT_CHARS, source_excerpt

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


def test_table_cell_only_quote_is_not_relocated_into_page_text():
    assert (
        source_excerpt(page("other page text"), "quote from table cell", None, None).status
        == "quote_not_found"
    )


def test_long_lines_are_clipped_around_the_quote():
    text = "x" * 1000 + "QUOTE" + "y" * 1000
    excerpt = source_excerpt(page(text), "QUOTE", None, None)
    assert len(excerpt.text) == 2 * MAX_CONTEXT_CHARS + 5
    assert highlighted(excerpt) == "QUOTE"
