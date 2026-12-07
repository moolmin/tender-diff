from dataclasses import replace
from uuid import uuid4

import pytest

from app.domain.models import EvidenceLocation
from app.parsing.models import (
    BoundingBox,
    GeometryMapping,
    ParsedPage,
    ParsedTable,
    ParsedTableCell,
    ParsingStatus,
    TableCellStatus,
    TableExtractionStatus,
    TextSpan,
)
from app.verification import (
    CandidateReference,
    EvidenceResolution,
    EvidenceResolutionStatus,
    ParseArtifactReference,
    SourceMatchStatus,
    VerificationInputs,
    match_evidence,
)
from app.verification.resolution import ResolvedEvidence


def make_resolved(text, quote, spans=(), *, tables=(), status=ParsingStatus.SUCCESS):
    inputs = VerificationInputs(
        extraction_run_id=uuid4(),
        extraction_artifact_sha256="a" * 64,
        document_kind="original",
        candidate=CandidateReference(
            collection="requirements", candidate_index=0, evidence_index=0
        ),
        source_document_id=uuid4(),
        source_sha256="b" * 64,
        parse_artifact=ParseArtifactReference(run_id=uuid4(), artifact_sha256="c" * 64),
    )
    page = ParsedPage(
        page_number=4,
        text=text,
        spans=spans,
        status=status,
        tables=tables,
        table_extraction_status=TableExtractionStatus.SUCCESS
        if tables
        else TableExtractionStatus.DISABLED,
        error_code="parse_error" if status == ParsingStatus.FAILED else None,
    )
    return ResolvedEvidence(
        inputs,
        EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
        evidence={"quote": quote},
        page=page,
    )


def span(start, end, mapping=GeometryMapping.SOURCE):
    return TextSpan(
        start_offset=start,
        end_offset=end,
        text="source text"[start:end],
        geometry_mapping=mapping,
        bounding_box=BoundingBox(x0=1, top=2, x1=3, bottom=4)
        if mapping == GeometryMapping.SOURCE
        else None,
    )


def test_exact_match_binds_offsets_geometry_and_all_repeated_occurrences():
    text = "source text / source text"
    parsed = make_resolved(text, "source text", (span(0, len(text[:11])),))
    result = match_evidence(parsed)
    assert result == match_evidence(parsed)
    assert result.method == "exact"
    assert result.status == SourceMatchStatus.AMBIGUOUS
    assert [loc.location for loc in result.locations] == [
        EvidenceLocation(page=4, start_offset=0, end_offset=11),
        EvidenceLocation(page=4, start_offset=14, end_offset=25),
    ]
    assert [loc.geometry_mapping for loc in result.locations] == [
        GeometryMapping.SOURCE,
        GeometryMapping.UNAVAILABLE,
    ]
    assert len(result.locations[0].bounding_boxes) == 1
    assert not result.locations[1].bounding_boxes
    assert all(
        loc.source_document_id == parsed.inputs.source_document_id for loc in result.locations
    )
    assert all(loc.parse_run_id == parsed.inputs.parse_artifact.run_id for loc in result.locations)
    assert all(loc.parse_artifact_sha256 == "c" * 64 for loc in result.locations)


@pytest.mark.parametrize(
    "mapping,expected",
    [
        (GeometryMapping.SOURCE, GeometryMapping.SOURCE),
        (GeometryMapping.SYNTHETIC, GeometryMapping.UNAVAILABLE),
        (GeometryMapping.UNAVAILABLE, GeometryMapping.UNAVAILABLE),
    ],
)
def test_geometry_is_source_only_with_complete_source_boxes(mapping, expected):
    result = match_evidence(make_resolved("source text", "source text", (span(0, 11, mapping),)))
    location = result.locations[0]
    assert location.geometry_mapping == expected
    assert bool(location.bounding_boxes) == (expected == GeometryMapping.SOURCE)


def test_partial_geometry_is_unavailable_and_unmatched_quote_is_not_matched():
    result = match_evidence(
        make_resolved(
            "source text", "source text", (span(0, 6), span(6, 11, GeometryMapping.UNAVAILABLE))
        )
    )
    assert result.locations[0].geometry_mapping == GeometryMapping.UNAVAILABLE
    assert not result.locations[0].bounding_boxes
    assert (
        match_evidence(make_resolved("source text", "missing")).status
        == SourceMatchStatus.NOT_MATCHED
    )


@pytest.mark.parametrize(
    "spans",
    [
        (span(0, 6), span(6, 11, GeometryMapping.SYNTHETIC)),
        (span(0, 6), span(7, 11)),
    ],
    ids=["synthetic-overlap", "span-gap"],
)
def test_synthetic_or_uncovered_characters_cannot_claim_source_geometry(spans):
    result = match_evidence(make_resolved("source text", "source text", spans))
    assert result.status == SourceMatchStatus.UNIQUE
    assert result.locations[0].location == EvidenceLocation(page=4, start_offset=0, end_offset=11)
    assert result.locations[0].geometry_mapping == GeometryMapping.UNAVAILABLE
    assert not result.locations[0].bounding_boxes


def test_missing_and_whitespace_only_quotes_are_unassessed():
    for quote in (None, "   "):
        assert (
            match_evidence(make_resolved("source text", quote)).status
            == SourceMatchStatus.UNASSESSED
        )


def test_table_only_quote_is_unassessed_but_canonical_duplicate_counts_once():
    cell = ParsedTableCell(
        row_index=0,
        column_index=0,
        text="in a table",
        bounding_box=BoundingBox(x0=1, top=2, x1=3, bottom=4),
        status=TableCellStatus.TEXT,
    )
    table = ParsedTable(
        page_number=4,
        table_index=0,
        bounding_box=BoundingBox(x0=0, top=0, x1=4, bottom=4),
        row_count=1,
        column_count=1,
        cells=(cell,),
    )
    table_only = match_evidence(make_resolved("", "in a table", tables=(table,)))
    assert table_only.status == SourceMatchStatus.UNASSESSED
    assert table_only.diagnostic == "table_text_unlocalized"
    duplicate = match_evidence(make_resolved("in a table", "in a table", tables=(table,)))
    assert duplicate.status == SourceMatchStatus.UNIQUE


def test_failed_or_unresolved_page_is_unassessed():
    failed = match_evidence(make_resolved("", "quote", status=ParsingStatus.FAILED))
    assert failed.status == SourceMatchStatus.UNASSESSED
    unresolved = replace(
        make_resolved("quote", "quote"),
        resolution=EvidenceResolution(status=EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE),
        page=None,
    )
    assert match_evidence(unresolved).status == SourceMatchStatus.UNASSESSED


def test_whitespace_normalized_match_preserves_quote_and_original_offsets():
    parsed = make_resolved("Supply\nshall begin", "Supply shall begin")
    result = match_evidence(parsed)
    assert result.status == SourceMatchStatus.UNIQUE
    assert result.method == "whitespace_normalized"
    location = result.locations[0].location
    assert (location.start_offset, location.end_offset) == (0, len("Supply\nshall begin"))
    assert "\n" in parsed.page.text[location.start_offset : location.end_offset]
    assert parsed.evidence["quote"] == "Supply shall begin"


def test_value_only_quotes_match_with_adjacent_punctuation():
    exact = match_evidence(make_resolved("Submission deadline: (2027-05-14).", "2027-05-14"))
    normalized = match_evidence(make_resolved("Total: USD\n5 million,", "USD 5 million"))

    assert exact.status == SourceMatchStatus.UNIQUE
    assert exact.method == "exact"
    assert normalized.status == SourceMatchStatus.UNIQUE
    assert normalized.method == "whitespace_normalized"


@pytest.mark.parametrize(
    "text,quote",
    [
        ("a\n\nb", "a b"),
        ("a\n\nb", "a\n\nb"),
        ("foobar", "foo bar"),
        ("foobar", "foo bar"),
        ("foo bar", "foobar"),
        ("cost is 6", "cost is six"),
        ("$1,000", "$1000"),
        ("a\u2028b", "a b"),
        ("a\x1fb", "a b"),
        ("a\u200bb", "a b"),
        ("paragraph ... ending", "paragraph ...; ending"),
    ],
)
def test_whitespace_match_does_not_change_tokens_or_cross_blocks(text, quote):
    assert match_evidence(make_resolved(text, quote)).status == SourceMatchStatus.NOT_MATCHED


def test_exact_and_whitespace_variant_occurrences_are_ambiguous_and_overlaps_count():
    result = match_evidence(make_resolved("foo bar / foo\nbar", "foo bar"))
    assert result.status == SourceMatchStatus.AMBIGUOUS
    assert len(result.locations) == 2
    assert result.method == "whitespace_normalized"
    overlapping = match_evidence(make_resolved("a a a", "a a"))
    assert overlapping.status == SourceMatchStatus.AMBIGUOUS
    assert len(overlapping.locations) == 2
