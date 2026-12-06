"""Whitespace equivalence used only to locate otherwise identical source text."""

import re

_SUPPORTED_WHITESPACE = " \t\n\r\u00a0"
_WHITESPACE_PATTERN = r"[ \t\n\r\u00a0]+"
_WHITESPACE_RUN = re.compile(_WHITESPACE_PATTERN)


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(
        token for token in _WHITESPACE_RUN.split(value.strip(_SUPPORTED_WHITESPACE)) if token
    )


def whitespace_equivalent(source_slice: str, quote: str) -> bool:
    """Return whether token and whitespace runs match under the bounded source rule."""
    if _tokens(source_slice) != _tokens(quote):
        return False
    if not _tokens(quote):
        return False
    for run in _WHITESPACE_RUN.findall(source_slice):
        breaks = run.count("\n") + run.count("\r") - run.count("\r\n")
        if breaks > 1:
            return False
    return True


def whitespace_matches(text: str, quote: str) -> tuple[tuple[int, int], ...]:
    """Find all quote-equivalent ranges while preserving offsets into original text."""
    normalized_quote = quote.strip(_SUPPORTED_WHITESPACE)
    tokens = _tokens(quote)
    if not tokens:
        return ()
    pattern = re.compile(_WHITESPACE_PATTERN.join(re.escape(token) for token in tokens))
    matches = []
    for found in re.finditer(f"(?=({pattern.pattern}))", text):
        start, end = found.span(1)
        if whitespace_equivalent(text[start:end], normalized_quote):
            matches.append((start, end))
    return tuple(sorted(matches))
