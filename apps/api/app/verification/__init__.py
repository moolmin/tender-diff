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
    TableCellLocation,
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

SOURCE_MATCH_POLICY_VERSION = "source-match-and-bounded-semantics-v3"
VERIFICATION_IMPLEMENTATION_VERSION = "trusted-local-verification-v3"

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
    "TableCellLocation",
    "SOURCE_MATCH_POLICY_VERSION",
    "VERIFICATION_IMPLEMENTATION_VERSION",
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
