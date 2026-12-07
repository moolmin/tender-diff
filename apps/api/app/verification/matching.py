"""Deterministic source matching for resolved evidence."""

from dataclasses import dataclass

from app.domain.models import EvidenceLocation
from app.parsing.models import (
    Coverage,
    GeometryMapping,
    OCRAssessmentStatus,
    ParsedPage,
    ParsedTableCell,
    ParsingStatus,
    TableCellStatus,
    TableExtractionStatus,
    resolve_text_range,
)
from app.verification.models import (
    SourceMatch,
    SourceMatchStatus,
    TableCellLocation,
    VerifiedLocation,
)
from app.verification.resolution import ResolvedEvidence
from app.verification.whitespace import whitespace_matches


@dataclass(frozen=True, slots=True)
class _Occurrence:
    start: int
    end: int
    table_index: int | None = None
    cell: ParsedTableCell | None = None


def match_evidence(resolved: ResolvedEvidence) -> SourceMatch:
    """Match an evidence quote on its selected page, including independently parsed cells."""
    if resolved.resolution.status != "resolved" or resolved.page is None:
        return SourceMatch(status=SourceMatchStatus.UNASSESSED, diagnostic="evidence_unresolved")
    parse_artifact = resolved.inputs.parse_artifact
    if parse_artifact is None:
        return SourceMatch(
            status=SourceMatchStatus.UNASSESSED, diagnostic="parse_artifact_unavailable"
        )
    page = resolved.page
    limitations = _source_text_limitations(page)
    if page.status == ParsingStatus.FAILED:
        return _unassessed("page_parsing_failed", limitations)
    text_cells = tuple(
        (table.table_index, cell)
        for table in page.tables
        for cell in table.cells
        if cell.status == TableCellStatus.TEXT and cell.text is not None
    )
    if not page.text and not text_cells:
        return _unassessed("page_text_unavailable", limitations)
    quote = resolved.evidence.get("quote") if resolved.evidence else None
    if not isinstance(quote, str) or not quote.strip():
        return _unassessed("quote_unavailable", limitations)

    page_occurrences = tuple(
        _Occurrence(start, end) for start, end in whitespace_matches(page.text, quote)
    )
    cell_occurrences = tuple(
        _Occurrence(start, end, table_index, cell)
        for table_index, cell in text_cells
        for start, end in whitespace_matches(cell.text, quote)
    )
    if not cell_occurrences:
        if not page_occurrences:
            return SourceMatch(
                status=SourceMatchStatus.NOT_MATCHED,
                diagnostic="quote_not_found",
                source_text_limitations=limitations,
            )
        return _page_match(resolved, page_occurrences, quote)

    spans_by_occurrence = tuple(_source_spans(page, item) for item in page_occurrences)
    if any(spans is None for spans in spans_by_occurrence):
        return _unassessed("table_occurrence_identity_unresolved", limitations)

    cells_by_key: dict[tuple[int, int, int], _Occurrence] = {}
    for cell_occurrence in cell_occurrences:
        key = (
            cell_occurrence.table_index,
            cell_occurrence.cell.row_index,
            cell_occurrence.cell.column_index,
        )
        cells_by_key[key] = cell_occurrence
    page_cells = {key: [] for key in cells_by_key}

    cell_membership_count = [0] * len(page_occurrences)
    for index, (occurrence, spans) in enumerate(
        zip(page_occurrences, spans_by_occurrence, strict=True)
    ):
        for key, cell_occurrence in cells_by_key.items():
            if _spans_inside_cell(spans, cell_occurrence.cell.bounding_box):
                page_cells[key].append(occurrence)
                cell_membership_count[index] += 1

    if any(count > 1 for count in cell_membership_count):
        return _unassessed("table_occurrence_identity_unresolved", limitations)

    additional_cells = []
    for key, page_locations in page_cells.items():
        matching_cells = tuple(
            item
            for item in cell_occurrences
            if (item.table_index, item.cell.row_index, item.cell.column_index) == key
        )
        cell_count = len(matching_cells)
        if len(page_locations) == cell_count:
            continue
        if not page_locations:
            additional_cells.extend(matching_cells)
            continue
        return _unassessed("table_occurrence_identity_unresolved", limitations)

    occurrences = [*page_occurrences, *additional_cells]
    locations = [
        *_page_locations(resolved, page_occurrences),
        *(_table_location(resolved, item) for item in additional_cells),
    ]
    return _matched(locations, occurrences, page, quote)


def _unassessed(diagnostic: str, limitations: tuple[str, ...]) -> SourceMatch:
    return SourceMatch(
        status=SourceMatchStatus.UNASSESSED,
        diagnostic=diagnostic,
        source_text_limitations=limitations,
    )


def _source_text_limitations(page: ParsedPage) -> tuple[str, ...]:
    limitations = []
    assessment = page.ocr_assessment
    if assessment is not None:
        limitations.extend(
            {
                OCRAssessmentStatus.LIKELY_REQUIRED: ("ocr_likely_required",),
                OCRAssessmentStatus.POSSIBLY_REQUIRED: ("ocr_possibly_required",),
                OCRAssessmentStatus.UNKNOWN: ("ocr_assessment_unknown",),
                OCRAssessmentStatus.NOT_INDICATED: (),
            }[assessment.status]
        )
    if page.status == ParsingStatus.PARTIAL:
        limitations.append("page_text_partial")
    if page.table_extraction_status == TableExtractionStatus.PARTIAL:
        limitations.append("table_extraction_partial")
    elif page.table_extraction_status == TableExtractionStatus.FAILED:
        limitations.append("table_extraction_failed")
    return tuple(limitations)


def _page_match(
    resolved: ResolvedEvidence, occurrences: tuple[_Occurrence, ...], quote: str
) -> SourceMatch:
    locations = _page_locations(resolved, occurrences)
    return _matched(locations, occurrences, resolved.page, quote)


def _matched(
    locations: list[VerifiedLocation],
    occurrences: list[_Occurrence] | tuple[_Occurrence, ...],
    page: ParsedPage,
    quote: str,
) -> SourceMatch:
    status = SourceMatchStatus.UNIQUE if len(locations) == 1 else SourceMatchStatus.AMBIGUOUS
    method = (
        "exact"
        if all(_occurrence_text(page, item) == quote for item in occurrences)
        else "whitespace_normalized"
    )
    return SourceMatch(status=status, locations=tuple(locations), method=method)


def _occurrence_text(page: ParsedPage, occurrence: _Occurrence) -> str:
    if occurrence.cell is not None:
        return occurrence.cell.text[occurrence.start : occurrence.end]
    return page.text[occurrence.start : occurrence.end]


def _page_locations(
    resolved: ResolvedEvidence, occurrences: tuple[_Occurrence, ...] | list[_Occurrence]
) -> list[VerifiedLocation]:
    page = resolved.page
    parse_artifact = resolved.inputs.parse_artifact
    locations = []
    for occurrence in occurrences:
        geometry = resolve_text_range(page, occurrence.start, occurrence.end)
        relevant = tuple(
            span
            for span in page.spans
            if span.start_offset < occurrence.end and span.end_offset > occurrence.start
        )
        cursor = occurrence.start
        source_geometry = bool(relevant)
        for span in relevant:
            start = max(span.start_offset, occurrence.start)
            end = min(span.end_offset, occurrence.end)
            if (
                start > cursor
                or span.geometry_mapping != GeometryMapping.SOURCE
                or span.bounding_box is None
            ):
                source_geometry = False
                break
            cursor = end
        source_geometry = source_geometry and cursor == occurrence.end
        source_geometry = (
            source_geometry
            and geometry.coverage == Coverage.COMPLETE
            and bool(geometry.bounding_boxes)
        )
        locations.append(
            VerifiedLocation(
                source_document_id=resolved.inputs.source_document_id,
                parse_run_id=parse_artifact.run_id,
                parse_artifact_sha256=parse_artifact.artifact_sha256,
                location=EvidenceLocation(
                    page=page.page_number,
                    start_offset=occurrence.start,
                    end_offset=occurrence.end,
                ),
                geometry_mapping=GeometryMapping.SOURCE
                if source_geometry
                else GeometryMapping.UNAVAILABLE,
                bounding_boxes=geometry.bounding_boxes if source_geometry else (),
            )
        )
    return locations


def _table_location(resolved: ResolvedEvidence, occurrence: _Occurrence) -> VerifiedLocation:
    parse_artifact = resolved.inputs.parse_artifact
    cell = occurrence.cell
    return VerifiedLocation(
        source_document_id=resolved.inputs.source_document_id,
        parse_run_id=parse_artifact.run_id,
        parse_artifact_sha256=parse_artifact.artifact_sha256,
        location=EvidenceLocation(page=resolved.page.page_number),
        geometry_mapping=GeometryMapping.UNAVAILABLE,
        representation="table_cell",
        table_cell=TableCellLocation(
            table_index=occurrence.table_index,
            row_index=cell.row_index,
            column_index=cell.column_index,
            start_offset=occurrence.start,
            end_offset=occurrence.end,
            cell_bounding_box=cell.bounding_box,
        ),
    )


def _source_spans(page: ParsedPage, occurrence: _Occurrence):
    spans = tuple(
        span
        for span in page.spans
        if span.start_offset < occurrence.end and span.end_offset > occurrence.start
    )
    covered = set()
    for span in spans:
        if span.text.isspace():
            continue
        if span.geometry_mapping != GeometryMapping.SOURCE or span.bounding_box is None:
            return None
        covered.update(
            index
            for index in range(
                max(span.start_offset, occurrence.start), min(span.end_offset, occurrence.end)
            )
            if not page.text[index].isspace()
        )
    expected = {
        index for index in range(occurrence.start, occurrence.end) if not page.text[index].isspace()
    }
    return spans if covered == expected else None


def _spans_inside_cell(spans, cell_box) -> bool:
    return all(
        span.text.isspace()
        or (
            span.geometry_mapping == GeometryMapping.SOURCE
            and span.bounding_box is not None
            and span.bounding_box.x0 >= cell_box.x0
            and span.bounding_box.top >= cell_box.top
            and span.bounding_box.x1 <= cell_box.x1
            and span.bounding_box.bottom <= cell_box.bottom
        )
        for span in spans
    )
