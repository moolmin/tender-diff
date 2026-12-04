from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.analysis.actions import ActionScope, derive_actions
from app.analysis.comparison import compare_values
from app.analysis.contracts import (
    ComparisonReason,
    MaterialityOutcome,
    MaterialityReason,
    SemanticStatus,
)
from app.analysis.materiality import (
    aggregate_coverage,
    build_applied_revision_events,
    build_canonical_findings,
    classify_materiality,
)
from app.domain.metadata import NormalizedSemantics, RequirementMetadata
from app.domain.models import (
    ChangeRecord,
    DateValue,
    DecimalValue,
    OperationKind,
    Requirement,
    TextValue,
)
from app.extraction.models import ProcurementCategory
from app.reconciliation.models import CoverageStatus, DocumentCoverage
from app.reconciliation.reconstruction import RequirementRevision, RevisionMembership

_SUPPORTED = {
    ProcurementCategory.DATE: (
        MaterialityReason.DATE_ADDED,
        MaterialityReason.DATE_REMOVED,
        MaterialityReason.DATE_CHANGED,
    ),
    ProcurementCategory.ELIGIBILITY: (
        MaterialityReason.ELIGIBILITY_ADDED,
        MaterialityReason.ELIGIBILITY_REMOVED,
        MaterialityReason.ELIGIBILITY_CHANGED,
    ),
    ProcurementCategory.MANDATORY_REQUIREMENT: (
        MaterialityReason.MANDATORY_ADDED,
        MaterialityReason.MANDATORY_REMOVED,
        MaterialityReason.MANDATORY_CHANGED,
    ),
    ProcurementCategory.SUBMISSION_DOCUMENT: (
        MaterialityReason.SUBMISSION_DOCUMENT_ADDED,
        MaterialityReason.SUBMISSION_DOCUMENT_REMOVED,
        MaterialityReason.SUBMISSION_DOCUMENT_CHANGED,
    ),
    ProcurementCategory.SUBMISSION_INSTRUCTION: (
        MaterialityReason.SUBMISSION_INSTRUCTION_ADDED,
        MaterialityReason.SUBMISSION_INSTRUCTION_REMOVED,
        MaterialityReason.SUBMISSION_INSTRUCTION_CHANGED,
    ),
    ProcurementCategory.EVALUATION_CRITERION: (
        MaterialityReason.EVALUATION_ADDED,
        MaterialityReason.EVALUATION_REMOVED,
        MaterialityReason.EVALUATION_CHANGED,
    ),
    ProcurementCategory.FINANCIAL_REQUIREMENT: (
        MaterialityReason.FINANCIAL_ADDED,
        MaterialityReason.FINANCIAL_REMOVED,
        MaterialityReason.FINANCIAL_CHANGED,
    ),
    ProcurementCategory.INSURANCE_REQUIREMENT: (
        MaterialityReason.INSURANCE_ADDED,
        MaterialityReason.INSURANCE_REMOVED,
        MaterialityReason.INSURANCE_CHANGED,
    ),
    ProcurementCategory.BONDING_REQUIREMENT: (
        MaterialityReason.BONDING_ADDED,
        MaterialityReason.BONDING_REMOVED,
        MaterialityReason.BONDING_CHANGED,
    ),
}


def test_no_applied_changes_produce_no_revision_events():
    context = SimpleNamespace(
        applied_events=(),
        revision_memberships=(),
        reconstruction=SimpleNamespace(prior_revisions=()),
    )
    assert build_applied_revision_events(context) == ()


_UNSUPPORTED = {
    ProcurementCategory.TENDER_METADATA: MaterialityReason.TENDER_METADATA_UNSUPPORTED,
    ProcurementCategory.AMENDMENT_INSTRUCTION: MaterialityReason.AMENDMENT_INSTRUCTION_UNSUPPORTED,
    ProcurementCategory.OTHER_REQUIREMENT: MaterialityReason.CATEGORY_UNSUPPORTED,
}


def _metadata(category, *, kind=None, value=None, unit=None, currency=None, timezone=None):
    normalized = (
        NormalizedSemantics(
            status="normalized",
            version="test-v1",
            kind=kind,
            value=value,
            operator="minimum",
            unit=unit,
            currency=currency,
            timezone=timezone,
        )
        if kind
        else NormalizedSemantics(status="unknown")
    )
    return RequirementMetadata(
        category=category,
        normalized=normalized,
        category_decision_id=uuid4(),
        normalized_decision_id=uuid4() if kind else None,
    )


def _change(kind):
    return ChangeRecord(
        tender_id=uuid4(),
        source_document_id=uuid4(),
        operation_id=uuid4(),
        requirement_id=uuid4(),
        kind=kind,
        previous_value=None if kind == OperationKind.ADD else TextValue(value="old"),
        new_value=None if kind == OperationKind.REMOVE else TextValue(value="new"),
        evidence_ids=(uuid4(),),
        from_state_id=uuid4(),
        to_state_id=uuid4(),
    )


def _assert_finding_lineage_matches_events(findings, events):
    events_by_id = {event.id: event for event in events}
    assert all(finding.finding_id in events_by_id for finding in findings)
    for finding in findings:
        event = events_by_id[finding.finding_id]
        assert finding.operation_id == event.operation_id
        assert finding.source_document_id == event.source_document_id
        assert finding.from_state_id == event.from_state_id
        assert finding.to_state_id == event.to_state_id


@pytest.mark.parametrize(("category", "reasons"), _SUPPORTED.items())
def test_materiality_v1_supported_category_reason_codes(category, reasons):
    if category == ProcurementCategory.DATE:
        before = _metadata(category, kind="date", value="2027-01-01")
        after = _metadata(category, kind="date", value="2027-02-01")
        change = _change(OperationKind.UPDATE).model_copy(
            update={
                "previous_value": DateValue(value=date(2027, 1, 1)),
                "new_value": DateValue(value=date(2027, 2, 1)),
            }
        )
    elif category in {
        ProcurementCategory.FINANCIAL_REQUIREMENT,
        ProcurementCategory.BONDING_REQUIREMENT,
        ProcurementCategory.INSURANCE_REQUIREMENT,
    }:
        before = _metadata(category, kind="money", value="10", currency="USD")
        after = _metadata(category, kind="money", value="20", currency="USD")
        change = _change(OperationKind.UPDATE).model_copy(
            update={
                "previous_value": DecimalValue(value=Decimal("10")),
                "new_value": DecimalValue(value=Decimal("20")),
            }
        )
    else:
        before = _metadata(category, kind="quantity", value="1", unit="projects")
        after = _metadata(category, kind="quantity", value="2", unit="projects")
        change = _change(OperationKind.UPDATE).model_copy(
            update={
                "previous_value": TextValue(value="1 project"),
                "new_value": TextValue(value="2 projects"),
            }
        )

    comparison = compare_values(
        change.previous_value,
        change.new_value,
        before,
        after,
    )
    expected_comparison_reason = (
        ComparisonReason.TYPED_VALUE_CHANGED
        if category == ProcurementCategory.DATE
        or category
        in {
            ProcurementCategory.FINANCIAL_REQUIREMENT,
            ProcurementCategory.BONDING_REQUIREMENT,
            ProcurementCategory.INSURANCE_REQUIREMENT,
        }
        else ComparisonReason.APPROVED_VALUE_CHANGED
    )
    assert comparison.semantic_status == SemanticStatus.DIFFERENT
    assert comparison.reason == expected_comparison_reason

    result = classify_materiality(
        change,
        before_metadata=before,
        after_metadata=after,
        semantic_status=comparison.semantic_status,
        comparison_reason=comparison.reason,
        has_evidence=True,
    )
    assert result == (category, MaterialityOutcome.MATERIAL, reasons[2])

    added = classify_materiality(
        _change(OperationKind.ADD),
        before_metadata=None,
        after_metadata=_metadata(category),
        semantic_status=SemanticStatus.NOT_APPLICABLE,
        comparison_reason=ComparisonReason.IDENTICAL,
        has_evidence=True,
    )
    removed = classify_materiality(
        _change(OperationKind.REMOVE),
        before_metadata=_metadata(category),
        after_metadata=None,
        semantic_status=SemanticStatus.NOT_APPLICABLE,
        comparison_reason=ComparisonReason.IDENTICAL,
        has_evidence=True,
    )
    assert added == (category, MaterialityOutcome.MATERIAL, reasons[0])
    assert removed == (category, MaterialityOutcome.MATERIAL, reasons[1])


@pytest.mark.parametrize(("category", "reason"), _UNSUPPORTED.items())
def test_materiality_v1_unsupported_category_rows(category, reason):
    result = classify_materiality(
        _change(OperationKind.ADD),
        before_metadata=None,
        after_metadata=_metadata(category),
        semantic_status=SemanticStatus.NOT_APPLICABLE,
        comparison_reason=ComparisonReason.IDENTICAL,
        has_evidence=True,
    )
    assert result == (category, MaterialityOutcome.UNDETERMINED, reason)


@pytest.mark.parametrize(
    "category",
    [
        ProcurementCategory.ELIGIBILITY,
        ProcurementCategory.MANDATORY_REQUIREMENT,
        ProcurementCategory.SUBMISSION_DOCUMENT,
        ProcurementCategory.SUBMISSION_INSTRUCTION,
        ProcurementCategory.EVALUATION_CRITERION,
    ],
)
def test_typed_updates_without_approved_normalized_semantics_are_undetermined(category):
    before = _metadata(category)
    after = _metadata(category)
    change = _change(OperationKind.UPDATE).model_copy(
        update={
            "previous_value": DecimalValue(value=Decimal("1")),
            "new_value": DecimalValue(value=Decimal("2")),
        }
    )
    comparison = compare_values(
        change.previous_value,
        change.new_value,
        before,
        after,
    )
    assert comparison.semantic_status == SemanticStatus.DIFFERENT
    assert comparison.reason == ComparisonReason.TYPED_VALUE_CHANGED
    assert classify_materiality(
        change,
        before_metadata=before,
        after_metadata=after,
        semantic_status=comparison.semantic_status,
        comparison_reason=comparison.reason,
        has_evidence=True,
    ) == (
        category,
        MaterialityOutcome.UNDETERMINED,
        MaterialityReason.PREREQUISITE_UNKNOWN,
    )


@pytest.mark.parametrize(
    "before,after,status,reason",
    [
        (None, None, SemanticStatus.DIFFERENT, ComparisonReason.TYPED_VALUE_CHANGED),
        (
            _metadata(ProcurementCategory.ELIGIBILITY),
            None,
            SemanticStatus.DIFFERENT,
            ComparisonReason.TYPED_VALUE_CHANGED,
        ),
        (
            _metadata(ProcurementCategory.ELIGIBILITY),
            _metadata(ProcurementCategory.ELIGIBILITY),
            SemanticStatus.UNDETERMINED,
            ComparisonReason.EQUAL_NORMALIZED_RAW_CHANGED,
        ),
    ],
)
def test_missing_authorization_semantics_or_evidence_fall_back(before, after, status, reason):
    result = classify_materiality(
        _change(OperationKind.UPDATE),
        before_metadata=before,
        after_metadata=after,
        semantic_status=status,
        comparison_reason=reason,
        has_evidence=True,
    )
    assert result[1:] == (
        MaterialityOutcome.UNDETERMINED,
        MaterialityReason.PREREQUISITE_UNKNOWN,
    )
    metadata = after or before
    assert classify_materiality(
        _change(OperationKind.UPDATE),
        before_metadata=metadata,
        after_metadata=metadata,
        semantic_status=SemanticStatus.DIFFERENT,
        comparison_reason=ComparisonReason.TYPED_VALUE_CHANGED,
        has_evidence=False,
    )[1:] == (MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN)


@pytest.mark.parametrize(
    "category,kind,unit,currency",
    [
        (ProcurementCategory.DATE, "datetime", None, None),
        (ProcurementCategory.FINANCIAL_REQUIREMENT, "money", None, None),
        (ProcurementCategory.FINANCIAL_REQUIREMENT, "quantity", None, None),
        (ProcurementCategory.INSURANCE_REQUIREMENT, "quantity", None, None),
        (ProcurementCategory.BONDING_REQUIREMENT, "quantity", None, None),
    ],
)
def test_update_semantics_require_compatible_category_prerequisites(category, kind, unit, currency):
    left = _metadata(category, kind=kind, value="1", unit=unit, currency=currency)
    right = _metadata(category, kind=kind, value="2", unit=unit, currency=currency)
    result = classify_materiality(
        _change(OperationKind.UPDATE),
        before_metadata=left,
        after_metadata=right,
        semantic_status=SemanticStatus.DIFFERENT,
        comparison_reason=ComparisonReason.APPROVED_VALUE_CHANGED,
        has_evidence=True,
    )
    assert result[1:] == (MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN)


@pytest.mark.parametrize(
    "before,after",
    [
        (
            _metadata(
                ProcurementCategory.FINANCIAL_REQUIREMENT, kind="money", value="1", currency="USD"
            ),
            _metadata(
                ProcurementCategory.FINANCIAL_REQUIREMENT, kind="money", value="2", currency="EUR"
            ),
        ),
        (
            _metadata(
                ProcurementCategory.FINANCIAL_REQUIREMENT, kind="quantity", value="1", unit="people"
            ),
            _metadata(
                ProcurementCategory.FINANCIAL_REQUIREMENT,
                kind="quantity",
                value="2",
                unit="projects",
            ),
        ),
        (
            _metadata(ProcurementCategory.DATE, kind="datetime", value="2027-01-01T00:00:00+00:00"),
            _metadata(ProcurementCategory.DATE, kind="datetime", value="2027-01-02T00:00:00+00:00"),
        ),
        (
            _metadata(ProcurementCategory.ELIGIBILITY),
            _metadata(ProcurementCategory.MANDATORY_REQUIREMENT),
        ),
    ],
)
def test_incompatible_metadata_falls_back_to_unknown(before, after):
    if before.normalized.kind == "datetime":
        before = before.model_copy(
            update={"normalized": before.normalized.model_copy(update={"timezone": "UTC"})}
        )
        after = after.model_copy(
            update={
                "normalized": after.normalized.model_copy(update={"timezone": "America/New_York"})
            }
        )
    result = classify_materiality(
        _change(OperationKind.UPDATE),
        before_metadata=before,
        after_metadata=after,
        semantic_status=SemanticStatus.DIFFERENT,
        comparison_reason=ComparisonReason.APPROVED_VALUE_CHANGED,
        has_evidence=True,
    )
    assert result[1:] == (MaterialityOutcome.UNDETERMINED, MaterialityReason.PREREQUISITE_UNKNOWN)


@pytest.mark.parametrize(
    "category,kind,before_value,after_value,unit,currency,timezone,reason",
    [
        (
            ProcurementCategory.DATE,
            "datetime",
            "2027-01-01T10:00:00+00:00",
            "2027-01-02T10:00:00+00:00",
            None,
            None,
            "UTC",
            MaterialityReason.DATE_CHANGED,
        ),
        (
            ProcurementCategory.FINANCIAL_REQUIREMENT,
            "quantity",
            "1",
            "2",
            "projects",
            None,
            None,
            MaterialityReason.FINANCIAL_CHANGED,
        ),
        (
            ProcurementCategory.INSURANCE_REQUIREMENT,
            "duration",
            "1",
            "2",
            "years",
            None,
            None,
            MaterialityReason.INSURANCE_CHANGED,
        ),
        (
            ProcurementCategory.BONDING_REQUIREMENT,
            "money",
            "100",
            "200",
            None,
            "USD",
            None,
            MaterialityReason.BONDING_CHANGED,
        ),
    ],
)
def test_normalized_temporal_financial_insurance_and_bonding_prerequisites(
    category, kind, before_value, after_value, unit, currency, timezone, reason
):
    before = _metadata(
        category,
        kind=kind,
        value=before_value,
        unit=unit,
        currency=currency,
        timezone=timezone,
    )
    after = _metadata(
        category,
        kind=kind,
        value=after_value,
        unit=unit,
        currency=currency,
        timezone=timezone,
    )
    assert classify_materiality(
        _change(OperationKind.UPDATE),
        before_metadata=before,
        after_metadata=after,
        semantic_status=SemanticStatus.DIFFERENT,
        comparison_reason=ComparisonReason.APPROVED_VALUE_CHANGED,
        has_evidence=True,
    ) == (category, MaterialityOutcome.MATERIAL, reason)


def test_coverage_distinguishes_empty_incomplete_unknown_and_complete():
    assert aggregate_coverage(()).status.value == "unknown"
    assert (
        aggregate_coverage(
            (DocumentCoverage(source_document_id=uuid4(), status=CoverageStatus.COMPLETE),)
        ).status.value
        == "complete"
    )
    assert (
        aggregate_coverage(
            (
                DocumentCoverage(
                    source_document_id=uuid4(),
                    status=CoverageStatus.INCOMPLETE,
                    reason="partial",
                ),
            )
        ).status.value
        == "incomplete"
    )
    assert (
        aggregate_coverage(
            (
                DocumentCoverage(
                    source_document_id=uuid4(), status=CoverageStatus.UNKNOWN, reason="unavailable"
                ),
            )
        ).status.value
        == "unknown"
    )


def test_materiality_matrix_accounts_for_every_procurement_category():
    assert set(_SUPPORTED) | set(_UNSUPPORTED) == set(ProcurementCategory)


def test_metadata_only_revision_is_not_an_obligation_finding():
    tender_id, source_id, requirement_id = uuid4(), uuid4(), uuid4()
    state_before, state_after = uuid4(), uuid4()
    evidence_id = uuid4()
    requirement = Requirement(
        id=requirement_id,
        tender_id=tender_id,
        name="submission date",
        value=TextValue(value="June 1"),
        evidence_ids=(evidence_id,),
    )
    before_revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=state_before,
        source_document_id=source_id,
        metadata=_metadata(ProcurementCategory.DATE),
    )
    after_revision = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=state_after,
        source_document_id=source_id,
        metadata=_metadata(ProcurementCategory.SUBMISSION_INSTRUCTION),
    )
    change = ChangeRecord(
        tender_id=tender_id,
        source_document_id=source_id,
        operation_id=uuid4(),
        requirement_id=requirement_id,
        kind=OperationKind.UPDATE,
        previous_value=requirement.value,
        new_value=requirement.value,
        evidence_ids=(evidence_id,),
        from_state_id=state_before,
        to_state_id=state_after,
    )
    context = SimpleNamespace(
        tender_id=tender_id,
        applied_events=(change,),
        revision_memberships=(
            RevisionMembership(
                state_id=state_before,
                requirement_id=requirement_id,
                revision_id=before_revision.id,
            ),
            RevisionMembership(
                state_id=state_after,
                requirement_id=requirement_id,
                revision_id=after_revision.id,
            ),
        ),
        evidence=(
            SimpleNamespace(id=evidence_id, tender_id=tender_id, source_document_id=source_id),
        ),
        reconstruction=SimpleNamespace(prior_revisions=(before_revision, after_revision)),
    )
    assert build_canonical_findings(context) == ()
    assert build_applied_revision_events(context)[0].model_dump(mode="json") == {
        "change_id": str(change.id),
        "operation_id": str(change.operation_id),
        "source_document_id": str(source_id),
        "requirement_id": str(requirement_id),
        "from_state_id": str(state_before),
        "to_state_id": str(state_after),
        "operation": "update",
        "previous_revision_id": str(before_revision.id),
        "revision_id": str(after_revision.id),
        "evidence_ids": [str(evidence_id)],
        "comparison_reason": "metadata_only",
    }


@pytest.mark.parametrize("intermediate_kind", ("metadata_only", "identical_noop"))
def test_later_finding_supersedes_across_omitted_intermediate_revision(intermediate_kind):
    tender_id, source_id, requirement_id, evidence_id = uuid4(), uuid4(), uuid4(), uuid4()
    state_ids = tuple(uuid4() for _ in range(4))
    date_values = tuple(
        date.fromisoformat(value)
        for value in (
            "2027-01-01",
            "2027-02-01",
            "2027-02-01",
            "2027-03-01",
        )
    )
    values = tuple(DateValue(value=value) for value in date_values)
    before_metadata = _metadata(ProcurementCategory.DATE, kind="date", value="2027-02-01")
    after_metadata = (
        _metadata(ProcurementCategory.DATE, kind="date", value="2027-02-01")
        if intermediate_kind == "metadata_only"
        else before_metadata
    )
    metadata_by_state = (before_metadata, before_metadata, after_metadata, after_metadata)
    revisions = tuple(
        RequirementRevision(
            id=uuid4(),
            requirement=Requirement(
                id=requirement_id,
                tender_id=tender_id,
                name="submission date",
                value=values[index],
                evidence_ids=(evidence_id,),
            ),
            introduced_in_state_id=state_ids[index],
            source_document_id=source_id,
            metadata=metadata_by_state[index],
        )
        for index in range(4)
    )
    events = tuple(
        ChangeRecord(
            tender_id=tender_id,
            source_document_id=source_id,
            operation_id=uuid4(),
            requirement_id=requirement_id,
            kind=OperationKind.UPDATE,
            previous_value=values[index],
            new_value=values[index + 1],
            evidence_ids=(evidence_id,),
            from_state_id=state_ids[index],
            to_state_id=state_ids[index + 1],
        )
        for index in range(3)
    )
    context = SimpleNamespace(
        tender_id=tender_id,
        applied_events=events,
        revision_memberships=tuple(
            RevisionMembership(
                state_id=state_ids[index],
                requirement_id=requirement_id,
                revision_id=revisions[index].id,
            )
            for index in range(4)
        ),
        evidence=(
            SimpleNamespace(id=evidence_id, tender_id=tender_id, source_document_id=source_id),
        ),
        reconstruction=SimpleNamespace(prior_revisions=revisions),
    )

    findings = build_canonical_findings(context)
    by_id = {item.finding_id: item for item in findings}

    assert context.applied_events == events
    assert tuple(item.change_id for item in build_applied_revision_events(context)) == tuple(
        item.id for item in events
    )
    assert events[1].id not in by_id
    assert set(by_id) == {events[0].id, events[2].id}
    _assert_finding_lineage_matches_events(findings, events)
    assert by_id[events[0].id].superseded_by_finding_id == events[2].id
    assert by_id[events[2].id].superseded_by_finding_id is None
    assert all(item.materiality == MaterialityOutcome.MATERIAL for item in findings)
    actions = derive_actions(
        findings,
        finding_scope=ActionScope.CURRENT,
        issue_scope=ActionScope.CURRENT,
    )
    action_by_finding = {
        action.reference.findings.finding_ids[0]: action
        for action in actions.actions
        if action.reference.findings is not None
    }
    assert action_by_finding[events[0].id].scope == ActionScope.HISTORICAL
    assert action_by_finding[events[2].id].scope == ActionScope.CURRENT


def test_add_remove_readd_event_sequence_links_each_eligible_successor():
    tender_id, source_id, requirement_id, evidence_id = uuid4(), uuid4(), uuid4(), uuid4()
    state_before, state_added, state_removed, state_readded = (uuid4() for _ in range(4))
    value = DateValue(value=date(2027, 6, 1))
    metadata = _metadata(ProcurementCategory.DATE, kind="date", value="2027-06-01")
    requirement = Requirement(
        id=requirement_id,
        tender_id=tender_id,
        name="submission date",
        value=value,
        evidence_ids=(evidence_id,),
    )
    revision_added = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=state_added,
        source_document_id=source_id,
        metadata=metadata,
    )
    revision_readded = RequirementRevision(
        id=uuid4(),
        requirement=requirement,
        introduced_in_state_id=state_readded,
        source_document_id=source_id,
        metadata=metadata,
    )
    events = (
        ChangeRecord(
            tender_id=tender_id,
            source_document_id=source_id,
            operation_id=uuid4(),
            requirement_id=requirement_id,
            kind=OperationKind.ADD,
            previous_value=None,
            new_value=value,
            evidence_ids=(evidence_id,),
            from_state_id=state_before,
            to_state_id=state_added,
        ),
        ChangeRecord(
            tender_id=tender_id,
            source_document_id=source_id,
            operation_id=uuid4(),
            requirement_id=requirement_id,
            kind=OperationKind.REMOVE,
            previous_value=value,
            new_value=None,
            evidence_ids=(evidence_id,),
            from_state_id=state_added,
            to_state_id=state_removed,
        ),
        ChangeRecord(
            tender_id=tender_id,
            source_document_id=source_id,
            operation_id=uuid4(),
            requirement_id=requirement_id,
            kind=OperationKind.ADD,
            previous_value=None,
            new_value=value,
            evidence_ids=(evidence_id,),
            from_state_id=state_removed,
            to_state_id=state_readded,
        ),
    )
    context = SimpleNamespace(
        tender_id=tender_id,
        applied_events=events,
        revision_memberships=(
            RevisionMembership(
                state_id=state_added,
                requirement_id=requirement_id,
                revision_id=revision_added.id,
            ),
            RevisionMembership(
                state_id=state_readded,
                requirement_id=requirement_id,
                revision_id=revision_readded.id,
            ),
        ),
        evidence=(
            SimpleNamespace(id=evidence_id, tender_id=tender_id, source_document_id=source_id),
        ),
        reconstruction=SimpleNamespace(prior_revisions=(revision_added, revision_readded)),
    )

    findings = build_canonical_findings(context)
    by_id = {item.finding_id: item for item in findings}
    assert tuple(item.id for item in context.applied_events) == tuple(item.id for item in events)
    assert tuple(item.change_id for item in build_applied_revision_events(context)) == (
        events[0].id,
        events[2].id,
    )
    removal_only = SimpleNamespace(
        applied_events=(events[1],),
        revision_memberships=context.revision_memberships,
        reconstruction=context.reconstruction,
    )
    assert build_applied_revision_events(removal_only) == ()
    _assert_finding_lineage_matches_events(findings, events)
    assert by_id[events[0].id].superseded_by_finding_id == events[1].id
    assert by_id[events[1].id].superseded_by_finding_id == events[2].id
    assert by_id[events[2].id].superseded_by_finding_id is None

    actions = derive_actions(
        findings,
        finding_scope=ActionScope.CURRENT,
        issue_scope=ActionScope.CURRENT,
    )
    action_by_finding = {
        action.reference.findings.finding_ids[0]: action
        for action in actions.actions
        if action.reference.findings is not None
    }
    assert action_by_finding[events[0].id].scope == ActionScope.HISTORICAL
    assert action_by_finding[events[1].id].scope == ActionScope.HISTORICAL
    assert action_by_finding[events[2].id].scope == ActionScope.CURRENT
