"""Contracts for verification of immutable extraction candidates."""

from app.verification.matching import match_evidence
from app.verification.models import (
    CandidateReference,
    EvidenceResolution,
    EvidenceResolutionStatus,
    EvidenceVerification,
    ParseArtifactReference,
    SemanticAssessment,
    SemanticStatus,
    SourceMatch,
    SourceMatchStatus,
    VerificationInputs,
    VerifiedLocation,
)
from app.verification.policy import (
    ACCEPTANCE_POLICY_VERSION,
    AcceptancePolicyResult,
    AcceptancePolicyStatus,
    HumanDecisionKind,
    HumanReviewDecision,
    evaluate_acceptance_policy,
)
from app.verification.resolution import ResolvedEvidence, resolve_evidence
from app.verification.semantics import assess_semantics

__all__ = [
    "CandidateReference",
    "EvidenceResolution",
    "EvidenceResolutionStatus",
    "EvidenceVerification",
    "ParseArtifactReference",
    "SemanticAssessment",
    "SemanticStatus",
    "SourceMatch",
    "SourceMatchStatus",
    "VerificationInputs",
    "VerifiedLocation",
    "ResolvedEvidence",
    "resolve_evidence",
    "match_evidence",
    "assess_semantics",
    "ACCEPTANCE_POLICY_VERSION",
    "AcceptancePolicyResult",
    "AcceptancePolicyStatus",
    "HumanDecisionKind",
    "HumanReviewDecision",
    "evaluate_acceptance_policy",
]
