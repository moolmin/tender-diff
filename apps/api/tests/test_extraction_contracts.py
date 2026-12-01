import json

import pytest
from pydantic import TypeAdapter, ValidationError

from app.domain.models import OperationKind
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    CandidateEvidenceReference,
    CandidateStatus,
    ExtractionOutput,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)


def test_original_extraction_preserves_values_and_uncertainty() -> None:
    extracted = InformationCandidate(
        category=ProcurementCategory.DATE,
        name="submission deadline",
        status=CandidateStatus.EXTRACTED,
        extracted_value="17:00 KST on 2027-03-14",
        evidence=(
            CandidateEvidenceReference(page_number=3, quote="Due 17:00 KST on 14 March 2027"),
        ),
    )
    missing = InformationCandidate(
        category=ProcurementCategory.ELIGIBILITY,
        name="local registration",
        status=CandidateStatus.NOT_FOUND,
    )
    incomplete = InformationCandidate(
        category=ProcurementCategory.MANDATORY_REQUIREMENT,
        name="minimum experience",
        status=CandidateStatus.INSUFFICIENT_CONTEXT,
        issue="The scanned page is cut off before the requirement is complete.",
    )
    absent = InformationCandidate(
        category=ProcurementCategory.INSURANCE_REQUIREMENT,
        name="insurance requirement",
        status=CandidateStatus.EXPLICITLY_ABSENT,
        evidence=(CandidateEvidenceReference(section_hint="Insurance"),),
    )
    ambiguous = InformationCandidate(
        category=ProcurementCategory.EVALUATION_CRITERION,
        name="technical score",
        status=CandidateStatus.AMBIGUOUS,
        issue="The table gives two possible totals.",
        evidence=(
            CandidateEvidenceReference(page_number=8),
            CandidateEvidenceReference(table_context="Scoring table, row 2"),
        ),
    )
    output = OriginalDocumentExtraction(
        metadata=(extracted,), requirements=(missing, incomplete, absent, ambiguous)
    )

    assert output.metadata[0].extracted_value == "17:00 KST on 2027-03-14"
    assert output.requirements[0].extracted_value is None
    assert output.requirements[1].status == CandidateStatus.INSUFFICIENT_CONTEXT
    assert output.requirements[2].status == CandidateStatus.EXPLICITLY_ABSENT
    assert len(output.requirements[3].evidence) == 2


def test_amendment_proposals_reuse_operation_kinds_without_resolving_targets() -> None:
    output = AmendmentDocumentExtraction(
        proposals=(
            AmendmentProposal(
                intent=OperationKind.ADD,
                category=ProcurementCategory.SUBMISSION_DOCUMENT,
                proposed_value="Provide a signed pricing schedule",
                evidence=(
                    CandidateEvidenceReference(
                        page_number=2, quote="Addendum A: include signed pricing schedule"
                    ),
                ),
            ),
            AmendmentProposal(
                intent=OperationKind.UPDATE,
                category=ProcurementCategory.DATE,
                target_description="Proposal submission deadline",
                section_hint="Section 2.1",
                target_quote="The proposal deadline is extended",
                proposed_value="2027-04-02, time not stated",
            ),
            AmendmentProposal(
                intent=OperationKind.REMOVE,
                category=ProcurementCategory.ELIGIBILITY,
                target_description="Small business certification",
                target_quote="The small business certification requirement is deleted",
            ),
            AmendmentProposal(
                intent="unresolved",
                category=ProcurementCategory.OTHER_REQUIREMENT,
                issue="The amendment refers to an earlier section without identifying it.",
            ),
        )
    )
    assert output.proposals[0].intent == OperationKind.ADD
    assert output.proposals[1].previous_value is None
    assert output.proposals[2].intent == OperationKind.REMOVE
    assert output.proposals[3].target_description is None
    # Omitted amendment content has no operation and cannot encode removal.
    assert AmendmentDocumentExtraction().proposals == ()


def test_contract_json_round_trip_and_discriminated_schema() -> None:
    adapter = TypeAdapter(ExtractionOutput)
    original = OriginalDocumentExtraction(
        metadata=(
            InformationCandidate(
                category=ProcurementCategory.TENDER_METADATA,
                name="buyer",
                status=CandidateStatus.EXTRACTED,
                extracted_value="Ministry of Works",
            ),
        )
    )

    decoded = adapter.validate_json(original.model_dump_json())
    schema = adapter.json_schema()
    assert decoded == original
    assert schema["discriminator"]["propertyName"] == "document_kind"
    assert schema["oneOf"] == [
        {"$ref": "#/$defs/OriginalDocumentExtraction"},
        {"$ref": "#/$defs/AmendmentDocumentExtraction"},
    ]
    assert (
        json.loads(original.model_dump_json())["metadata"][0]["extracted_value"]
        == "Ministry of Works"
    )
    amendment = AmendmentDocumentExtraction(
        proposals=(
            AmendmentProposal(
                intent=OperationKind.UPDATE,
                category=ProcurementCategory.DATE,
                proposed_value="April 2",
            ),
        )
    )
    assert adapter.validate_json(amendment.model_dump_json()) == amendment


@pytest.mark.parametrize(
    "evidence",
    [
        {"page_number": 0},
        {"page_number": -1},
        {"page_number": 2, "quote": ""},
        {"section_hint": "   "},
        {},
    ],
)
def test_invalid_evidence_references_are_rejected(evidence: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        CandidateEvidenceReference(**evidence)


@pytest.mark.parametrize(
    "candidate",
    [
        {"status": CandidateStatus.EXTRACTED, "extracted_value": None},
        {"status": CandidateStatus.NOT_FOUND, "extracted_value": "invented"},
        {"status": CandidateStatus.AMBIGUOUS},
        {"status": CandidateStatus.INSUFFICIENT_CONTEXT},
        {"status": CandidateStatus.EXTRACTED, "extracted_value": "   "},
        {"status": CandidateStatus.CONFLICTING, "issue": "two values", "extracted_value": "one"},
    ],
)
def test_malformed_or_uncertain_candidates_are_validated(candidate: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        InformationCandidate(category=ProcurementCategory.DATE, name="deadline", **candidate)


@pytest.mark.parametrize(
    "proposal",
    [
        {"intent": OperationKind.ADD},
        {"intent": OperationKind.UPDATE},
        {"intent": OperationKind.REMOVE, "proposed_value": "still required"},
        {"intent": "unresolved", "issue": "unclear", "previous_value": "invented old value"},
        {"intent": "clarify"},
        {"intent": OperationKind.ADD, "proposed_value": "   "},
    ],
)
def test_malformed_amendment_proposals_are_rejected(proposal: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AmendmentProposal(category=ProcurementCategory.DATE, **proposal)


def test_candidate_evidence_does_not_promote_to_verified_domain_fact() -> None:
    candidate = InformationCandidate(
        category=ProcurementCategory.DATE,
        name="deadline",
        status=CandidateStatus.EXTRACTED,
        extracted_value="May 4",
        evidence=(CandidateEvidenceReference(page_number=1, quote="Deadline: May 4"),),
    )
    assert not hasattr(candidate.evidence[0], "source_document_id")
    assert not hasattr(candidate.evidence[0], "id")
    assert not hasattr(candidate, "verification")
    assert not hasattr(candidate, "tender_id")
