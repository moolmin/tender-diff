"""Deterministic source-text excerpts around persisted evidence quotes.

An excerpt shows where a stored quote sits in its parsed page so reviewers can read it in
context. It locates text only; it neither verifies nor reinterprets the evidence.
"""

from typing import Literal

from pydantic import BaseModel

from app.parsing.models import ParsedPage, ParsingStatus
from app.verification.whitespace import whitespace_equivalent

ExcerptStatus = Literal[
    "at_recorded_offsets",
    "unique_text_match",
    "ambiguous_text_match",
    "quote_not_found",
    "page_failed",
    "page_unavailable",
    "parse_unavailable",
]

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


def source_excerpt(
    page: ParsedPage, quote: str, start_offset: int | None, end_offset: int | None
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
        return SourceExcerpt(status="quote_not_found")
    if text.find(quote, first + 1) != -1:
        return SourceExcerpt(status="ambiguous_text_match")
    return _window(text, first, first + len(quote), "unique_text_match")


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
