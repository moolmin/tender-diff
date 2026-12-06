import json
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.extraction.models import CandidateStatus, InformationCandidate, ProcurementCategory
from app.extraction.normalization import normalize_value
from app.parsing.models import ParsedPage, ParsingStatus
from app.verification import (
    CandidateReference,
    EvidenceResolution,
    EvidenceResolutionStatus,
    ParseArtifactReference,
    SemanticStatus,
    SourceMatch,
    SourceMatchStatus,
    VerificationInputs,
    assess_semantics,
    match_evidence,
)
from app.verification.resolution import ResolvedEvidence


def case(
    value,
    quote,
    *,
    status=CandidateStatus.EXTRACTED,
    category=ProcurementCategory.MANDATORY_REQUIREMENT,
    page_status=ParsingStatus.SUCCESS,
    page_text=None,
):
    candidate = InformationCandidate(
        category=category,
        name="value",
        status=status,
        extracted_value=value if status == CandidateStatus.EXTRACTED else None,
        evidence=({"page_number": 1, "quote": quote},),
        issue="uncertain"
        if status
        in {
            CandidateStatus.AMBIGUOUS,
            CandidateStatus.CONFLICTING,
            CandidateStatus.INSUFFICIENT_CONTEXT,
        }
        else None,
    )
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
        page_number=1, text=quote if page_text is None else page_text, status=page_status
    )
    normalized = normalize_value(
        value, category=category, absent=status == CandidateStatus.EXPLICITLY_ABSENT
    )

    def json_value(item):
        if hasattr(item, "__dataclass_fields__"):
            return asdict(item)
        if isinstance(item, (date, datetime, Decimal)):
            return str(item)
        if hasattr(item, "value"):
            return item.value
        return str(item)

    resolved = ResolvedEvidence(
        inputs,
        EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
        candidate=candidate.model_dump(mode="json"),
        normalization={
            "candidate": candidate.model_dump(mode="json"),
            "value": json.loads(json.dumps(normalized, default=json_value)),
        },
        evidence={"quote": quote},
        page=page,
        normalization_version="procurement-values-v1",
    )
    return resolved, match_evidence(resolved)


@pytest.mark.parametrize("value,quote", [("10 units", "10 units"), ("USD 10", "USD 10")])
def test_equal_normalized_scalars_are_supported_deterministically(value, quote):
    resolved, match = case(value, quote)
    assessment = assess_semantics(resolved, match)
    assert assessment.status == SemanticStatus.SUPPORTED
    assert assessment.rule_id == "normalized-scalar-equality-v1"
    assert assessment == assess_semantics(resolved, match)


def test_scalar_quote_with_whitespace_normalized_source_match_remains_supported():
    resolved, match = case("10 units", "10 units", page_text="10\nunits")
    assert match.method == "whitespace_normalized"
    assessment = assess_semantics(resolved, match)
    assert assessment.status == SemanticStatus.SUPPORTED


def test_value_only_scalar_quote_adjacent_to_punctuation_remains_supported():
    resolved, match = case("USD 5 million", "USD 5 million", page_text="Total: (USD 5 million),")
    assessment = assess_semantics(resolved, match)
    assert match.status == SourceMatchStatus.UNIQUE
    assert assessment.status == SemanticStatus.SUPPORTED


@pytest.mark.parametrize(
    "value,quote",
    [
        ("10 units", "11 units"),
    ],
)
def test_different_compatible_normalized_scalars_are_contradicted(value, quote):
    resolved, match = case(value, quote)
    assert assess_semantics(resolved, match).status == SemanticStatus.CONTRADICTED


@pytest.mark.parametrize(
    "value,quote",
    [
        ("USD 10", "EUR 10"),
        (">= 10 units", "10 units"),
        ("2026-12-01T10:00:00+09:00", "2026-12-01T10:00:00Z"),
        ("1 week", "7 days"),
        ("1 week", "2 days"),
        ("10 units", "11 items"),
    ],
)
def test_representation_mismatches_are_not_decisive(value, quote):
    resolved, match = case(value, quote)
    assert assess_semantics(resolved, match).status == SemanticStatus.UNSUPPORTED


def test_non_scalar_uncertain_and_partial_inputs_remain_limited():
    resolved, match = case("ten vendors must participate", "ten vendors must participate")
    assert assess_semantics(resolved, match).status == SemanticStatus.UNSUPPORTED
    resolved, match = case(None, "none", status=CandidateStatus.EXPLICITLY_ABSENT)
    assert assess_semantics(resolved, match).status == SemanticStatus.UNSUPPORTED
    resolved, match = case(None, "10", status=CandidateStatus.AMBIGUOUS)
    assert assess_semantics(resolved, match).status == SemanticStatus.UNSUPPORTED
    resolved, match = case("10 units", "10 units", page_status=ParsingStatus.PARTIAL)
    assert assess_semantics(resolved, match).status == SemanticStatus.INSUFFICIENT_CONTEXT
    resolved, match = case("10 units", "USD 10")
    assert assess_semantics(resolved, match).status == SemanticStatus.UNSUPPORTED


def test_only_resolved_unique_bound_locations_can_be_decisive():
    resolved, match = case("10 units", "10 units")
    ambiguous = SourceMatch(
        status=SourceMatchStatus.AMBIGUOUS,
        locations=(
            match.locations[0],
            match.locations[0].model_copy(
                update={
                    "location": match.locations[0].location.model_copy(
                        update={"start_offset": 1, "end_offset": 9}
                    )
                }
            ),
        ),
    )
    assert assess_semantics(resolved, ambiguous).status == SemanticStatus.UNASSESSED
    assert (
        assess_semantics(
            resolved,
            SourceMatch(status=SourceMatchStatus.NOT_MATCHED, diagnostic="quote_not_found"),
        ).status
        == SemanticStatus.UNASSESSED
    )
    unresolved = resolved.__class__(
        resolved.inputs,
        EvidenceResolution(status=EvidenceResolutionStatus.IDENTITY_MISMATCH),
        resolved.candidate,
        resolved.normalization,
        resolved.evidence,
        resolved.page,
        resolved.normalization_version,
    )
    assert assess_semantics(unresolved, match).status == SemanticStatus.UNASSESSED
    unknown_version = resolved.__class__(
        resolved.inputs,
        resolved.resolution,
        resolved.candidate,
        resolved.normalization,
        resolved.evidence,
        resolved.page,
        "future-v99",
    )
    assert assess_semantics(unknown_version, match).status == SemanticStatus.UNASSESSED


def test_corrupt_normalization_and_proposals_cannot_be_decisive():
    resolved, match = case("10 units", "10 units")
    corrupted = resolved.__class__(
        resolved.inputs,
        resolved.resolution,
        resolved.candidate,
        {**resolved.normalization, "value": {"status": "normalized"}},
        resolved.evidence,
        resolved.page,
        resolved.normalization_version,
    )
    assert assess_semantics(corrupted, match).status == SemanticStatus.UNASSESSED
    proposal_inputs = resolved.inputs.model_copy(
        update={
            "document_kind": "amendment",
            "candidate": CandidateReference(
                collection="proposals", candidate_index=0, evidence_index=0
            ),
        }
    )
    proposal = resolved.__class__(
        proposal_inputs,
        resolved.resolution,
        {
            "intent": "update",
            "category": "mandatory_requirement",
            "proposed_value": "10 units",
            "evidence": [{"page_number": 1, "quote": "10 units"}],
        },
        None,
        resolved.evidence,
        resolved.page,
        resolved.normalization_version,
    )
    assert assess_semantics(proposal, match).status == SemanticStatus.UNSUPPORTED
