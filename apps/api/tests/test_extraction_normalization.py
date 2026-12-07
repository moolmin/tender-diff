from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.domain.models import OperationKind
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    CandidateEvidenceReference,
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.normalization import (
    NORMALIZATION_VERSION,
    NormalizationStatus,
    normalize_extraction,
    normalize_value,
)


def normalized(raw, category=ProcurementCategory.OTHER_REQUIREMENT):
    result = normalize_value(raw, category=category)
    assert result.status == NormalizationStatus.NORMALIZED
    return result.value


def test_money_equivalence_bounds_currency_and_decimal_precision():
    assert normalized("USD 5 million") == normalized("USD 5,000,000")
    assert normalized("USD 0.10").value == Decimal("0.10")
    assert normalized("USD 123456789012345678901234567890.12").value == Decimal(
        "123456789012345678901234567890.12"
    )
    assert normalized("at least USD 2 million").operator == "minimum"
    assert normalized("at most USD 2 million").operator == "maximum"
    assert normalized(">=USD 2 million") == normalized("at least USD 2 million")
    assert normalized("<= USD 2 million") == normalized("at most USD 2 million")
    assert normalized("at least USD 2 million") != normalized("at most USD 2 million")
    assert normalized("USD 5 million") != normalized("CAD 5 million")
    assert normalized("USD 5 million") != normalized("USD 5")


def test_date_time_and_zone_are_explicit():
    assert normalized("2026-12-01").value == date(2026, 12, 1)
    assert normalized("2026-12-01T15:30Z").value == datetime.fromisoformat("2026-12-01T15:30+00:00")
    assert normalized("2026-12-01T15:30Z").timezone == "Z"
    assert normalized("2026-12-01 15:30").timezone is None
    assert normalized("2026-12-01T15:30+09:00").timezone == "+09:00"
    assert normalized("2026-12-01T15:30Z") != normalized("2026-12-01 15:30")
    assert normalize_value("2026-02-30", category=ProcurementCategory.DATE).status == "invalid"


def test_quantities_percentages_scores_and_durations():
    assert normalized("1,000 units") == normalized("1000 unit")
    assert normalized("2 persons") == normalized("2 people") == normalized("2 person")
    assert normalized("2 staff") != normalized("2 people")
    assert normalized(">=10 units") == normalized("at least 10 units")
    assert normalized("<=50%") == normalized("at most 50 percent")
    assert normalized("12.50%").value == Decimal("12.50")
    assert normalized("12.5 percent") == normalized("12.50%")
    assert normalized("80/100 points").unit == "of 100"
    assert normalized("80 points").unit == "point"
    assert normalized("80/100 points") != normalized("80 points")
    assert normalized("at least 12 months").operator == "minimum"
    assert normalized("at most 4 weeks").unit == "week"
    assert normalized("1 year") != normalized("12 months")


@pytest.mark.parametrize(
    ("raw", "category", "status", "reason"),
    [
        (
            "2 million",
            ProcurementCategory.FINANCIAL_REQUIREMENT,
            "ambiguous",
            "currency_not_stated",
        ),
        ("10", ProcurementCategory.OTHER_REQUIREMENT, "ambiguous", "unit_not_stated"),
        (
            "USD 1,2,3",
            ProcurementCategory.FINANCIAL_REQUIREMENT,
            "invalid",
            "invalid_monetary_amount",
        ),
        ("120%", ProcurementCategory.EVALUATION_CRITERION, "invalid", "invalid_percentage"),
        ("110/100 points", ProcurementCategory.EVALUATION_CRITERION, "invalid", "invalid_score"),
        (
            "Must include Project Manager/CEO and Operations Manager.",
            ProcurementCategory.SUBMISSION_DOCUMENT,
            "unsupported",
            "text_not_safely_reducible",
        ),
        (
            "Any applicable licensing, certification and/or authorization.",
            ProcurementCategory.SUBMISSION_DOCUMENT,
            "unsupported",
            "text_not_safely_reducible",
        ),
        (
            "At least USD 2 million in annual revenue",
            ProcurementCategory.FINANCIAL_REQUIREMENT,
            "unsupported",
            "text_not_safely_reducible",
        ),
        (
            "Relevant experience required",
            ProcurementCategory.ELIGIBILITY,
            "unsupported",
            "text_not_safely_reducible",
        ),
    ],
)
def test_unsupported_ambiguous_and_invalid_are_preserved(raw, category, status, reason):
    result = normalize_value(raw, category=category)
    assert result.status == status
    assert result.reason == reason
    assert result.value is None


def test_original_candidates_keep_raw_values_evidence_status_and_source():
    evidence = (CandidateEvidenceReference(page_number=2, quote="At least USD 2 million"),)
    extracted = InformationCandidate(
        category=ProcurementCategory.FINANCIAL_REQUIREMENT,
        name="annual revenue",
        status=CandidateStatus.EXTRACTED,
        extracted_value="At least USD 2 million",
        evidence=evidence,
    )
    absent = InformationCandidate(
        category=ProcurementCategory.OTHER_REQUIREMENT,
        name="bond",
        status=CandidateStatus.EXPLICITLY_ABSENT,
        evidence=evidence,
    )
    unknown = InformationCandidate(
        category=ProcurementCategory.OTHER_REQUIREMENT,
        name="workload",
        status=CandidateStatus.INSUFFICIENT_CONTEXT,
        issue="Not specified",
    )
    source_id = uuid4()
    output = OriginalDocumentExtraction(requirements=(extracted, absent, unknown))
    result = normalize_extraction(output, source_document_id=source_id, source_sha256="a" * 64)
    assert result == normalize_extraction(
        output, source_document_id=source_id, source_sha256="a" * 64
    )
    assert result.version == NORMALIZATION_VERSION
    assert (result.source_document_id, result.source_sha256) == (source_id, "a" * 64)
    assert result.requirements[0].candidate is extracted
    assert result.requirements[0].candidate.evidence == evidence
    assert result.requirements[0].value.value.value == Decimal("2000000")
    assert result.requirements[1].value.status == "absent"
    assert result.requirements[2].value.status == "unresolved"
    assert result.requirements[1].value.value is None
    assert result.requirements[2].value.value is None
    assert not hasattr(result, "accepted_facts")


def test_amendment_sides_are_independent_and_intent_is_unchanged():
    proposal = AmendmentProposal(
        intent=OperationKind.UPDATE,
        category=ProcurementCategory.FINANCIAL_REQUIREMENT,
        target_description="Annual revenue threshold",
        section_hint="Section 2",
        previous_value="USD 5 million",
        proposed_value="At least CAD 2 million",
        evidence=(CandidateEvidenceReference(page_number=1, quote="Revised threshold"),),
    )
    unresolved = AmendmentProposal(
        intent="unresolved",
        category=ProcurementCategory.DATE,
        issue="Target date unclear",
    )
    result = normalize_extraction(
        AmendmentDocumentExtraction(proposals=(proposal, unresolved)),
        source_document_id=uuid4(),
        source_sha256="b" * 64,
    )
    first = result.proposals[0]
    assert first.proposal is proposal
    assert first.previous.value.currency == "USD"
    assert first.proposed.value.currency == "CAD"
    assert first.proposed.value.operator == "minimum"
    assert result.proposals[1].previous.status == "unresolved"
    assert result.proposals[1].proposed.status == "unresolved"
    assert not hasattr(result, "amendment_operations")
