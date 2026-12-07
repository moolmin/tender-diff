import json
from dataclasses import asdict, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.extraction.models import CandidateStatus, InformationCandidate, ProcurementCategory
from app.extraction.normalization import normalize_value
from app.parsing.models import (
    BoundingBox,
    ParsedPage,
    ParsedTable,
    ParsedTableCell,
    ParsingStatus,
    TableCellStatus,
    TableExtractionStatus,
)
from app.verification import (
    AcceptancePolicyResult,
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


def setup_case(
    *,
    candidate_status=CandidateStatus.EXTRACTED,
    document_kind="original",
    extracted_value="10 units",
    page_text=None,
    category=ProcurementCategory.MANDATORY_REQUIREMENT,
    evidence_quote=None,
    table_cell=False,
):
    evidence_quote = extracted_value if evidence_quote is None else evidence_quote
    candidate = InformationCandidate(
        category=category,
        name="minimum quantity",
        status=candidate_status,
        extracted_value=extracted_value if candidate_status == CandidateStatus.EXTRACTED else None,
        evidence=({"quote": evidence_quote},),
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
        page=ParsedPage(
            page_number=1,
            text=evidence_quote if page_text is None else page_text,
            status=ParsingStatus.SUCCESS,
            tables=(
                ParsedTable(
                    page_number=1,
                    table_index=0,
                    bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                    row_count=1,
                    column_count=1,
                    cells=(
                        ParsedTableCell(
                            row_index=0,
                            column_index=0,
                            text=evidence_quote,
                            bounding_box=BoundingBox(x0=0, top=0, x1=10, bottom=10),
                            status=TableCellStatus.TEXT,
                        ),
                    ),
                ),
            )
            if table_cell
            else (),
            table_extraction_status=(
                TableExtractionStatus.SUCCESS if table_cell else TableExtractionStatus.DISABLED
            ),
        ),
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


def test_value_only_scalar_quote_adjacent_to_punctuation_stays_deterministically_eligible():
    resolved, verification = setup_case(
        extracted_value="USD 5 million", page_text="Total: (USD 5 million),"
    )
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert verification.semantic.status == SemanticStatus.SUPPORTED
    assert outcome.status == AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
    assert outcome.reason == "supported_unique_evidence"


def test_sentence_quote_for_normalized_date_is_eligible_only_for_human_judgment():
    resolved, verification = setup_case(
        category=ProcurementCategory.DATE,
        extracted_value="2027-04-30",
        evidence_quote="Submission deadline: 2027-04-30.",
        page_text="Submission deadline: 2027-04-30.",
    )
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert resolved.normalization["value"]["status"] == "normalized"
    assert verification.source_match.status == SourceMatchStatus.UNIQUE
    assert verification.semantic.status == SemanticStatus.UNSUPPORTED
    assert verification.semantic.diagnostic == "quote_value_not_safely_normalized"
    assert outcome.policy_version == "human-review-readiness-v3"
    assert outcome.status == AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
    assert outcome.reason == "source_matched_scalar_requires_human_judgment"
    decision = HumanReviewDecision(
        decision=HumanDecisionKind.ACCEPT,
        rationale="The source sentence states this deadline.",
        decided_at=datetime.now(UTC),
        policy=outcome,
        verification=verification,
    )
    # Human acceptance never upgrades the deterministic assessment.
    assert decision.verification.semantic.status == SemanticStatus.UNSUPPORTED


@pytest.mark.parametrize(
    ("extracted_value", "quote", "semantic_status"),
    [
        # A value-only quote with a different date is a deterministic contradiction.
        ("2027-04-30", "2027-05-14", SemanticStatus.CONTRADICTED),
        # Ambiguous quote values stay insufficient_context.
        ("10 days", "10", SemanticStatus.INSUFFICIENT_CONTEXT),
    ],
)
def test_contradicted_or_insufficient_scalar_quotes_stay_review_required(
    extracted_value, quote, semantic_status
):
    resolved, verification = setup_case(
        category=ProcurementCategory.DATE
        if extracted_value.startswith("2027")
        else ProcurementCategory.OTHER_REQUIREMENT,
        extracted_value=extracted_value,
        evidence_quote=quote,
        page_text=quote,
    )
    assert verification.semantic.status == semantic_status
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert outcome.status == AcceptancePolicyStatus.REVIEW_REQUIRED
    assert outcome.reason != "source_matched_scalar_requires_human_judgment"
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Reviewed.",
            decided_at=datetime.now(UTC),
            policy=outcome,
            verification=verification,
        )


def test_table_cell_scalar_sentence_match_stays_review_required():
    resolved, verification = setup_case(
        category=ProcurementCategory.DATE,
        extracted_value="2027-04-30",
        evidence_quote="Submission deadline: 2027-04-30.",
        page_text="unrelated page text",
        table_cell=True,
    )
    assert verification.source_match.locations[0].representation == "table_cell"
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert outcome.status == AcceptancePolicyStatus.REVIEW_REQUIRED


def test_scalar_reason_is_invalid_before_policy_v3():
    resolved, verification = setup_case(
        category=ProcurementCategory.DATE,
        extracted_value="2027-04-30",
        evidence_quote="Submission deadline: 2027-04-30.",
        page_text="Submission deadline: 2027-04-30.",
    )
    snapshot = evaluate_acceptance_policy(resolved, verification).model_dump(mode="json")
    for version in ("human-review-readiness-v1", "human-review-readiness-v2"):
        with pytest.raises(ValidationError):
            AcceptancePolicyResult.model_validate_json(
                json.dumps(snapshot | {"policy_version": version})
            )


def test_stored_v2_textual_results_and_accepts_remain_valid():
    resolved, verification = setup_case(extracted_value="Supplier will provide a staffed help desk")
    snapshot = evaluate_acceptance_policy(resolved, verification).model_dump(mode="json")
    stored = AcceptancePolicyResult.model_validate_json(
        json.dumps(snapshot | {"policy_version": "human-review-readiness-v2"})
    )
    HumanReviewDecision(
        decision=HumanDecisionKind.ACCEPT,
        rationale="Reviewed under the earlier policy.",
        decided_at=datetime.now(UTC),
        policy=stored,
        verification=verification,
    )


def test_free_text_unique_evidence_is_eligible_only_for_explicit_human_judgment():
    resolved, verification = setup_case(extracted_value="Supplier will provide a staffed help desk")
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert outcome.policy_version == "human-review-readiness-v3"
    assert outcome.status == AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
    assert outcome.reason == "source_matched_text_requires_human_judgment"


def test_unique_table_cell_free_text_is_eligible_only_for_human_judgment():
    resolved, verification = setup_case(
        extracted_value="Supplier will provide a staffed help desk",
        page_text="unrelated page text",
        table_cell=True,
    )
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert verification.source_match.status == SourceMatchStatus.UNIQUE
    assert verification.source_match.locations[0].representation == "table_cell"
    assert verification.semantic.diagnostic == "candidate_value_not_normalized"
    assert outcome.status == AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
    assert outcome.reason == "source_matched_text_requires_human_judgment"
    assert verification.semantic.status == SemanticStatus.UNSUPPORTED
    decision = HumanReviewDecision(
        decision=HumanDecisionKind.ACCEPT,
        rationale="Reviewed against the source.",
        decided_at=datetime.now(UTC),
        policy=outcome,
        verification=verification,
    )
    assert decision.verification.semantic.status == SemanticStatus.UNSUPPORTED


def test_whitespace_matched_free_text_is_eligible_for_human_judgment():
    quote = "Supplier will provide a staffed help desk"
    resolved, verification = setup_case(
        extracted_value=quote,
        page_text="Supplier will provide a staffed\nhelp desk",
    )
    assert verification.source_match.method == "whitespace_normalized"
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert outcome.status == AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION
    assert outcome.reason == "source_matched_text_requires_human_judgment"


def test_textual_reason_is_invalid_under_v1_policy():
    resolved, verification = setup_case(extracted_value="Supplier will provide a staffed help desk")
    snapshot = evaluate_acceptance_policy(resolved, verification).model_dump(mode="json")
    snapshot["policy_version"] = "human-review-readiness-v1"
    with pytest.raises(ValidationError):
        AcceptancePolicyResult.model_validate_json(json.dumps(snapshot))


@pytest.mark.parametrize(
    "page_text",
    [
        "Supplier will provide a staffed help desk / Supplier will provide a staffed help desk",
        "missing",
    ],
)
def test_non_unique_or_missing_text_match_cannot_be_textually_eligible(page_text):
    quote = "Supplier will provide a staffed help desk"
    resolved, verification = setup_case(extracted_value=quote, page_text=page_text)
    assert (
        evaluate_acceptance_policy(resolved, verification).status
        == AcceptancePolicyStatus.REVIEW_REQUIRED
    )


@pytest.mark.parametrize("status", ["absent", "unresolved", "ambiguous", "invalid"])
def test_non_unsupported_normalization_status_cannot_use_text_eligibility(status):
    resolved, verification = setup_case(extracted_value="Supplier will provide a staffed help desk")
    normalization = {**resolved.normalization, "value": {"status": status}}
    resolved = replace(resolved, normalization=normalization)
    outcome = evaluate_acceptance_policy(resolved, verification)
    assert outcome.status == AcceptancePolicyStatus.REVIEW_REQUIRED
    assert outcome.reason == "normalization_unavailable"


@pytest.mark.parametrize(
    "semantic",
    [
        SemanticAssessment(status=SemanticStatus.CONTRADICTED, rule_id="test"),
        SemanticAssessment(status=SemanticStatus.INSUFFICIENT_CONTEXT, diagnostic="test"),
        SemanticAssessment(status=SemanticStatus.UNASSESSED, diagnostic="test"),
    ],
)
def test_free_text_candidate_is_not_eligible_for_other_semantic_outcomes(semantic):
    resolved, verification = setup_case(extracted_value="Supplier will provide a staffed help desk")
    outcome = evaluate_acceptance_policy(
        resolved, verification.model_copy(update={"semantic": semantic})
    )
    assert outcome.status == AcceptancePolicyStatus.REVIEW_REQUIRED


def test_acceptance_decision_rejects_ineligible_textual_semantics():
    resolved, verification = setup_case(extracted_value="Supplier will provide a staffed help desk")
    contradicted = verification.model_copy(
        update={"semantic": SemanticAssessment(status=SemanticStatus.CONTRADICTED, rule_id="rule")}
    )
    policy = evaluate_acceptance_policy(resolved, contradicted)
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Reviewed",
            decided_at=datetime.now(UTC),
            policy=policy,
            verification=contradicted,
        )


def test_acceptance_decision_rejects_ambiguous_textual_match():
    quote = "Supplier will provide a staffed help desk"
    resolved, verification = setup_case(extracted_value=quote, page_text=f"{quote} / {quote}")
    policy = evaluate_acceptance_policy(resolved, verification)
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Reviewed",
            decided_at=datetime.now(UTC),
            policy=policy,
            verification=verification,
        )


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


def test_persisted_v1_policy_and_decision_snapshot_still_validates():
    resolved, verification = setup_case()
    policy = evaluate_acceptance_policy(resolved, verification).model_copy(
        update={"policy_version": "human-review-readiness-v1"}
    )
    legacy_verification = verification.model_copy(
        update={"source_match": verification.source_match.model_copy(update={"method": None})}
    )
    legacy_decision = HumanReviewDecision(
        decision=HumanDecisionKind.ACCEPT,
        rationale="Reviewed against the original policy.",
        decided_at=datetime.now(UTC),
        policy=policy,
        verification=legacy_verification,
    )
    snapshot = legacy_decision.model_dump(mode="json")
    snapshot["verification"]["source_match"].pop("method", None)
    restored = HumanReviewDecision.model_validate_json(json.dumps(snapshot))
    assert restored == legacy_decision
    assert restored.policy.policy_version == "human-review-readiness-v1"
    assert restored.verification.source_match.method is None
    with pytest.raises(ValidationError):
        HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Accepted",
            decided_at=datetime(2026, 1, 1),
            policy=policy,
            verification=verification,
        )


def test_persisted_v2_decision_snapshot_remains_valid_under_v3_defaults():
    resolved, verification = setup_case()
    policy = evaluate_acceptance_policy(resolved, verification).model_copy(
        update={
            "policy_version": "human-review-readiness-v2",
            "verification_policy_version": "source-match-and-bounded-semantics-v2",
            "verification_implementation_version": "trusted-local-verification-v2",
        }
    )
    legacy_verification = verification.model_copy(
        update={
            "policy_version": "source-match-and-bounded-semantics-v2",
            "implementation_version": "trusted-local-verification-v2",
        }
    )
    decision = HumanReviewDecision(
        decision=HumanDecisionKind.ACCEPT,
        rationale="Reviewed under the v2 policy.",
        decided_at=datetime.now(UTC),
        policy=policy,
        verification=legacy_verification,
    )
    serialized = decision.model_dump_json()
    assert HumanReviewDecision.model_validate_json(serialized).model_dump_json() == serialized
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
