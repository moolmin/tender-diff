from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.analysis.actions import ActionScope, derive_actions
from app.analysis.contracts import (
    ActionReference,
    ApplicationStatus,
    CanonicalFinding,
    ComparisonReason,
    Coverage,
    CoverageStatus,
    FindingReference,
    MaterialityOutcome,
    MaterialityReason,
    SemanticStatus,
)
from app.analysis.summaries import AnalysisSummary, build_analysis_summary
from app.domain.models import OperationKind, ReviewIssue
from app.extraction.models import ProcurementCategory


def uid(value: int) -> UUID:
    return UUID(int=value)


def finding(
    identity: int,
    *,
    outcome: MaterialityOutcome = MaterialityOutcome.MATERIAL,
    requirement: int = 20,
    operation: OperationKind = OperationKind.UPDATE,
    revisions: tuple[UUID, ...] = (uid(30), uid(31)),
    evidence: tuple[UUID, ...] = (uid(40),),
    superseded_by: UUID | None = None,
) -> CanonicalFinding:
    return CanonicalFinding(
        finding_id=uid(identity),
        operation_id=uid(identity + 100),
        source_document_id=uid(identity + 200),
        requirement_id=uid(requirement),
        from_state_id=uid(32),
        to_state_id=uid(33),
        operation=operation,
        category=ProcurementCategory.DATE,
        application_status=ApplicationStatus.APPLIED,
        semantic_status=SemanticStatus.DIFFERENT,
        comparison_reason=ComparisonReason.TYPED_VALUE_CHANGED,
        materiality=outcome,
        materiality_reason=MaterialityReason.DATE_CHANGED,
        evidence_ids=evidence,
        revision_ids=revisions,
        superseded_by_finding_id=superseded_by,
    )


def issue(identity: int, *, resolved: bool = False) -> ReviewIssue:
    return ReviewIssue(
        id=uid(identity),
        tender_id=uid(1),
        kind="ambiguity",
        description="The supplied issue description is not converted into an obligation.",
        evidence_ids=(uid(40),),
        resolved_at=datetime(2025, 1, 1, tzinfo=UTC) if resolved else None,
    )


def test_summary_counts_descriptions_and_evidence_share_the_canonical_finding_set():
    findings = (
        finding(3, outcome=MaterialityOutcome.UNDETERMINED, evidence=(uid(41),)),
        finding(2, outcome=MaterialityOutcome.NON_MATERIAL, evidence=(uid(42),)),
        finding(1),
    )
    result = build_analysis_summary(
        findings,
        coverage=Coverage(status=CoverageStatus.COMPLETE),
    )

    assert result.finding_count == 3
    assert (result.material_count, result.non_material_count, result.undetermined_count) == (
        1,
        1,
        1,
    )
    assert result.reference.findings is not None
    assert result.reference.findings.finding_ids == (uid(1), uid(2), uid(3))
    assert (
        tuple(item.finding_id for item in result.descriptions)
        == result.reference.findings.finding_ids
    )
    assert tuple(item.evidence_ids for item in result.descriptions) == (
        (uid(40),),
        (uid(42),),
        (uid(41),),
    )
    assert "undetermined materiality" in result.descriptions[2].text


@pytest.mark.parametrize(
    ("coverage", "phrase"),
    [
        (Coverage(status=CoverageStatus.COMPLETE), "within complete coverage"),
        (
            Coverage(status=CoverageStatus.INCOMPLETE, reasons=("source_unprocessed",)),
            "coverage is incomplete",
        ),
        (
            Coverage(status=CoverageStatus.UNKNOWN, reasons=("coverage_unavailable",)),
            "coverage is unknown",
        ),
    ],
)
def test_zero_findings_preserve_coverage_and_never_overclaim(coverage, phrase):
    result = build_analysis_summary((), coverage=coverage)
    assert result.finding_count == 0
    assert result.reference.findings is None
    assert result.descriptions == ()
    assert phrase in result.text
    if coverage.status != CoverageStatus.COMPLETE:
        assert "does not establish absence of changes" in result.text


def test_summary_is_stable_across_input_order_and_cites_only_supplied_issues():
    values = (finding(2), finding(1))
    coverage = Coverage(status=CoverageStatus.INCOMPLETE, reasons=("unprocessed",))
    issue_values = (issue(9),)
    forward = build_analysis_summary(values, coverage=coverage, review_issues=issue_values)
    reverse = build_analysis_summary(
        tuple(reversed(values)), coverage=coverage, review_issues=issue_values
    )

    assert forward == reverse
    assert forward.review_issue_ids == (uid(9),)
    assert "may not cover all changes" in forward.text


def test_summary_rejects_duplicate_finding_identity_and_inconsistent_references():
    with pytest.raises(ValueError, match="Finding identities must be unique"):
        build_analysis_summary(
            (finding(1), finding(1)),
            coverage=Coverage(status=CoverageStatus.COMPLETE),
        )


def test_summary_and_actions_do_not_promote_non_applied_findings():
    proposal = finding(1).model_copy(update={"application_status": ApplicationStatus.PROPOSED})
    with pytest.raises(ValueError, match="Only applied canonical findings"):
        build_analysis_summary((proposal,), coverage=Coverage(status=CoverageStatus.COMPLETE))
    with pytest.raises(ValueError, match="Only applied canonical findings"):
        derive_actions(
            (proposal,),
            finding_scope=ActionScope.CURRENT,
            issue_scope=ActionScope.CURRENT,
        )
    with pytest.raises(ValidationError, match="descriptions must match"):
        AnalysisSummary(
            reference={
                "summary_id": uid(50),
                "findings": FindingReference(finding_ids=(uid(1),)),
            },
            coverage=Coverage(status=CoverageStatus.COMPLETE),
            finding_count=1,
            material_count=1,
            non_material_count=0,
            undetermined_count=0,
            text="inconsistent",
            descriptions=(),
        )


def test_actions_are_evidence_scoped_deterministic_and_explicitly_temporal():
    values = (
        finding(2, outcome=MaterialityOutcome.UNDETERMINED),
        finding(1),
        finding(3, outcome=MaterialityOutcome.NON_MATERIAL),
    )
    issue_values = (issue(8), issue(7, resolved=True))
    kwargs = {
        "review_issues": issue_values,
        "finding_scope": ActionScope.HISTORICAL,
        "issue_scope": ActionScope.CURRENT,
    }
    result = derive_actions(values, **kwargs)
    repeated = derive_actions(tuple(reversed(values)), **kwargs)

    assert result == repeated
    assert len(result.actions) == 3
    assert {action.scope for action in result.actions} == {
        ActionScope.CURRENT,
        ActionScope.HISTORICAL,
    }
    issue_action = next(action for action in result.actions if action.reference.issue_ids)
    assert issue_action.reference.issue_ids == (uid(8),)
    assert issue_action.scope == ActionScope.CURRENT
    assert all(action.text.startswith("Review") for action in result.actions)
    assert all(
        action.reference.findings is not None or action.reference.issue_ids
        for action in result.actions
    )
    assert all(
        action.reference.findings is None
        or set(action.reference.findings.finding_ids) <= {item.finding_id for item in values}
        for action in result.actions
    )
    assert all(
        set(action.reference.issue_ids) <= {item.id for item in issue_values}
        for action in result.actions
    )


def test_later_revision_link_demotes_superseded_finding_to_historical_scope():
    earlier = finding(1, superseded_by=uid(2), revisions=(uid(30), uid(31)))
    later = finding(2, revisions=(uid(31), uid(32)))

    result = derive_actions(
        (earlier, later),
        finding_scope=ActionScope.CURRENT,
        issue_scope=ActionScope.CURRENT,
    )

    by_finding = {
        action.reference.findings.finding_ids[0]: action
        for action in result.actions
        if action.reference.findings is not None
    }
    assert by_finding[uid(1)].scope == ActionScope.HISTORICAL
    assert by_finding[uid(2)].scope == ActionScope.CURRENT
    assert "requirement" not in by_finding[uid(1)].text.lower()


def test_add_remove_readd_successors_demote_each_prior_action_and_ignore_input_order():
    added = finding(1, operation=OperationKind.ADD, superseded_by=uid(2))
    removed = finding(2, operation=OperationKind.REMOVE, superseded_by=uid(3))
    readded = finding(3, operation=OperationKind.ADD)

    result = derive_actions(
        (readded, removed, added),
        finding_scope=ActionScope.CURRENT,
        issue_scope=ActionScope.CURRENT,
    )
    by_finding = {
        action.reference.findings.finding_ids[0]: action
        for action in result.actions
        if action.reference.findings is not None
    }
    assert by_finding[uid(1)].scope == ActionScope.HISTORICAL
    assert by_finding[uid(2)].scope == ActionScope.HISTORICAL
    assert by_finding[uid(3)].scope == ActionScope.CURRENT


@pytest.mark.parametrize(
    ("findings", "message"),
    [
        ((finding(1, superseded_by=uid(99)),), "must resolve"),
        (
            (finding(1, superseded_by=uid(2)), finding(2, requirement=21)),
            "same requirement",
        ),
        (
            (
                finding(1, superseded_by=uid(2)),
                finding(2, outcome=MaterialityOutcome.NON_MATERIAL),
            ),
            "material or undetermined",
        ),
    ],
)
def test_actions_reject_malformed_superseding_finding_references(findings, message):
    with pytest.raises(ValueError, match=message):
        derive_actions(
            findings,
            finding_scope=ActionScope.CURRENT,
            issue_scope=ActionScope.CURRENT,
        )


@pytest.mark.parametrize(
    ("findings", "issues"),
    [
        ((), ()),
        ((finding(1), finding(1)), ()),
        ((), (issue(1), issue(1))),
    ],
)
def test_actions_reject_missing_or_duplicate_source_identity(findings, issues):
    if not findings and not issues:
        with pytest.raises(ValidationError, match="at least one finding or issue"):
            ActionReference(action_id=uid(99))
    else:
        with pytest.raises(ValueError, match="identities must be unique"):
            derive_actions(
                findings,
                review_issues=issues,
                finding_scope=ActionScope.CURRENT,
                issue_scope=ActionScope.CURRENT,
            )
