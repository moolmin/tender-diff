"""Deterministic, evidence-linked summaries of canonical analysis findings."""

from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator

from app.analysis.contracts import (
    ApplicationStatus,
    CanonicalFinding,
    Coverage,
    FindingReference,
    MaterialityOutcome,
    SummaryReference,
    canonical_analysis_fingerprint,
    canonical_findings,
)
from app.domain.models import DomainModel, ReviewIssue


class FindingDescription(DomainModel):
    finding_id: UUID
    text: str
    evidence_ids: tuple[UUID, ...] = ()


class AnalysisSummary(DomainModel):
    reference: SummaryReference
    coverage: Coverage
    finding_count: int = Field(ge=0)
    material_count: int = Field(ge=0)
    non_material_count: int = Field(ge=0)
    undetermined_count: int = Field(ge=0)
    review_issue_ids: tuple[UUID, ...] = ()
    text: str
    descriptions: tuple[FindingDescription, ...] = ()

    @model_validator(mode="after")
    def internally_consistent(self) -> "AnalysisSummary":
        finding_ids = self.reference.findings.finding_ids if self.reference.findings else ()
        if self.finding_count != len(finding_ids):
            raise ValueError("Summary count must match its finding references")
        if (
            self.material_count + self.non_material_count + self.undetermined_count
            != self.finding_count
        ):
            raise ValueError("Summary materiality counts must total the finding count")
        if tuple(item.finding_id for item in self.descriptions) != finding_ids:
            raise ValueError("Summary descriptions must match its finding references")
        if len(set(self.review_issue_ids)) != len(self.review_issue_ids):
            raise ValueError("Summary review issue references must be unique")
        object.__setattr__(self, "review_issue_ids", tuple(sorted(self.review_issue_ids, key=str)))
        return self


class _SummaryIdentity(DomainModel):
    finding_fingerprints: tuple[str, ...]
    coverage: Coverage
    review_issue_ids: tuple[UUID, ...]


def build_analysis_summary(
    findings: tuple[CanonicalFinding, ...],
    *,
    coverage: Coverage,
    review_issues: tuple[ReviewIssue, ...] = (),
) -> AnalysisSummary:
    """Summarize only supplied findings, coverage, and explicit review observations."""
    ordered = canonical_findings(findings)
    _require_unique_findings(ordered)
    if any(item.application_status != ApplicationStatus.APPLIED for item in ordered):
        raise ValueError("Only applied canonical findings can be summarized")
    issues = tuple(sorted(review_issues, key=lambda issue: str(issue.id)))
    if len({issue.id for issue in issues}) != len(issues):
        raise ValueError("Review issue identities must be unique")
    counts = {
        outcome: sum(finding.materiality == outcome for finding in ordered)
        for outcome in MaterialityOutcome
    }
    descriptions = tuple(_describe(finding) for finding in ordered)
    text = _summary_text(len(ordered), counts, coverage)
    identity_input = _summary_identity_input(ordered, coverage, issues)
    summary_id = uuid5(
        NAMESPACE_URL,
        f"tenderdiff:analysis-summary:{canonical_analysis_fingerprint(identity_input)}",
    )
    return AnalysisSummary(
        reference=SummaryReference(
            summary_id=summary_id,
            findings=(
                None
                if not ordered
                else FindingReference(finding_ids=tuple(item.finding_id for item in ordered))
            ),
        ),
        coverage=coverage,
        finding_count=len(ordered),
        material_count=counts[MaterialityOutcome.MATERIAL],
        non_material_count=counts[MaterialityOutcome.NON_MATERIAL],
        undetermined_count=counts[MaterialityOutcome.UNDETERMINED],
        review_issue_ids=tuple(issue.id for issue in issues),
        text=text,
        descriptions=descriptions,
    )


def _summary_identity_input(
    findings: tuple[CanonicalFinding, ...], coverage: Coverage, issues: tuple[ReviewIssue, ...]
) -> DomainModel:
    fingerprints = tuple(
        canonical_analysis_fingerprint(
            finding.model_copy(
                update={
                    "evidence_ids": tuple(sorted(finding.evidence_ids, key=str)),
                    "revision_ids": tuple(sorted(finding.revision_ids, key=str)),
                }
            )
        )
        for finding in findings
    )
    return _SummaryIdentity(
        finding_fingerprints=fingerprints,
        coverage=coverage,
        review_issue_ids=tuple(issue.id for issue in issues),
    )


def _require_unique_findings(findings: tuple[CanonicalFinding, ...]) -> None:
    if len({finding.finding_id for finding in findings}) != len(findings):
        raise ValueError("Finding identities must be unique")


def _describe(finding: CanonicalFinding) -> FindingDescription:
    operation = finding.operation.value
    category = finding.category.value.replace("_", " ") if finding.category else "uncategorized"
    if finding.materiality == MaterialityOutcome.MATERIAL:
        classification = "classified as material"
    elif finding.materiality == MaterialityOutcome.NON_MATERIAL:
        classification = "classified as non-material"
    else:
        classification = "has undetermined materiality"
    return FindingDescription(
        finding_id=finding.finding_id,
        text=(
            f"The recorded {operation} for {category} {classification} "
            f"({finding.materiality_reason.value})."
        ),
        evidence_ids=tuple(sorted(finding.evidence_ids, key=str)),
    )


def _summary_text(count: int, counts: dict[MaterialityOutcome, int], coverage: Coverage) -> str:
    if count == 0:
        if coverage.status.value == "complete":
            return "No canonical findings were produced within complete coverage."
        return (
            f"No canonical findings were produced; coverage is {coverage.status.value}, "
            "so this does not establish absence of changes."
        )
    prefix = (
        f"{count} canonical finding(s): {counts[MaterialityOutcome.MATERIAL]} material, "
        f"{counts[MaterialityOutcome.NON_MATERIAL]} non-material, and "
        f"{counts[MaterialityOutcome.UNDETERMINED]} undetermined."
    )
    if coverage.status.value != "complete":
        return (
            f"{prefix} Coverage is {coverage.status.value}; the findings may not cover all changes."
        )
    return f"{prefix} Coverage is complete for the selected analysis inputs."
