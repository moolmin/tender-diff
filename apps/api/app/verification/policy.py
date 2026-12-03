"""Versioned routing policy and explicit local review decision contracts."""

import json
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from app.domain.metadata import MetadataApproval
from app.domain.models import DomainModel
from app.extraction.models import CandidateStatus, InformationCandidate
from app.extraction.normalization import NORMALIZATION_VERSION, NormalizationStatus
from app.verification.models import EvidenceVerification, VerificationInputs
from app.verification.resolution import ResolvedEvidence

ACCEPTANCE_POLICY_VERSION = "human-review-readiness-v1"


class AcceptancePolicyStatus(StrEnum):
    ELIGIBLE_FOR_HUMAN_DECISION = "eligible_for_human_decision"
    REVIEW_REQUIRED = "review_required"
    REJECTED_FOR_POLICY = "rejected_for_policy"


class AcceptancePolicyResult(DomainModel):
    policy_version: Literal["human-review-readiness-v1"] = ACCEPTANCE_POLICY_VERSION
    status: AcceptancePolicyStatus
    reason: str = Field(min_length=1)
    inputs: VerificationInputs
    verification_schema_version: Literal["1"]
    verification_policy_version: str = Field(min_length=1)
    verification_implementation_version: str = Field(min_length=1)


def evaluate_acceptance_policy(
    resolved: ResolvedEvidence, verification: EvidenceVerification
) -> AcceptancePolicyResult:
    """Route a selected candidate to human review; this never accepts a fact."""
    inputs = resolved.inputs
    if inputs != verification.inputs:
        return _result(
            verification, AcceptancePolicyStatus.REVIEW_REQUIRED, "verification_input_mismatch"
        )
    if resolved.resolution != verification.resolution:
        return _result(verification, AcceptancePolicyStatus.REVIEW_REQUIRED, "resolution_mismatch")
    if inputs.document_kind == "amendment" or inputs.candidate.collection == "proposals":
        return _result(
            verification,
            AcceptancePolicyStatus.REJECTED_FOR_POLICY,
            "amendment_proposal_disallowed",
        )

    candidate_data = resolved.candidate
    try:
        candidate = InformationCandidate.model_validate_json(json.dumps(candidate_data))
    except (TypeError, ValueError):
        return _result(
            verification, AcceptancePolicyStatus.REJECTED_FOR_POLICY, "candidate_invalid"
        )

    if candidate.status in {
        CandidateStatus.AMBIGUOUS,
        CandidateStatus.CONFLICTING,
        CandidateStatus.INSUFFICIENT_CONTEXT,
    }:
        return _result(
            verification,
            AcceptancePolicyStatus.REVIEW_REQUIRED,
            f"candidate_{candidate.status.value}",
        )
    if candidate.status != CandidateStatus.EXTRACTED:
        return _result(
            verification, AcceptancePolicyStatus.REJECTED_FOR_POLICY, "candidate_status_disallowed"
        )

    normalization = resolved.normalization
    if (
        not isinstance(normalization, dict)
        or normalization.get("candidate") != candidate.model_dump(mode="json")
        or resolved.normalization_version != NORMALIZATION_VERSION
        or not isinstance(normalization.get("value"), dict)
        or normalization["value"].get("status") != NormalizationStatus.NORMALIZED.value
    ):
        return _result(
            verification, AcceptancePolicyStatus.REVIEW_REQUIRED, "normalization_unavailable"
        )
    if resolved.resolution.status != "resolved":
        return _result(verification, AcceptancePolicyStatus.REVIEW_REQUIRED, "evidence_unresolved")
    if (
        verification.resolution.status != "resolved"
        or verification.source_match.status != "unique"
        or verification.semantic.status != "supported"
        or verification.semantic.rule_id is None
    ):
        return _result(
            verification, AcceptancePolicyStatus.REVIEW_REQUIRED, "verification_not_decisive"
        )
    if (
        inputs.candidate.evidence_index is None
        or resolved.evidence is None
        or not candidate.evidence
        or inputs.candidate.evidence_index >= len(candidate.evidence)
        or candidate.evidence[inputs.candidate.evidence_index].model_dump(mode="json")
        != resolved.evidence
    ):
        return _result(
            verification, AcceptancePolicyStatus.REVIEW_REQUIRED, "evidence_reference_mismatch"
        )
    return _result(
        verification,
        AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION,
        "supported_unique_evidence",
    )


def _result(
    verification: EvidenceVerification, status: AcceptancePolicyStatus, reason: str
) -> AcceptancePolicyResult:
    return AcceptancePolicyResult(
        status=status,
        reason=reason,
        inputs=verification.inputs,
        verification_schema_version=verification.schema_version,
        verification_policy_version=verification.policy_version,
        verification_implementation_version=verification.implementation_version,
    )


class HumanDecisionKind(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    DEFER = "defer"


class HumanReviewDecision(DomainModel):
    decision: HumanDecisionKind
    rationale: str = Field(min_length=1)
    decided_at: datetime
    reviewer: Literal["local_unattributed"] = "local_unattributed"
    policy: AcceptancePolicyResult
    verification: EvidenceVerification
    metadata_approval: MetadataApproval | None = None

    @model_validator(mode="after")
    def validate_provenance(self) -> "HumanReviewDecision":
        if not self.rationale.strip():
            raise ValueError("Review rationale cannot be blank")
        if self.decided_at.tzinfo is None or self.decided_at.utcoffset() is None:
            raise ValueError("Review timestamp must be timezone-aware")
        if self.metadata_approval is not None and self.decision != HumanDecisionKind.ACCEPT:
            raise ValueError("Metadata approval requires an accepted requirement review")
        if (
            self.policy.inputs != self.verification.inputs
            or self.policy.verification_schema_version != self.verification.schema_version
            or self.policy.verification_policy_version != self.verification.policy_version
            or self.policy.verification_implementation_version
            != self.verification.implementation_version
        ):
            raise ValueError("Review decision provenance must match its exact verification")
        if (
            self.decision == HumanDecisionKind.ACCEPT
            and self.policy.status != AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
        ):
            raise ValueError("Acceptance requires a candidate eligible for human decision")
        if self.decision == HumanDecisionKind.ACCEPT and (
            self.verification.resolution.status != "resolved"
            or self.verification.source_match.status != "unique"
            or self.verification.semantic.status != "supported"
            or self.verification.semantic.rule_id is None
            or self.verification.inputs.document_kind != "original"
        ):
            raise ValueError("Acceptance requires resolved, uniquely supported original evidence")
        return self


__all__ = [
    "ACCEPTANCE_POLICY_VERSION",
    "AcceptancePolicyResult",
    "AcceptancePolicyStatus",
    "HumanDecisionKind",
    "HumanReviewDecision",
    "evaluate_acceptance_policy",
]
