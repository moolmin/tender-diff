import json
from dataclasses import asdict, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.extraction.models import CandidateStatus, InformationCandidate, ProcurementCategory
from app.extraction.normalization import normalize_value
from app.parsing.models import ParsedPage, ParsingStatus
from app.verification import (
    AcceptancePolicyStatus,
    EvidenceResolution,
    EvidenceResolutionStatus,
    EvidenceVerification,
    HumanDecisionKind,
    HumanReviewDecision,
    SemanticAssessment,
    SemanticStatus,
    SourceMatch,
    SourceMatchStatus,
    VerificationInputs,
    assess_semantics,
    evaluate_acceptance_policy,
    match_evidence,
)
from app.verification.models import CandidateReference, ParseArtifactReference
from app.verification.resolution import ResolvedEvidence


def setup_case(*, candidate_status=CandidateStatus.EXTRACTED, document_kind="original"):
    candidate = InformationCandidate(
        category=ProcurementCategory.MANDATORY_REQUIREMENT,
        name="minimum quantity",
        status=candidate_status,
        extracted_value="10 units" if candidate_status == CandidateStatus.EXTRACTED else None,
        evidence=({"quote": "10 units"},),
        issue=(
            "unclear"
            if candidate_status
            in {
                CandidateStatus.AMBIGUOUS,
                CandidateStatus.CONFLICTING,
                CandidateStatus.INSUFFICIENT_CONTEXT,
            }
            else None
        ),
    )
    inputs = VerificationInputs(
        extraction_run_id=uuid4(),
        extraction_artifact_sha256="a" * 64,
        document_kind=document_kind,
        candidate=CandidateReference(
            collection="requirements" if document_kind == "original" else "proposals",
            candidate_index=0,
            evidence_index=0,
        ),
        source_document_id=uuid4(),
        source_sha256="b" * 64,
        parse_artifact=ParseArtifactReference(run_id=uuid4(), artifact_sha256="c" * 64),
    )
    normalized = normalize_value(candidate.extracted_value, category=candidate.category)

    def json_value(item):
        if hasattr(item, "__dataclass_fields__"):
            return asdict(item)
        if isinstance(item, (date, datetime, Decimal)):
            return str(item)
        if hasattr(item, "value"):
            return item.value
        return str(item)

    candidate_json = candidate.model_dump(mode="json")
    resolved = ResolvedEvidence(
        inputs=inputs,
        resolution=EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
        candidate=candidate_json,
        normalization={
            "candidate": candidate_json,
            "value": json.loads(json.dumps(normalized, default=json_value)),
        },
        evidence=candidate.evidence[0].model_dump(mode="json"),
        page=ParsedPage(page_number=1, text="10 units", status=ParsingStatus.SUCCESS),
        normalization_version="procurement-values-v1",
    )
    match = match_evidence(resolved)
    semantic = assess_semantics(resolved, match)
    verification = EvidenceVerification(
        policy_version="verification-v1",
        implementation_version="implementation-v1",
        inputs=inputs,
        resolution=resolved.resolution,
        source_match=match,
        semantic=semantic,
    )
    return resolved, verification


def test_supported_unique_candidate_is_only_eligible_for_human_decision():
    resolved, verification = setup_case()
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert outcome.status == AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
    assert outcome == evaluate_acceptance_policy(resolved, verification)
    assert not hasattr(outcome, "accepted_fact")


@pytest.mark.parametrize(
    "candidate_status,expected,reason",
    [
        (
            CandidateStatus.EXTRACTED,
            AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION,
            "supported_unique_evidence",
        ),
        (
            CandidateStatus.NOT_FOUND,
            AcceptancePolicyStatus.REJECTED_FOR_POLICY,
            "candidate_status_disallowed",
        ),
        (
            CandidateStatus.EXPLICITLY_ABSENT,
            AcceptancePolicyStatus.REJECTED_FOR_POLICY,
            "candidate_status_disallowed",
        ),
        (CandidateStatus.AMBIGUOUS, AcceptancePolicyStatus.REVIEW_REQUIRED, "candidate_ambiguous"),
        (
            CandidateStatus.CONFLICTING,
            AcceptancePolicyStatus.REVIEW_REQUIRED,
            "candidate_conflicting",
        ),
        (
            CandidateStatus.INSUFFICIENT_CONTEXT,
            AcceptancePolicyStatus.REVIEW_REQUIRED,
            "candidate_insufficient_context",
        ),
    ],
)
def test_candidate_status_policy_matrix(candidate_status, expected, reason):
    resolved, verification = setup_case(candidate_status=candidate_status)
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert outcome.status == expected
    assert outcome.reason == reason


def test_amendment_candidate_is_disallowed():
    resolved, verification = setup_case(document_kind="amendment")
    assert (
        evaluate_acceptance_policy(resolved, verification).reason == "amendment_proposal_disallowed"
    )


def test_non_unique_or_non_supported_verification_requires_review():
    resolved, verification = setup_case()
    unresolved = verification.model_copy(
        update={"semantic": SemanticAssessment(status=SemanticStatus.UNASSESSED, diagnostic="test")}
    )
    assert (
        evaluate_acceptance_policy(resolved, unresolved).status
        == AcceptancePolicyStatus.REVIEW_REQUIRED
    )
    assert (
        evaluate_acceptance_policy(
            resolved,
            verification.model_copy(
                update={
                    "inputs": verification.inputs.model_copy(update={"source_sha256": "d" * 64})
                }
            ),
        ).reason
        == "verification_input_mismatch"
    )
    assert (
        evaluate_acceptance_policy(
            resolved,
            verification.model_copy(
                update={"source_match": SourceMatch(status=SourceMatchStatus.NOT_MATCHED)}
            ),
        ).status
        == AcceptancePolicyStatus.REVIEW_REQUIRED
    )
    contradicted = verification.model_copy(
        update={
            "semantic": SemanticAssessment(
                status=SemanticStatus.CONTRADICTED, rule_id="bounded-rule-v1"
            )
        }
    )
    assert (
        evaluate_acceptance_policy(resolved, contradicted).status
        == AcceptancePolicyStatus.REVIEW_REQUIRED
    )


def test_invalid_candidate_and_incomplete_normalization_are_not_eligible():
    resolved, verification = setup_case()
    invalid_candidate = replace(resolved, candidate={"invalid": True})
    assert evaluate_acceptance_policy(invalid_candidate, verification).reason == "candidate_invalid"
    missing_normalization = replace(
        resolved,
        normalization={"candidate": resolved.candidate, "value": {"status": "unsupported"}},
    )
    assert (
        evaluate_acceptance_policy(missing_normalization, verification).status
        == AcceptancePolicyStatus.REVIEW_REQUIRED
    )


def test_decisions_require_exact_provenance_rationale_and_timezone():
    resolved, verification = setup_case()
    policy = evaluate_acceptance_policy(resolved, verification)
    decision = HumanReviewDecision(
        decision=HumanDecisionKind.ACCEPT,
        rationale="Reviewed against the selected source evidence.",
        decided_at=datetime.now(UTC),
        policy=policy,
        verification=verification,
    )
    assert decision.reviewer == "local_unattributed"
    assert HumanReviewDecision.model_validate_json(decision.model_dump_json()) == decision
    with pytest.raises(ValidationError):
        decision.policy.status = AcceptancePolicyStatus.REVIEW_REQUIRED
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale=" ",
            decided_at=datetime.now(UTC),
            policy=policy,
            verification=verification,
        )
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Accepted",
            decided_at=datetime(2026, 1, 1),
            policy=policy,
            verification=verification,
        )
    mismatched = policy.model_copy(update={"verification_implementation_version": "stale"})
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.DEFER,
            rationale="Need more review.",
            decided_at=datetime.now(UTC),
            policy=mismatched,
            verification=verification,
        )


def test_cannot_accept_policy_ineligible_candidate():
    resolved, verification = setup_case()
    unresolved = verification.model_copy(
        update={"semantic": SemanticAssessment(status=SemanticStatus.UNASSESSED, diagnostic="test")}
    )
    policy = evaluate_acceptance_policy(resolved, unresolved)
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Accepted",
            decided_at=datetime.now(UTC),
            policy=policy,
            verification=unresolved,
        )


@pytest.mark.parametrize("kind", [HumanDecisionKind.REJECT, HumanDecisionKind.DEFER])
def test_reject_and_defer_are_explicit_review_decisions(kind):
    resolved, verification = setup_case()
    policy = evaluate_acceptance_policy(resolved, verification)
    decision = HumanReviewDecision(
        decision=kind,
        rationale="The reviewer recorded this outcome.",
        decided_at=datetime.now(UTC),
        policy=policy,
        verification=verification,
    )
    assert decision.decision == kind
