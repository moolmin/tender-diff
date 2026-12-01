"""Contracts for verification of immutable extraction candidates."""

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
]
