from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.domain.models import (
    AcceptedFact,
    AddRequirement,
    ChangeRecord,
    DateValue,
    DecimalValue,
    DocumentKind,
    EvidenceLocation,
    EvidenceSpan,
    ExtractedFact,
    OperationKind,
    RemoveRequirement,
    Requirement,
    ReviewIssue,
    SourceDocument,
    Tender,
    TenderStage,
    TenderState,
    TextValue,
    UpdateRequirement,
    VerificationResult,
    derive_tender_stage,
)

TENDER_ID = UUID("00000000-0000-0000-0000-000000000001")
DOC_0 = UUID("00000000-0000-0000-0000-000000000010")
DOC_1 = UUID("00000000-0000-0000-0000-000000000011")
DOC_2 = UUID("00000000-0000-0000-0000-000000000012")
REQ_DEADLINE = UUID("00000000-0000-0000-0000-000000000020")
REQ_ELIGIBILITY = UUID("00000000-0000-0000-0000-000000000021")
REQ_UNAFFECTED = UUID("00000000-0000-0000-0000-000000000022")
EV_0 = UUID("00000000-0000-0000-0000-000000000030")
EV_1 = UUID("00000000-0000-0000-0000-000000000031")
EV_2 = UUID("00000000-0000-0000-0000-000000000032")
SHA = "a" * 64


def test_original_and_ordered_amendment_metadata() -> None:
    original = SourceDocument(
        id=DOC_0,
        tender_id=TENDER_ID,
        kind=DocumentKind.ORIGINAL,
        filename="rfp.pdf",
        content_sha256=SHA,
        published_at=date(2026, 1, 1),
    )
    unresolved = SourceDocument(
        id=DOC_1,
        tender_id=TENDER_ID,
        kind=DocumentKind.AMENDMENT,
        filename="amendment-1.pdf",
        content_sha256=SHA,
    )
    ordered = SourceDocument(
        id=DOC_2,
        tender_id=TENDER_ID,
        kind=DocumentKind.AMENDMENT,
        filename="amendment-2.pdf",
        content_sha256=SHA,
        amendment_order=2,
    )
    assert original.amendment_order is None
    assert unresolved.amendment_order is None
    assert ordered.amendment_order == 2


@pytest.mark.parametrize(
    "data",
    [
        {"kind": DocumentKind.ORIGINAL, "amendment_order": 1},
        {"kind": DocumentKind.AMENDMENT, "amendment_order": 0},
        {"kind": DocumentKind.AMENDMENT, "content_sha256": "bad"},
        {"kind": DocumentKind.AMENDMENT, "filename": ""},
    ],
)
def test_invalid_document_metadata_is_rejected(data: dict[str, object]) -> None:
    common: dict[str, object] = {
        "tender_id": TENDER_ID,
        "kind": DocumentKind.AMENDMENT,
        "filename": "amend.pdf",
        "content_sha256": SHA,
    }
    with pytest.raises(ValidationError):
        SourceDocument(**(common | data))


def test_evidence_location_and_verification_are_independent() -> None:
    evidence = EvidenceSpan(
        id=EV_0,
        tender_id=TENDER_ID,
        source_document_id=DOC_0,
        quote="Submit by noon",
        location=EvidenceLocation(page=2, section="4.1", start_offset=10, end_offset=24),
    )
    result = VerificationResult(
        source_match="matched",
        structural_validation="valid",
        semantic_status="uncertain",
    )
    candidate = ExtractedFact(
        tender_id=TENDER_ID,
        source_document_id=DOC_0,
        field_name="deadline",
        value=DateValue(value=date(2026, 2, 1)),
        evidence_ids=(evidence.id,),
        verification=result,
    )
    assert candidate.verification.source_match == "matched"
    assert candidate.verification.semantic_status == "uncertain"
    with pytest.raises(ValidationError):
        EvidenceLocation(start_offset=9, end_offset=8)


def test_accepted_requirement_requires_evidence_and_strict_value_types() -> None:
    with pytest.raises(ValidationError):
        Requirement(
            tender_id=TENDER_ID,
            name="deadline",
            value=DateValue(value=date(2026, 2, 1)),
            evidence_ids=(),
        )
    amount = Requirement(
        tender_id=TENDER_ID,
        name="threshold",
        value=DecimalValue(value=Decimal("1.2")),
        evidence_ids=(EV_0,),
    )
    assert amount.value == DecimalValue(value=Decimal("1.2"))
    with pytest.raises(ValidationError):
        Requirement(tender_id=TENDER_ID, name="threshold", value=1.2, evidence_ids=(EV_0,))
    with pytest.raises(ValidationError):
        AcceptedFact(
            tender_id=TENDER_ID,
            field_name="buyer",
            value=TextValue(value="Agency"),
            evidence_ids=(),
        )
    accepted = AcceptedFact(
        tender_id=TENDER_ID,
        field_name="buyer",
        value=TextValue(value="Agency"),
        evidence_ids=(EV_0,),
    )
    assert accepted.evidence_ids == (EV_0,)


@pytest.mark.parametrize("text", ["2026-02-01", "90", "true"])
def test_text_procurement_values_keep_their_type_in_json(text: str) -> None:
    requirement = Requirement(
        tender_id=TENDER_ID,
        name="literal_text",
        value=TextValue(value=text),
        evidence_ids=(EV_0,),
    )

    restored = Requirement.model_validate_json(requirement.model_dump_json())

    assert restored == requirement
    assert isinstance(restored.value, TextValue)


def test_amendment_operations_keep_unresolved_targets_explicit() -> None:
    unresolved = UpdateRequirement(
        tender_id=TENDER_ID,
        source_document_id=DOC_1,
        evidence_ids=(EV_1,),
        kind=OperationKind.UPDATE,
        target_requirement_id=None,
        new_value=DateValue(value=date(2026, 2, 15)),
    )
    removal = RemoveRequirement(
        tender_id=TENDER_ID,
        source_document_id=DOC_2,
        evidence_ids=(EV_2,),
        kind=OperationKind.REMOVE,
        target_requirement_id=REQ_ELIGIBILITY,
    )
    with pytest.raises(ValidationError):
        AddRequirement(
            tender_id=TENDER_ID,
            source_document_id=DOC_1,
            evidence_ids=(EV_1,),
            kind=OperationKind.ADD,
            requirement=Requirement(
                tender_id=UUID("00000000-0000-0000-0000-000000000099"),
                name="x",
                value=TextValue(value="y"),
                evidence_ids=(EV_1,),
            ),
        )
    assert unresolved.target_requirement_id is None
    assert removal.target_requirement_id == REQ_ELIGIBILITY


def test_original_and_two_amendments_are_representable_and_historical() -> None:
    tender = Tender(
        id=TENDER_ID,
        title="Example RFP",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    documents = (
        SourceDocument(
            id=DOC_0,
            tender_id=TENDER_ID,
            kind=DocumentKind.ORIGINAL,
            filename="rfp.pdf",
            content_sha256=SHA,
        ),
        SourceDocument(
            id=DOC_1,
            tender_id=TENDER_ID,
            kind=DocumentKind.AMENDMENT,
            filename="amendment-1.pdf",
            content_sha256=SHA,
            amendment_order=1,
        ),
        SourceDocument(
            id=DOC_2,
            tender_id=TENDER_ID,
            kind=DocumentKind.AMENDMENT,
            filename="amendment-2.pdf",
            content_sha256=SHA,
            amendment_order=2,
        ),
    )
    evidence = (
        EvidenceSpan(
            id=EV_0,
            tender_id=TENDER_ID,
            source_document_id=DOC_0,
            quote="Proposals are due February 1.",
            location=EvidenceLocation(page=3, section="2.1"),
        ),
        EvidenceSpan(
            id=EV_1,
            tender_id=TENDER_ID,
            source_document_id=DOC_1,
            quote="The submission deadline is extended to February 15.",
            location=EvidenceLocation(page=1),
        ),
        EvidenceSpan(
            id=EV_2,
            tender_id=TENDER_ID,
            source_document_id=DOC_2,
            quote="Certified startups are also eligible.",
            location=EvidenceLocation(page=2),
        ),
    )
    deadline = Requirement(
        id=REQ_DEADLINE,
        tender_id=TENDER_ID,
        name="submission_deadline",
        value=DateValue(value=date(2026, 2, 1)),
        evidence_ids=(EV_0,),
    )
    eligibility = Requirement(
        id=REQ_ELIGIBILITY,
        tender_id=TENDER_ID,
        name="eligibility",
        value=TextValue(value="SME only"),
        evidence_ids=(EV_0,),
    )
    unaffected = Requirement(
        id=REQ_UNAFFECTED,
        tender_id=TENDER_ID,
        name="bid_validity_days",
        value=DecimalValue(value=Decimal("90")),
        evidence_ids=(EV_0,),
    )
    state_1 = TenderState(
        tender_id=tender.id,
        version=1,
        as_of_order=0,
        requirements=(deadline, eligibility, unaffected),
    )
    deadline_after = Requirement(
        id=REQ_DEADLINE,
        tender_id=TENDER_ID,
        name="submission_deadline",
        value=DateValue(value=date(2026, 2, 15)),
        evidence_ids=(EV_1,),
    )
    state_2 = TenderState(
        tender_id=tender.id,
        version=2,
        as_of_order=1,
        requirements=(deadline_after, eligibility, unaffected),
    )
    eligibility_after = Requirement(
        id=REQ_ELIGIBILITY,
        tender_id=TENDER_ID,
        name="eligibility",
        value=TextValue(value="SME or certified startup"),
        evidence_ids=(EV_2,),
    )
    state_3 = TenderState(
        tender_id=tender.id,
        version=3,
        as_of_order=2,
        requirements=(deadline_after, eligibility_after, unaffected),
    )
    change = ChangeRecord(
        tender_id=tender.id,
        source_document_id=DOC_1,
        operation_id=UUID("00000000-0000-0000-0000-000000000040"),
        requirement_id=REQ_DEADLINE,
        kind=OperationKind.UPDATE,
        previous_value=deadline.value,
        new_value=deadline_after.value,
        evidence_ids=(EV_1,),
        from_state_id=state_1.id,
        to_state_id=state_2.id,
    )
    encoded = state_3.model_dump_json()
    restored = TenderState.model_validate_json(encoded)
    assert restored == state_3
    assert tuple(document.amendment_order for document in documents) == (None, 1, 2)
    assert tuple(span.source_document_id for span in evidence) == (DOC_0, DOC_1, DOC_2)
    assert state_1.requirements[0].value == DateValue(value=date(2026, 2, 1))
    assert state_3.requirements[0].id == REQ_DEADLINE
    assert state_3.requirements[2] == unaffected
    assert change.previous_value == DateValue(value=date(2026, 2, 1))
    assert (
        UpdateRequirement.model_validate(
            {
                "tender_id": TENDER_ID,
                "source_document_id": DOC_1,
                "evidence_ids": (EV_1,),
                "kind": "update",
                "target_requirement_id": None,
                "new_value": {"kind": "text", "value": "candidate"},
            }
        ).target_requirement_id
        is None
    )


def test_change_record_value_shape_matches_change_kind() -> None:
    with pytest.raises(ValidationError):
        ChangeRecord(
            tender_id=TENDER_ID,
            source_document_id=DOC_1,
            operation_id=UUID("00000000-0000-0000-0000-000000000040"),
            requirement_id=REQ_DEADLINE,
            kind=OperationKind.UPDATE,
            new_value=DateValue(value=date(2026, 2, 15)),
            evidence_ids=(EV_1,),
            from_state_id=UUID("00000000-0000-0000-0000-000000000050"),
            to_state_id=UUID("00000000-0000-0000-0000-000000000051"),
        )


def test_change_record_requires_distinct_tender_states() -> None:
    state_id = UUID("00000000-0000-0000-0000-000000000050")

    with pytest.raises(ValidationError, match="distinct tender states"):
        ChangeRecord(
            tender_id=TENDER_ID,
            source_document_id=DOC_1,
            operation_id=UUID("00000000-0000-0000-0000-000000000040"),
            requirement_id=REQ_DEADLINE,
            kind=OperationKind.UPDATE,
            previous_value=DateValue(value=date(2026, 2, 1)),
            new_value=DateValue(value=date(2026, 2, 15)),
            evidence_ids=(EV_1,),
            from_state_id=state_id,
            to_state_id=state_id,
        )


def test_local_tender_membership_and_review_issue() -> None:
    with pytest.raises(ValidationError):
        TenderState(
            tender_id=TENDER_ID,
            version=1,
            as_of_order=0,
            requirements=(
                Requirement(
                    tender_id=DOC_0,
                    name="wrong tender",
                    value=TextValue(value="x"),
                    evidence_ids=(EV_0,),
                ),
            ),
        )
    issue = ReviewIssue(
        tender_id=TENDER_ID,
        kind="unresolved_target",
        description="Target is unclear",
        source_document_ids=(DOC_1,),
        evidence_ids=(EV_1,),
    )
    assert issue.operation_id is None
    with pytest.raises(ValidationError):
        Tender(id=TENDER_ID, title="x", created_at=datetime(2026, 1, 1))


@pytest.mark.parametrize(
    ("has_documents", "has_baseline", "has_open_issues", "expected"),
    [
        (False, False, False, TenderStage.NO_DOCUMENTS),
        # Open issues before a baseline belong to original review, which is still pending.
        (True, False, True, TenderStage.BASELINE_PENDING),
        (True, True, True, TenderStage.OPEN_ISSUES),
        (True, True, False, TenderStage.BASELINE_ESTABLISHED),
    ],
)
def test_tender_stage_reports_the_earliest_unmet_step(
    has_documents: bool, has_baseline: bool, has_open_issues: bool, expected: TenderStage
) -> None:
    assert (
        derive_tender_stage(
            has_documents=has_documents,
            has_baseline=has_baseline,
            has_open_issues=has_open_issues,
        )
        == expected
    )
