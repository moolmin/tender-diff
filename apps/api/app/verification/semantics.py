"""Bounded, deterministic semantic checks for resolved scalar evidence."""

import json
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal

from pydantic import ValidationError

from app.extraction.models import CandidateStatus, InformationCandidate
from app.extraction.normalization import (
    NORMALIZATION_VERSION,
    NormalizationStatus,
    normalize_value,
)
from app.parsing.models import ParsingStatus
from app.verification.models import (
    SemanticAssessment,
    SemanticStatus,
    SourceMatch,
    SourceMatchStatus,
)
from app.verification.resolution import ResolvedEvidence
from app.verification.whitespace import whitespace_equivalent

_RULE_ID = "normalized-scalar-equality-v1"


def assess_semantics(resolved: ResolvedEvidence, source_match: SourceMatch) -> SemanticAssessment:
    """Compare one extracted scalar with its complete, uniquely matched quote."""
    if resolved.resolution.status != "resolved":
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="evidence_unresolved"
        )
    if source_match.status != SourceMatchStatus.UNIQUE or len(source_match.locations) != 1:
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="source_match_not_unique"
        )
    location = source_match.locations[0]
    parse = resolved.inputs.parse_artifact
    if (
        parse is None
        or location.source_document_id != resolved.inputs.source_document_id
        or location.parse_run_id != parse.run_id
        or location.parse_artifact_sha256 != parse.artifact_sha256
    ):
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="source_provenance_mismatch"
        )
    if resolved.normalization_version != NORMALIZATION_VERSION:
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="normalization_version_unknown"
        )
    if resolved.page is None or resolved.evidence is None:
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="resolved_content_unavailable"
        )
    if resolved.page.status == ParsingStatus.PARTIAL:
        return SemanticAssessment(
            status=SemanticStatus.INSUFFICIENT_CONTEXT, diagnostic="page_parse_partial"
        )
    quote = resolved.evidence.get("quote")
    span = location.location
    if not isinstance(quote, str) or span.page != resolved.page.page_number:
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="matched_quote_unavailable"
        )
    if location.representation == "page_text" and (
        span.end_offset is None
        or span.start_offset is None
        or not whitespace_equivalent(resolved.page.text[span.start_offset : span.end_offset], quote)
    ):
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="matched_quote_unavailable"
        )
    candidate_data = resolved.candidate
    if resolved.inputs.candidate.collection == "proposals":
        return SemanticAssessment(
            status=SemanticStatus.UNSUPPORTED, diagnostic="proposal_out_of_scope"
        )
    if not isinstance(candidate_data, dict):
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="candidate_unavailable"
        )
    try:
        candidate = InformationCandidate.model_validate_json(json.dumps(candidate_data))
    except ValidationError:
        return SemanticAssessment(status=SemanticStatus.UNASSESSED, diagnostic="candidate_invalid")
    if candidate.status != CandidateStatus.EXTRACTED:
        return SemanticAssessment(
            status=SemanticStatus.UNSUPPORTED, diagnostic="candidate_status_out_of_scope"
        )
    normalized_data = resolved.normalization
    if not isinstance(normalized_data, dict) or normalized_data.get("candidate") != candidate_data:
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="normalization_candidate_mismatch"
        )
    candidate_value = normalize_value(candidate.extracted_value, category=candidate.category)
    artifact_value = normalized_data.get("value")

    def json_value(item):
        if hasattr(item, "__dataclass_fields__"):
            return asdict(item)
        if isinstance(item, (date, datetime, Decimal)):
            return str(item)
        if hasattr(item, "value"):
            return item.value
        return str(item)

    expected_value = json.loads(json.dumps(candidate_value, default=json_value))
    if not isinstance(artifact_value, dict) or artifact_value != expected_value:
        return SemanticAssessment(
            status=SemanticStatus.UNASSESSED, diagnostic="normalization_artifact_invalid"
        )
    if candidate_value.status != NormalizationStatus.NORMALIZED or candidate_value.value is None:
        return SemanticAssessment(
            status=SemanticStatus.UNSUPPORTED, diagnostic="candidate_value_not_normalized"
        )
    if location.representation == "table_cell":
        return SemanticAssessment(
            status=SemanticStatus.INSUFFICIENT_CONTEXT,
            diagnostic="table_cell_semantics_unassessed",
        )
    quote_value = normalize_value(quote, category=candidate.category)
    if quote_value.status != NormalizationStatus.NORMALIZED or quote_value.value is None:
        status = (
            SemanticStatus.INSUFFICIENT_CONTEXT
            if quote_value.status in {NormalizationStatus.AMBIGUOUS, NormalizationStatus.UNRESOLVED}
            else SemanticStatus.UNSUPPORTED
        )
        return SemanticAssessment(status=status, diagnostic="quote_value_not_safely_normalized")
    if (
        candidate_value.value.kind,
        candidate_value.value.operator,
        candidate_value.value.unit,
        candidate_value.value.currency,
        candidate_value.value.timezone,
    ) != (
        quote_value.value.kind,
        quote_value.value.operator,
        quote_value.value.unit,
        quote_value.value.currency,
        quote_value.value.timezone,
    ):
        return SemanticAssessment(
            status=SemanticStatus.UNSUPPORTED, diagnostic="normalized_types_incompatible"
        )
    return SemanticAssessment(
        status=SemanticStatus.SUPPORTED
        if candidate_value.value == quote_value.value
        else SemanticStatus.CONTRADICTED,
        rule_id=_RULE_ID,
    )
