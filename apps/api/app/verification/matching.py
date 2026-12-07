"""Deterministic text-presence matching for already-resolved evidence."""

from app.domain.models import EvidenceLocation
from app.parsing.models import Coverage, GeometryMapping, ParsingStatus, resolve_text_range
from app.verification.models import (
    SourceMatch,
    SourceMatchStatus,
    VerifiedLocation,
)
from app.verification.resolution import ResolvedEvidence
from app.verification.whitespace import whitespace_matches


def match_evidence(resolved: ResolvedEvidence) -> SourceMatch:
    """Match an evidence quote against its selected page's canonical text only."""
    if resolved.resolution.status != "resolved" or resolved.page is None:
        return SourceMatch(status=SourceMatchStatus.UNASSESSED, diagnostic="evidence_unresolved")
    parse_artifact = resolved.inputs.parse_artifact
    if parse_artifact is None:
        return SourceMatch(
            status=SourceMatchStatus.UNASSESSED, diagnostic="parse_artifact_unavailable"
        )
    page = resolved.page
    if page.status == ParsingStatus.FAILED:
        return SourceMatch(status=SourceMatchStatus.UNASSESSED, diagnostic="page_parsing_failed")
    quote = resolved.evidence.get("quote") if resolved.evidence else None
    if not isinstance(quote, str) or not quote.strip():
        return SourceMatch(status=SourceMatchStatus.UNASSESSED, diagnostic="quote_unavailable")

    offsets = whitespace_matches(page.text, quote)
    if not offsets:
        if any(
            cell.text is not None and quote in cell.text
            for table in page.tables
            for cell in table.cells
        ):
            return SourceMatch(
                status=SourceMatchStatus.UNASSESSED, diagnostic="table_text_unlocalized"
            )
        return SourceMatch(status=SourceMatchStatus.NOT_MATCHED, diagnostic="quote_not_found")

    locations = []
    for start, end in offsets:
        geometry = resolve_text_range(page, start, end)
        cursor = start
        fully_source_backed = True
        for span in page.spans:
            if span.start_offset >= end or span.end_offset <= start:
                continue
            if (
                span.start_offset > cursor
                or span.geometry_mapping != GeometryMapping.SOURCE
                or span.bounding_box is None
            ):
                fully_source_backed = False
                break
            cursor = min(end, span.end_offset)
        fully_source_backed = fully_source_backed and cursor == end
        source_geometry = (
            fully_source_backed
            and geometry.coverage == Coverage.COMPLETE
            and bool(geometry.bounding_boxes)
        )
        locations.append(
            VerifiedLocation(
                source_document_id=resolved.inputs.source_document_id,
                parse_run_id=parse_artifact.run_id,
                parse_artifact_sha256=parse_artifact.artifact_sha256,
                location=EvidenceLocation(
                    page=page.page_number, start_offset=start, end_offset=end
                ),
                geometry_mapping=GeometryMapping.SOURCE
                if source_geometry
                else GeometryMapping.UNAVAILABLE,
                bounding_boxes=geometry.bounding_boxes if source_geometry else (),
            )
        )
    status = SourceMatchStatus.UNIQUE if len(locations) == 1 else SourceMatchStatus.AMBIGUOUS
    method = (
        "exact"
        if all(page.text[start:end] == quote for start, end in offsets)
        else "whitespace_normalized"
    )
    return SourceMatch(status=status, locations=tuple(locations), method=method)
