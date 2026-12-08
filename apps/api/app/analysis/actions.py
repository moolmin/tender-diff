"""Deterministic review recommendations derived from supplied analysis inputs."""

from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import model_validator

from app.analysis.contracts import (
    ActionReference,
    ApplicationStatus,
    CanonicalFinding,
    FindingReference,
    MaterialityOutcome,
    canonical_analysis_fingerprint,
    canonical_findings,
)
from app.domain.models import DomainModel, ReviewIssue


class ActionScope(StrEnum):
    CURRENT = "current"
    HISTORICAL = "historical"


class DerivedAction(DomainModel):
    reference: ActionReference
    scope: ActionScope
    text: str


class ActionCollection(DomainModel):
    actions: tuple[DerivedAction, ...] = ()

    @model_validator(mode="after")
    def unique_ids(self) -> "ActionCollection":
        ids = tuple(action.reference.action_id for action in self.actions)
        if len(set(ids)) != len(ids):
            raise ValueError("Action identities must be unique")
        return self


class _ActionIdentity(DomainModel):
    finding_ids: tuple[UUID, ...] = ()
    issue_id: UUID | None = None
    scope: ActionScope
    text: str


def derive_actions(
    findings: tuple[CanonicalFinding, ...],
    *,
    review_issues: tuple[ReviewIssue, ...] = (),
    finding_scope: ActionScope,
    issue_scope: ActionScope,
) -> ActionCollection:
    """Create review recommendations with explicit time scope and source references.

    Explicit successor references identify later canonical findings, including
    when intermediate no-op or metadata-only events were omitted from findings.
    """
    ordered = canonical_findings(findings)
    if len({finding.finding_id for finding in ordered}) != len(ordered):
        raise ValueError("Finding identities must be unique")
    if any(item.application_status != ApplicationStatus.APPLIED for item in ordered):
        raise ValueError("Only applied canonical findings can produce actions")
    issues = tuple(sorted(review_issues, key=lambda issue: str(issue.id)))
    if len({issue.id for issue in issues}) != len(issues):
        raise ValueError("Review issue identities must be unique")
    superseded = _validated_superseded_findings(ordered)
    actions: list[DerivedAction] = []
    for finding in ordered:
        if finding.materiality == MaterialityOutcome.NON_MATERIAL:
            continue
        scope = ActionScope.HISTORICAL if finding.finding_id in superseded else finding_scope
        if finding.materiality == MaterialityOutcome.MATERIAL:
            text = "Review the recorded procurement change and its cited evidence."
        else:
            text = "Review the finding because its materiality remains undetermined."
        actions.append(
            _make_action(
                finding_ids=(finding.finding_id,),
                issue_id=None,
                scope=scope,
                text=text,
            )
        )
    for issue in issues:
        if issue.resolved_at is not None:
            continue
        actions.append(
            _make_action(
                finding_ids=(),
                issue_id=issue.id,
                scope=issue_scope,
                text="Review the explicitly supplied unresolved review issue.",
            )
        )
    actions.sort(key=lambda action: str(action.reference.action_id))
    return ActionCollection(actions=tuple(actions))


def _make_action(
    *, finding_ids: tuple[UUID, ...], issue_id: UUID | None, scope: ActionScope, text: str
) -> DerivedAction:
    identity = _ActionIdentity(
        finding_ids=tuple(sorted(finding_ids, key=str)),
        issue_id=issue_id,
        scope=scope,
        text=text,
    )
    action_id = uuid5(
        NAMESPACE_URL,
        f"tenderdiff:analysis-action:{canonical_analysis_fingerprint(identity)}",
    )
    return DerivedAction(
        reference=ActionReference(
            action_id=action_id,
            findings=(None if not finding_ids else FindingReference(finding_ids=finding_ids)),
            issue_ids=() if issue_id is None else (issue_id,),
        ),
        scope=scope,
        text=text,
    )


def _validated_superseded_findings(findings: tuple[CanonicalFinding, ...]) -> set[UUID]:
    by_id = {finding.finding_id: finding for finding in findings}
    successor_by_id: dict[UUID, UUID] = {}
    eligible = {MaterialityOutcome.MATERIAL, MaterialityOutcome.UNDETERMINED}
    for finding in findings:
        successor_id = finding.superseded_by_finding_id
        if successor_id is None:
            continue
        successor = by_id.get(successor_id)
        if successor is None:
            raise ValueError("Superseding finding reference must resolve within supplied findings")
        if successor.finding_id == finding.finding_id:
            raise ValueError("A finding cannot supersede itself")
        if (successor.requirement_id, successor.fact_lineage_id) != (
            finding.requirement_id,
            finding.fact_lineage_id,
        ):
            raise ValueError("Superseding finding must concern the same requirement or fact")
        if successor.materiality not in eligible:
            raise ValueError("Superseding finding must be material or undetermined")
        successor_by_id[finding.finding_id] = successor_id

    for finding_id in successor_by_id:
        seen: set[UUID] = set()
        current = finding_id
        while current in successor_by_id:
            if current in seen:
                raise ValueError("Superseding finding references must not form a cycle")
            seen.add(current)
            current = successor_by_id[current]
    return set(successor_by_id)
