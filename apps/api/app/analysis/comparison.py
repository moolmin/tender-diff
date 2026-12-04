"""Conservative exact comparisons for authoritative values and approved metadata."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.analysis.contracts import ComparisonReason, ComparisonResult, SemanticStatus
from app.domain.metadata import NormalizedSemantics, RequirementMetadata
from app.domain.models import BooleanValue, DateValue, DecimalValue, ProcurementValue


def compare_values(
    before: ProcurementValue,
    after: ProcurementValue,
    before_metadata: RequirementMetadata | None = None,
    after_metadata: RequirementMetadata | None = None,
) -> ComparisonResult:
    """Compare stored representation and approved semantics as separate dimensions."""
    before_meta = before_metadata or RequirementMetadata()
    after_meta = after_metadata or RequirementMetadata()
    stored_changed = before != after
    metadata_changed = before_meta != after_meta

    if not stored_changed and not metadata_changed:
        return ComparisonResult(
            stored_value_changed=False,
            metadata_changed=False,
            semantic_status=SemanticStatus.SAME,
            reason=ComparisonReason.IDENTICAL,
        )
    if not stored_changed:
        return ComparisonResult(
            stored_value_changed=False,
            metadata_changed=True,
            semantic_status=SemanticStatus.NOT_APPLICABLE,
            reason=ComparisonReason.METADATA_ONLY,
        )

    # Structured authoritative types directly encode their comparable value.
    if type(before) is type(after) and isinstance(before, (DateValue, DecimalValue, BooleanValue)):
        return ComparisonResult(
            stored_value_changed=True,
            metadata_changed=metadata_changed,
            semantic_status=SemanticStatus.DIFFERENT,
            reason=ComparisonReason.TYPED_VALUE_CHANGED,
        )

    left, right = before_meta.normalized, after_meta.normalized
    if left.status != "normalized" or right.status != "normalized":
        return _undetermined(
            stored_changed, metadata_changed, ComparisonReason.NORMALIZATION_UNKNOWN
        )
    reason = _compare_normalized(left, right)
    if reason is not None:
        return _undetermined(stored_changed, metadata_changed, reason)
    if _normalized_value(left) == _normalized_value(right):
        return _undetermined(
            stored_changed, metadata_changed, ComparisonReason.EQUAL_NORMALIZED_RAW_CHANGED
        )
    return ComparisonResult(
        stored_value_changed=True,
        metadata_changed=metadata_changed,
        semantic_status=SemanticStatus.DIFFERENT,
        reason=ComparisonReason.APPROVED_VALUE_CHANGED,
    )


def _undetermined(
    stored_changed: bool, metadata_changed: bool, reason: ComparisonReason
) -> ComparisonResult:
    return ComparisonResult(
        stored_value_changed=stored_changed,
        metadata_changed=metadata_changed,
        semantic_status=SemanticStatus.UNDETERMINED,
        reason=reason,
    )


def _compare_normalized(
    left: NormalizedSemantics, right: NormalizedSemantics
) -> ComparisonReason | None:
    if left.kind != right.kind:
        return ComparisonReason.VALUE_KIND_MISMATCH
    if left.version != right.version:
        return ComparisonReason.NORMALIZATION_INCOMPATIBLE
    if left.operator != right.operator:
        return ComparisonReason.OPERATOR_MISMATCH
    if left.kind in {"date", "datetime"}:
        if left.kind == "datetime":
            if not left.timezone or not right.timezone:
                return ComparisonReason.TEMPORAL_METADATA_MISSING
            if left.timezone != right.timezone:
                return ComparisonReason.TIMEZONE_MISMATCH
        elif left.timezone is not None or right.timezone is not None:
            return ComparisonReason.NORMALIZATION_INCOMPATIBLE
    if left.kind in {"quantity", "percentage", "score", "duration"}:
        if not left.unit or not right.unit:
            return ComparisonReason.UNIT_MISSING
        if left.unit != right.unit:
            return ComparisonReason.UNIT_MISMATCH
    if left.kind == "money":
        if not left.currency or not right.currency:
            return ComparisonReason.CURRENCY_MISSING
        if left.currency != right.currency:
            return ComparisonReason.CURRENCY_MISMATCH
    if left.unit != right.unit or left.currency != right.currency:
        return ComparisonReason.NORMALIZATION_INCOMPATIBLE
    try:
        _normalized_value(left)
        _normalized_value(right)
    except (ValueError, InvalidOperation):
        return ComparisonReason.NORMALIZATION_INCOMPATIBLE
    return None


def _normalized_value(value: NormalizedSemantics) -> object:
    if value.kind == "date":
        return date.fromisoformat(value.value or "")
    if value.kind == "datetime":
        parsed = datetime.fromisoformat((value.value or "").replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("Datetime normalization must include an offset")
        return parsed
    parsed_decimal = Decimal(value.value or "")
    if not parsed_decimal.is_finite():
        raise ValueError("Normalized decimal must be finite")
    return parsed_decimal
