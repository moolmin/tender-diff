"""Deterministic source-text excerpts around persisted evidence quotes.

An excerpt shows where a stored quote sits in its parsed page so reviewers can read it in
context. It locates text only; it neither verifies nor reinterprets the evidence.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.parsing.models import ParsedPage, ParsingStatus, TableCellStatus
from app.verification.whitespace import whitespace_equivalent, whitespace_matches

ExcerptStatus = Literal[
    "at_recorded_offsets",
    "unique_text_match",
    "ambiguous_text_match",
    "quote_not_found",
    "page_failed",
    "page_unavailable",
    "parse_unavailable",
    "table_cell_match",
    "lineage_unavailable",
]

TableCellBasis = Literal["verification_lineage", "relocated"]


class TableCellExcerpt(BaseModel):
    table_index: int
    row_index: int
    column_index: int
    basis: TableCellBasis


# Enough surrounding lines to read a clause without returning the whole page.
CONTEXT_LINES = 2
MAX_CONTEXT_CHARS = 400


class SourceExcerpt(BaseModel):
    status: ExcerptStatus
    text: str | None = None
    # Quote position within `text`, so clients highlight without searching again.
    quote_start: int | None = None
    quote_end: int | None = None
    truncated_before: bool = False
    truncated_after: bool = False
    table_cell: TableCellExcerpt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def source_excerpt(
    page: ParsedPage,
    quote: str,
    start_offset: int | None,
    end_offset: int | None,
    *,
    relocate_cells: bool = False,
) -> SourceExcerpt:
    if page.status == ParsingStatus.FAILED:
        return SourceExcerpt(status="page_failed")
    text = page.text
    if (
        start_offset is not None
        and end_offset is not None
        and whitespace_equivalent(text[start_offset:end_offset], quote)
    ):
        return _window(text, start_offset, end_offset, "at_recorded_offsets")
    # Same exact-substring rule as source matching; several hits are not guessed between.
    first = text.find(quote)
    if first == -1:
        if relocate_cells and start_offset is None and end_offset is None:
            return _relocate_cell(page, quote)
        return SourceExcerpt(status="quote_not_found")
    if text.find(quote, first + 1) != -1:
        return SourceExcerpt(status="ambiguous_text_match")
    return _window(text, first, first + len(quote), "unique_text_match")


def table_cell_excerpt(
    page: ParsedPage,
    quote: str,
    table_index: int,
    row_index: int,
    column_index: int,
    start_offset: int,
    end_offset: int,
    basis: TableCellBasis,
) -> SourceExcerpt:
    cell = _cell(page, table_index, row_index, column_index)
    if cell is None or cell.text is None or end_offset > len(cell.text):
        return SourceExcerpt(status="lineage_unavailable")
    if not whitespace_equivalent(cell.text[start_offset:end_offset], quote):
        return SourceExcerpt(status="lineage_unavailable")
    excerpt = _window(cell.text, start_offset, end_offset, "table_cell_match")
    excerpt.table_cell = TableCellExcerpt(
        table_index=table_index, row_index=row_index, column_index=column_index, basis=basis
    )
    return excerpt


def _cell(page: ParsedPage, table_index: int, row_index: int, column_index: int):
    table = next((item for item in page.tables if item.table_index == table_index), None)
    if table is None:
        return None
    return next(
        (
            cell
            for cell in table.cells
            if cell.row_index == row_index
            and cell.column_index == column_index
            and cell.status == TableCellStatus.TEXT
        ),
        None,
    )


def _relocate_cell(page: ParsedPage, quote: str) -> SourceExcerpt:
    occurrences = []
    page_matches = whitespace_matches(page.text, quote)
    for table in page.tables:
        for cell in table.cells:
            if cell.status != TableCellStatus.TEXT or cell.text is None:
                continue
            for start, end in whitespace_matches(cell.text, quote):
                occurrences.append((table, cell, start, end))
    if len(page_matches) + len(occurrences) > 1:
        return SourceExcerpt(status="ambiguous_text_match")
    if not occurrences:
        return SourceExcerpt(status="quote_not_found")
    table, cell, start, end = occurrences[0]
    excerpt = _window(cell.text, start, end, "table_cell_match")
    excerpt.table_cell = TableCellExcerpt(
        table_index=table.table_index,
        row_index=cell.row_index,
        column_index=cell.column_index,
        basis="relocated",
    )
    return excerpt


def _window(text: str, start: int, end: int, status: ExcerptStatus) -> SourceExcerpt:
    before = text.rfind("\n", 0, start) + 1
    for _ in range(CONTEXT_LINES):
        if before > 0:
            before = text.rfind("\n", 0, before - 1) + 1
    after = text.find("\n", end)
    after = len(text) if after == -1 else after
    for _ in range(CONTEXT_LINES):
        if after < len(text):
            found = text.find("\n", after + 1)
            after = len(text) if found == -1 else found
    clipped_before = max(before, start - MAX_CONTEXT_CHARS)
    clipped_after = min(after, end + MAX_CONTEXT_CHARS)
    return SourceExcerpt(
        status=status,
        text=text[clipped_before:clipped_after],
        quote_start=start - clipped_before,
        quote_end=end - clipped_before,
        truncated_before=clipped_before > 0,
        truncated_after=clipped_after < len(text),
    )
