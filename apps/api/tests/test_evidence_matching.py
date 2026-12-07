from dataclasses import replace
from uuid import uuid4

import pytest

from app.domain.models import EvidenceLocation
from app.parsing.models import (
    BoundingBox,
    GeometryMapping,
    OCRAssessment,
    OCRAssessmentStatus,
    ParsedPage,
    ParsedTable,
    ParsedTableCell,
    ParsingStatus,
    ParsingWarning,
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
from app.verification.models import SourceMatch, VerifiedLocation
from app.verification.resolution import ResolvedEvidence


def make_resolved(
    text,
    quote,
    spans=(),
    *,
    tables=(),
    status=ParsingStatus.SUCCESS,
    table_status=None,
    ocr_status=None,
):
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
        table_extraction_status=table_status
        or (TableExtractionStatus.SUCCESS if tables else TableExtractionStatus.DISABLED),
        table_warnings=(ParsingWarning(code="table_error", message="failed"),)
        if table_status in {TableExtractionStatus.FAILED, TableExtractionStatus.PARTIAL}
        else (),
        ocr_assessment=(
            OCRAssessment(
                status=ocr_status,
                non_whitespace_text_characters=None,
                image_count=None,
                image_coverage_ratio=None,
                reason_codes=(),
            )
            if ocr_status is not None
            else None
        ),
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


def test_synthetic_whitespace_keeps_v2_page_geometry_unavailable():
    text = "source text"
    spans = (span(0, 6), span(6, 7, GeometryMapping.SYNTHETIC), span(7, 11))
    location = match_evidence(make_resolved(text, text, spans)).locations[0]

    # The v2 cursor required every overlapping span, including whitespace, to be source-backed.
    v2_geometry_mapping = GeometryMapping.UNAVAILABLE
    v2_bounding_boxes = ()
    assert location.geometry_mapping == v2_geometry_mapping
    assert location.bounding_boxes == v2_bounding_boxes


@pytest.mark.parametrize(
    "whitespace_mapping", [GeometryMapping.SYNTHETIC, GeometryMapping.UNAVAILABLE]
)
def test_page_and_cell_duplicate_preserves_v2_page_text_match(whitespace_mapping):
    text = "source text"
    page_spans = (
        TextSpan(
            start_offset=0,
            end_offset=6,
            text="source",
            geometry_mapping=GeometryMapping.SOURCE,
            bounding_box=BoundingBox(x0=1, top=1, x1=3, bottom=2),
        ),
        TextSpan(
            start_offset=6,
            end_offset=7,
            text=" ",
            geometry_mapping=whitespace_mapping,
            bounding_box=None,
        ),
        TextSpan(
            start_offset=7,
            end_offset=11,
            text="text",
            geometry_mapping=GeometryMapping.SOURCE,
            bounding_box=BoundingBox(x0=1, top=1, x1=3, bottom=2),
        ),
    )
    cell = ParsedTableCell(
        row_index=0,
        column_index=0,
        text=text,
        bounding_box=BoundingBox(x0=0, top=0, x1=4, bottom=3),
        status=TableCellStatus.TEXT,
    )
    table = ParsedTable(
        page_number=4,
        table_index=0,
        bounding_box=BoundingBox(x0=0, top=0, x1=20, bottom=4),
        row_count=1,
        column_count=1,
        cells=(cell,),
    )
    resolved = make_resolved(text, text, page_spans, tables=(table,))
    inputs = resolved.inputs
    actual = match_evidence(resolved)
    page_only = match_evidence(
        replace(
            resolved,
            page=resolved.page.model_copy(
                update={"tables": (), "table_extraction_status": TableExtractionStatus.DISABLED}
            ),
        )
    )

    # This is the v2 page-text result for the same occurrence and span geometry.
    v2_expected = SourceMatch(
        status=SourceMatchStatus.UNIQUE,
        locations=(
            VerifiedLocation(
                source_document_id=inputs.source_document_id,
                parse_run_id=inputs.parse_artifact.run_id,
                parse_artifact_sha256=inputs.parse_artifact.artifact_sha256,
                location=EvidenceLocation(page=4, start_offset=0, end_offset=11),
                geometry_mapping=GeometryMapping.UNAVAILABLE,
            ),
        ),
        method="exact",
    )
    assert actual == v2_expected
    assert actual == page_only

    outside_cell = cell.model_copy(
        update={"bounding_box": BoundingBox(x0=10, top=1, x1=14, bottom=2)}
    )
    unmatched_table = table.model_copy(update={"cells": (outside_cell,)})
    ambiguous = match_evidence(make_resolved(text, text, page_spans, tables=(unmatched_table,)))
    assert ambiguous.status == SourceMatchStatus.AMBIGUOUS
    assert [location.representation for location in ambiguous.locations] == [
        "page_text",
        "table_cell",
    ]


def test_missing_and_whitespace_only_quotes_are_unassessed():
    for quote in (None, "   "):
        assert (
            match_evidence(make_resolved("source text", quote)).status
            == SourceMatchStatus.UNASSESSED
        )


def test_table_only_quote_is_located_and_page_duplicate_counts_once():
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
    assert table_only.status == SourceMatchStatus.UNIQUE
    assert table_only.locations[0].representation == "table_cell"
    cell = ParsedTableCell(
        row_index=0,
        column_index=0,
        text="in a table",
        bounding_box=cell.bounding_box,
        status=TableCellStatus.TEXT,
    )
    table = ParsedTable(**(table.model_dump() | {"cells": (cell,)}))
    table_only = match_evidence(make_resolved("elsewhere", "in a table", tables=(table,)))
    assert table_only.status == SourceMatchStatus.UNIQUE
    assert table_only.locations[0].representation == "table_cell"
    assert table_only.locations[0].location.start_offset is None
    assert table_only.locations[0].table_cell.start_offset == 0
    page_span = TextSpan(
        start_offset=0,
        end_offset=10,
        text="in a table",
        geometry_mapping=GeometryMapping.SOURCE,
        bounding_box=cell.bounding_box,
    )
    duplicate = match_evidence(
        make_resolved("in a table", "in a table", (page_span,), tables=(table,))
    )
    assert duplicate.status == SourceMatchStatus.UNIQUE


def test_empty_page_without_text_cells_is_unassessed():
    result = match_evidence(make_resolved("", "in a table", status=ParsingStatus.NO_TEXT))
    assert result.status == SourceMatchStatus.UNASSESSED
    assert result.diagnostic == "page_text_unavailable"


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


def _table_cell(text, row=0, column=0, box=None, status=TableCellStatus.TEXT):
    return ParsedTableCell(
        row_index=row,
        column_index=column,
        text=text,
        bounding_box=box or BoundingBox(x0=0, top=0, x1=10, bottom=10),
        status=status,
    )


def _table(*cells):
    return ParsedTable(
        page_number=4,
        table_index=0,
        bounding_box=BoundingBox(x0=0, top=0, x1=20, bottom=20),
        row_count=max(c.row_index for c in cells) + 1,
        column_count=max(c.column_index for c in cells) + 1,
        cells=tuple(cells),
    )


def test_cell_whitespace_location_and_mixed_occurrences_are_conservative():
    cell = _table_cell("Supply\nshall begin")
    result = match_evidence(
        make_resolved("unrelated page text", "Supply shall begin", tables=(_table(cell),))
    )
    location = result.locations[0]
    assert (result.status, result.method) == (SourceMatchStatus.UNIQUE, "whitespace_normalized")
    assert location.representation == "table_cell"
    assert location.table_cell.start_offset == 0
    assert location.table_cell.end_offset == len(cell.text)
    assert location.location == EvidenceLocation(page=4)
    assert not location.bounding_boxes

    mixed = match_evidence(
        make_resolved(
            "outside Supply shall begin",
            "Supply shall begin",
            (
                TextSpan(
                    start_offset=8,
                    end_offset=26,
                    text="Supply shall begin",
                    geometry_mapping=GeometryMapping.SOURCE,
                    bounding_box=BoundingBox(x0=11, top=11, x1=18, bottom=18),
                ),
            ),
            tables=(_table(_table_cell("Supply shall begin")),),
        )
    )
    assert mixed.status == SourceMatchStatus.AMBIGUOUS
    assert [item.representation for item in mixed.locations] == ["page_text", "table_cell"]


def test_cell_duplicate_requires_complete_source_identity_and_count_parity():
    box = BoundingBox(x0=0, top=0, x1=10, bottom=10)
    cell = _table_cell("quoted", box=box)
    glyph = TextSpan(
        start_offset=0,
        end_offset=6,
        text="quoted",
        geometry_mapping=GeometryMapping.SOURCE,
        bounding_box=BoundingBox(x0=1, top=1, x1=4, bottom=4),
    )
    duplicate = match_evidence(make_resolved("quoted", "quoted", (glyph,), tables=(_table(cell),)))
    assert duplicate.status == SourceMatchStatus.UNIQUE
    assert duplicate.locations[0].representation == "page_text"

    text = "in a table"
    synthetic_space_duplicate = match_evidence(
        make_resolved(
            text,
            text,
            (
                TextSpan(
                    start_offset=0,
                    end_offset=2,
                    text="in",
                    geometry_mapping=GeometryMapping.SOURCE,
                    bounding_box=BoundingBox(x0=1, top=1, x1=2, bottom=2),
                ),
                TextSpan(
                    start_offset=2,
                    end_offset=3,
                    text=" ",
                    geometry_mapping=GeometryMapping.SYNTHETIC,
                    bounding_box=None,
                ),
                TextSpan(
                    start_offset=3,
                    end_offset=10,
                    text="a table",
                    geometry_mapping=GeometryMapping.SOURCE,
                    bounding_box=BoundingBox(x0=2, top=1, x1=4, bottom=2),
                ),
            ),
            tables=(_table(_table_cell(text)),),
        )
    )
    assert synthetic_space_duplicate.status == SourceMatchStatus.UNIQUE
    assert synthetic_space_duplicate.locations[0].representation == "page_text"
    assert synthetic_space_duplicate.locations[0].geometry_mapping == GeometryMapping.UNAVAILABLE

    doubled = TextSpan(
        start_offset=7,
        end_offset=13,
        text="quoted",
        geometry_mapping=GeometryMapping.SOURCE,
        bounding_box=BoundingBox(x0=1, top=1, x1=4, bottom=4),
    )
    count_mismatch = match_evidence(
        make_resolved("quoted quoted", "quoted", (glyph, doubled), tables=(_table(cell),))
    )
    assert count_mismatch.status == SourceMatchStatus.UNASSESSED
    assert count_mismatch.diagnostic == "table_occurrence_identity_unresolved"

    two_cell_occurrences = _table_cell("quoted / quoted")
    repeated_page = match_evidence(
        make_resolved(
            "quoted / quoted",
            "quoted",
            (
                glyph,
                TextSpan(
                    start_offset=9,
                    end_offset=15,
                    text="quoted",
                    geometry_mapping=GeometryMapping.SOURCE,
                    bounding_box=BoundingBox(x0=1, top=1, x1=4, bottom=4),
                ),
            ),
            tables=(_table(two_cell_occurrences),),
        )
    )
    assert repeated_page.status == SourceMatchStatus.AMBIGUOUS
    assert all(item.representation == "page_text" for item in repeated_page.locations)


def test_distinct_cell_occurrences_are_ambiguous_and_non_text_cells_are_ignored():
    cells = (
        _table_cell("missing", row=0, column=0),
        _table_cell("missing", row=1, column=0),
    )
    table = _table(*cells)
    result = match_evidence(make_resolved("available text", "missing", tables=(table,)))
    assert result.status == SourceMatchStatus.AMBIGUOUS
    assert len(result.locations) == 2
    empty = ParsedTableCell(
        row_index=0,
        column_index=0,
        text="",
        bounding_box=BoundingBox(x0=0, top=0, x1=1, bottom=1),
        status=TableCellStatus.EMPTY,
    )
    non_text = match_evidence(
        make_resolved("available text", "unavailable", tables=(_table(empty),))
    )
    assert non_text.status == SourceMatchStatus.NOT_MATCHED

    cell = _table_cell("quoted")
    missing_geometry = TextSpan(
        start_offset=0,
        end_offset=6,
        text="quoted",
        geometry_mapping=GeometryMapping.SYNTHETIC,
        bounding_box=None,
    )
    unresolved = match_evidence(
        make_resolved("quoted", "quoted", (missing_geometry,), tables=(_table(cell),))
    )
    assert unresolved.status == SourceMatchStatus.UNASSESSED
    assert unresolved.diagnostic == "table_occurrence_identity_unresolved"


def test_cell_search_is_selected_page_text_cells_only_and_diagnostics_are_qualified():
    result = match_evidence(
        make_resolved("available", "absent", ocr_status=OCRAssessmentStatus.POSSIBLY_REQUIRED)
    )
    assert result.status == SourceMatchStatus.NOT_MATCHED
    assert result.diagnostic == "quote_not_found"
    assert result.source_text_limitations == ("ocr_possibly_required",)
    likely = match_evidence(
        make_resolved("available", "absent", ocr_status=OCRAssessmentStatus.LIKELY_REQUIRED)
    )
    assert likely.source_text_limitations == ("ocr_likely_required",)
    unknown = match_evidence(
        make_resolved("available", "absent", ocr_status=OCRAssessmentStatus.UNKNOWN)
    )
    assert unknown.source_text_limitations == ("ocr_assessment_unknown",)
    no_ocr = match_evidence(
        make_resolved("available", "absent", ocr_status=OCRAssessmentStatus.NOT_INDICATED)
    )
    assert no_ocr.source_text_limitations == ()
    no_text = match_evidence(make_resolved("", "absent", status=ParsingStatus.NO_TEXT))
    assert (no_text.status, no_text.diagnostic) == (
        SourceMatchStatus.UNASSESSED,
        "page_text_unavailable",
    )
    partial = match_evidence(make_resolved("available", "absent", status=ParsingStatus.PARTIAL))
    assert partial.source_text_limitations == ("page_text_partial",)


def test_table_extraction_limits_only_qualify_unmatched_results():
    failed = match_evidence(
        make_resolved("available", "absent", table_status=TableExtractionStatus.FAILED)
    )
    assert failed.source_text_limitations == ("table_extraction_failed",)
    partial_cell = _table_cell("found")
    located = match_evidence(
        make_resolved(
            "available",
            "found",
            tables=(_table(partial_cell),),
            table_status=TableExtractionStatus.PARTIAL,
        )
    )
    assert located.status == SourceMatchStatus.UNIQUE
    assert located.source_text_limitations == ()
    partial = match_evidence(
        make_resolved(
            "available",
            "absent",
            tables=(_table(_table_cell("other")),),
            table_status=TableExtractionStatus.PARTIAL,
        )
    )
    assert partial.source_text_limitations == ("table_extraction_partial",)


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
