from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from app.analysis import ComparisonReason, SemanticStatus, compare_values
from app.domain.metadata import NormalizedSemantics, RequirementMetadata
from app.domain.models import BooleanValue, DateValue, DecimalValue, TextValue
from app.extraction.models import ProcurementCategory


def uid(value: int) -> UUID:
    return UUID(int=value)


def metadata(
    kind: str,
    value: str,
    *,
    operator: str = "equal",
    unit: str | None = None,
    currency: str | None = None,
    timezone: str | None = None,
    version: str = "norm-v1",
) -> RequirementMetadata:
    return RequirementMetadata(
        normalized=NormalizedSemantics(
            status="normalized",
            version=version,
            kind=kind,
            value=value,
            operator=operator,
            unit=unit,
            currency=currency,
            timezone=timezone,
        ),
        normalized_decision_id=uid(1),
    )


@pytest.mark.parametrize(
    ("value", "changed"),
    [
        (TextValue(value="word"), TextValue(value="other")),
        (DateValue(value=date(2026, 1, 1)), DateValue(value=date(2026, 1, 2))),
        (
            DecimalValue(value=Decimal("1.00000000000000000001")),
            DecimalValue(value=Decimal("1.00000000000000000002")),
        ),
        (BooleanValue(value=False), BooleanValue(value=True)),
    ],
)
def test_raw_value_variants_are_classified_without_coercion(value, changed):
    result = compare_values(value, changed)
    assert result.stored_value_changed is True
    expected = (
        SemanticStatus.UNDETERMINED if isinstance(value, TextValue) else SemanticStatus.DIFFERENT
    )
    assert result.semantic_status == expected


def test_equal_values_with_equal_metadata_are_unchanged():
    value = DecimalValue(value=Decimal("10.00"))
    result = compare_values(
        value,
        value,
        metadata("money", "10.00", currency="USD"),
        metadata("money", "10.00", currency="USD"),
    )
    assert result.stored_value_changed is False
    assert result.metadata_changed is False
    assert result.semantic_status == SemanticStatus.SAME
    assert result.reason == ComparisonReason.IDENTICAL


def test_metadata_only_correction_is_not_an_obligation_change():
    value = TextValue(value="Submit form X")
    left = RequirementMetadata()
    right = RequirementMetadata(
        category=ProcurementCategory.SUBMISSION_DOCUMENT, category_decision_id=uid(2)
    )
    result = compare_values(value, value, left, right)
    assert result.stored_value_changed is False
    assert result.metadata_changed is True
    assert result.semantic_status == SemanticStatus.NOT_APPLICABLE
    assert result.reason == ComparisonReason.METADATA_ONLY


def test_equal_normalized_scalar_does_not_prove_changed_text_equivalent():
    result = compare_values(
        TextValue(value="At least 5 people"),
        TextValue(value="Minimum of five eligible people"),
        metadata("quantity", "5", operator="minimum", unit="person"),
        metadata("quantity", "5", operator="minimum", unit="person"),
    )
    assert result.stored_value_changed is True
    assert result.semantic_status == SemanticStatus.UNDETERMINED
    assert result.reason == ComparisonReason.EQUAL_NORMALIZED_RAW_CHANGED


def test_compatible_approved_decimal_difference_is_exact():
    result = compare_values(
        TextValue(value="At least 1.00000000000000000001 items"),
        TextValue(value="At least 1.00000000000000000002 items"),
        metadata("quantity", "1.00000000000000000001", operator="minimum", unit="item"),
        metadata("quantity", "1.00000000000000000002", operator="minimum", unit="item"),
    )
    assert result.semantic_status == SemanticStatus.DIFFERENT
    assert result.reason == ComparisonReason.APPROVED_VALUE_CHANGED


@pytest.mark.parametrize(
    ("left", "right", "reason"),
    [
        (
            metadata("date", "2026-01-01"),
            metadata("datetime", "2026-01-01T00:00:00+00:00", timezone="UTC"),
            ComparisonReason.VALUE_KIND_MISMATCH,
        ),
        (
            metadata("datetime", "2026-01-01T00:00:00+00:00", timezone="UTC"),
            metadata("datetime", "2026-01-02T00:00:00+00:00", timezone="America/Toronto"),
            ComparisonReason.TIMEZONE_MISMATCH,
        ),
        (
            metadata("datetime", "2026-01-01T00:00:00", timezone="UTC"),
            metadata("datetime", "2026-01-02T00:00:00+00:00", timezone="UTC"),
            ComparisonReason.NORMALIZATION_INCOMPATIBLE,
        ),
        (
            metadata("quantity", "1", unit="item"),
            metadata("quantity", "2", unit="project"),
            ComparisonReason.UNIT_MISMATCH,
        ),
        (
            metadata("money", "1", currency="USD"),
            metadata("money", "2", currency="CAD"),
            ComparisonReason.CURRENCY_MISMATCH,
        ),
        (
            metadata("quantity", "1", unit="item", operator="minimum"),
            metadata("quantity", "2", unit="item", operator="maximum"),
            ComparisonReason.OPERATOR_MISMATCH,
        ),
        (
            metadata("quantity", "1", unit="item", version="norm-v1"),
            metadata("quantity", "2", unit="item", version="norm-v2"),
            ComparisonReason.NORMALIZATION_INCOMPATIBLE,
        ),
    ],
)
def test_incompatible_approved_metadata_stays_undetermined(left, right, reason):
    result = compare_values(TextValue(value="old"), TextValue(value="new"), left, right)
    assert result.semantic_status == SemanticStatus.UNDETERMINED
    assert result.reason == reason


@pytest.mark.parametrize(
    ("kind", "value", "unit", "currency", "timezone", "reason"),
    [
        ("quantity", "1", None, None, None, ComparisonReason.UNIT_MISSING),
        ("money", "1", None, None, None, ComparisonReason.CURRENCY_MISSING),
        (
            "datetime",
            "2026-01-01T00:00:00+00:00",
            None,
            None,
            None,
            ComparisonReason.TEMPORAL_METADATA_MISSING,
        ),
    ],
)
def test_missing_semantic_metadata_is_not_equivalence(
    kind, value, unit, currency, timezone, reason
):
    left = metadata(kind, value, unit=unit, currency=currency, timezone=timezone)
    right = metadata(kind, "9", unit=unit, currency=currency, timezone=timezone)
    result = compare_values(TextValue(value="old"), TextValue(value="new"), left, right)
    assert result.semantic_status == SemanticStatus.UNDETERMINED
    assert result.reason == reason


def test_unknown_normalization_and_mismatched_raw_types_are_undetermined():
    result = compare_values(TextValue(value="1"), DecimalValue(value=Decimal("1")))
    assert result.semantic_status == SemanticStatus.UNDETERMINED
    assert result.reason == ComparisonReason.NORMALIZATION_UNKNOWN
