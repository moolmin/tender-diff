from uuid import UUID

import pytest
from pydantic import ValidationError

from app.analysis import (
    ANALYSIS_SCHEMA_VERSION,
    AnalysisInput,
    AnalysisSelector,
    ApplicationStatus,
    CanonicalFinding,
    ComparisonReason,
    Coverage,
    CoverageStatus,
    MaterialityOutcome,
    MaterialityReason,
    SemanticStatus,
    canonical_analysis_fingerprint,
    canonical_findings,
)
from app.domain.models import OperationKind
from app.extraction.models import ProcurementCategory


def uid(value: int) -> UUID:
    return UUID(int=value)


def test_analysis_input_serializes_versioned_explicit_snapshot_selection():
    value = AnalysisInput(
        selector=AnalysisSelector(
            tender_id=uid(1), baseline_state_id=uid(2), target_state_id=uid(3)
        )
    )
    assert value.model_dump(mode="json") == {
        "schema_version": ANALYSIS_SCHEMA_VERSION,
        "comparison_policy_version": "comparison-v1",
        "materiality_policy_version": "materiality-v1",
        "selector": {
            "tender_id": str(uid(1)),
            "baseline_state_id": str(uid(2)),
            "target_state_id": str(uid(3)),
        },
        "unresolved_artifact_ids": [],
    }


def test_selector_rejects_same_baseline_and_target():
    with pytest.raises(ValidationError, match="snapshots must be distinct"):
        AnalysisSelector(tender_id=uid(1), baseline_state_id=uid(2), target_state_id=uid(2))


def test_unresolved_artifact_scope_is_canonical():
    selector = AnalysisSelector(tender_id=uid(1), baseline_state_id=uid(2), target_state_id=uid(3))
    left = AnalysisInput(selector=selector, unresolved_artifact_ids=(uid(5), uid(4)))
    right = AnalysisInput(selector=selector, unresolved_artifact_ids=(uid(4), uid(5)))
    assert left.unresolved_artifact_ids == right.unresolved_artifact_ids
    assert canonical_analysis_fingerprint(left) == canonical_analysis_fingerprint(right)


def test_fingerprint_binds_all_versioned_semantic_inputs():
    selector = AnalysisSelector(tender_id=uid(1), baseline_state_id=uid(2), target_state_id=uid(3))
    base = AnalysisInput(selector=selector)
    scoped = AnalysisInput(selector=selector, unresolved_artifact_ids=(uid(8),))
    assert canonical_analysis_fingerprint(base) != canonical_analysis_fingerprint(scoped)


def test_findings_have_canonical_order_and_keep_independent_dimensions():
    def finding(identity, category):
        return CanonicalFinding(
            finding_id=uid(identity),
            operation_id=uid(identity + 100),
            source_document_id=uid(identity + 200),
            requirement_id=uid(30),
            from_state_id=uid(40),
            to_state_id=uid(41),
            operation=OperationKind.UPDATE,
            category=category,
            application_status=ApplicationStatus.APPLIED,
            semantic_status=SemanticStatus.UNDETERMINED,
            comparison_reason=ComparisonReason.EQUAL_NORMALIZED_RAW_CHANGED,
            materiality=MaterialityOutcome.UNDETERMINED,
            materiality_reason=MaterialityReason.PREREQUISITE_UNKNOWN,
        )

    left = finding(11, ProcurementCategory.DATE)
    right = finding(12, ProcurementCategory.TENDER_METADATA)
    assert canonical_findings((right, left)) == (left, right)
    forward = canonical_findings((left, right))
    reverse = canonical_findings((right, left))
    assert tuple(item.model_dump(mode="json") for item in forward) == tuple(
        item.model_dump(mode="json") for item in reverse
    )
    assert {item.operation_id for item in forward} == {uid(111), uid(112)}
    assert left.application_status == ApplicationStatus.APPLIED
    assert left.semantic_status == SemanticStatus.UNDETERMINED
    assert left.materiality == MaterialityOutcome.UNDETERMINED


def test_incomplete_coverage_must_keep_an_explicit_reason():
    with pytest.raises(ValidationError, match="needs an explicit reason"):
        Coverage(status=CoverageStatus.UNKNOWN)
    assert Coverage(status=CoverageStatus.INCOMPLETE, reasons=("history_unavailable",))
