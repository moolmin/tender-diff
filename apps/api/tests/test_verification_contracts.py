import json
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.domain.models import EvidenceLocation
from app.extraction.models import (
    CandidateEvidenceReference,
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.normalization import normalize_extraction
from app.parsing.models import BoundingBox, GeometryMapping
from app.reconciliation.baseline import _identity
from app.reconciliation.operations import _id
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
    AcceptancePolicyResult,
    HumanReviewDecision,
)


def inputs(*, parse=True):
    return VerificationInputs(
        extraction_run_id=uuid4(),
        extraction_artifact_sha256="a" * 64,
        document_kind="original",
        candidate=CandidateReference(
            collection="requirements", candidate_index=0, evidence_index=0
        ),
        source_document_id=uuid4(),
        source_sha256="b" * 64,
        parse_artifact=ParseArtifactReference(run_id=uuid4(), artifact_sha256="c" * 64)
        if parse
        else None,
    )


def location(provenance, *, page=2, start=3, end=8, mapping=GeometryMapping.SOURCE):
    parse = provenance.parse_artifact
    return VerifiedLocation(
        source_document_id=provenance.source_document_id,
        parse_run_id=parse.run_id,
        parse_artifact_sha256=parse.artifact_sha256,
        location=EvidenceLocation(page=page, start_offset=start, end_offset=end),
        geometry_mapping=mapping,
        bounding_boxes=(BoundingBox(x0=1, top=2, x1=5, bottom=6),)
        if mapping == GeometryMapping.SOURCE
        else (),
    )


def result(
    provenance, *, resolution="resolved", match="unique", locations=None, semantic="unassessed"
):
    if locations is None:
        locations = (location(provenance),) if match == "unique" else ()
    return EvidenceVerification(
        policy_version="evidence-v1",
        implementation_version="contracts-v1",
        inputs=provenance,
        resolution=EvidenceResolution(status=EvidenceResolutionStatus(resolution)),
        source_match=SourceMatch(status=SourceMatchStatus(match), locations=locations),
        semantic=SemanticAssessment(status=SemanticStatus(semantic)),
    )


def test_candidate_path_preserves_raw_and_normalized_provenance_without_mutation():
    evidence = CandidateEvidenceReference(page_number=2, quote="At least 10 units")
    candidate = InformationCandidate(
        category=ProcurementCategory.MANDATORY_REQUIREMENT,
        name="quantity",
        status=CandidateStatus.EXTRACTED,
        extracted_value="At least 10 units",
        evidence=(evidence,),
    )
    output = OriginalDocumentExtraction(requirements=(candidate,))
    before = output.model_dump_json()
    provenance = inputs()
    normalized = normalize_extraction(
        output,
        source_document_id=provenance.source_document_id,
        source_sha256=provenance.source_sha256,
    )
    path = provenance.candidate
    assert output.requirements[path.candidate_index].evidence[path.evidence_index] == evidence
    assert normalized.requirements[path.candidate_index].candidate == candidate
    assert normalized.requirements[path.candidate_index].value.value.value == 10
    assert result(provenance).inputs.candidate == path
    assert output.model_dump_json() == before


def test_unique_match_does_not_imply_semantic_support_or_acceptance():
    verification = result(inputs())
    assert verification.source_match.status == SourceMatchStatus.UNIQUE
    assert verification.semantic.status == SemanticStatus.UNASSESSED
    assert not hasattr(verification, "accepted")
    assert not hasattr(verification, "tender_state")
    assert EvidenceVerification.model_validate_json(verification.model_dump_json()) == verification
    assert (
        verification.model_dump(mode="json")["source_match"]["locations"][0]["geometry_mapping"]
        == "source"
    )


def test_legacy_snapshot_without_source_match_method_round_trips_equal():
    provenance = inputs()
    verification = result(provenance)
    snapshot = verification.model_dump(mode="json")
    snapshot["source_match"].pop("method")
    restored = EvidenceVerification.model_validate_json(json.dumps(snapshot))
    assert restored.source_match.method is None
    assert restored == verification


def test_v1_v2_unassessed_verification_json_and_evidence_ids_keep_legacy_bytes():
    def fixed(value):
        return UUID(int=value)

    provenance = VerificationInputs(
        extraction_run_id=fixed(1),
        extraction_artifact_sha256="a" * 64,
        document_kind="original",
        candidate=CandidateReference(
            collection="requirements", candidate_index=0, evidence_index=0
        ),
        source_document_id=fixed(2),
        source_sha256="b" * 64,
        parse_artifact=ParseArtifactReference(run_id=fixed(3), artifact_sha256="c" * 64),
    )
    expected_digests = {
        "source-match-and-bounded-semantics-v1": (
            "4fe7874f52fc0e51c3732b583b192a16f89490c2299f193c2e667d44e465ce9d"
        ),
        "source-match-and-bounded-semantics-v2": (
            "58431cadff5d9b9af55afaa0ed731a6ea8a3601b33638b16b8363f487a705cd5"
        ),
    }
    for version, digest in expected_digests.items():
        snapshot = EvidenceVerification(
            policy_version=version,
            implementation_version=version.replace(
                "source-match-and-bounded-semantics", "trusted-local-verification"
            ),
            inputs=provenance,
            resolution=EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
            source_match=SourceMatch(
                status=SourceMatchStatus.UNASSESSED, diagnostic="table_text_unlocalized"
            ),
            semantic=SemanticAssessment(
                status=SemanticStatus.UNASSESSED, diagnostic="source_match_not_unique"
            ),
        )
        serialized = snapshot.model_dump_json()
        assert sha256(serialized.encode()).hexdigest() == digest
        assert EvidenceVerification.model_validate_json(serialized).model_dump_json() == serialized

    location_value = EvidenceLocation(page=1, start_offset=4, end_offset=9).model_dump(mode="json")
    assert location_value == {
        "page": 1,
        "section": None,
        "paragraph": None,
        "start_offset": 4,
        "end_offset": 9,
    }
    assert _identity(
        "evidence",
        str(fixed(4)),
        str(fixed(2)),
        "b" * 64,
        str(fixed(1)),
        "a" * 64,
        "requirements",
        0,
        0,
        location_value,
        "quoted",
    ) == UUID("dad1d2dc-a084-5301-a16d-55d000798101")
    assert _id(
        "evidence",
        str(fixed(4)),
        str(fixed(2)),
        "b" * 64,
        str(fixed(1)),
        "a" * 64,
        {"collection": "proposals", "candidate_index": 0, "evidence_index": 0},
        location_value,
        "quoted",
    ) == UUID("5c6d50da-2dce-55cd-b83a-c5b98a2b5be6")


def _stored_matched_snapshot(version):
    inputs_data = {
        "extraction_run_id": "00000000-0000-0000-0000-000000000001",
        "extraction_artifact_sha256": "a" * 64,
        "document_kind": "original",
        "candidate": {"collection": "requirements", "candidate_index": 0, "evidence_index": 0},
        "source_document_id": "00000000-0000-0000-0000-000000000002",
        "source_sha256": "b" * 64,
        "parse_artifact": {
            "run_id": "00000000-0000-0000-0000-000000000003",
            "artifact_sha256": "c" * 64,
        },
    }
    source_match = {
        "status": "unique",
        "locations": [
            {
                "source_document_id": inputs_data["source_document_id"],
                "parse_run_id": inputs_data["parse_artifact"]["run_id"],
                "parse_artifact_sha256": inputs_data["parse_artifact"]["artifact_sha256"],
                "location": {
                    "page": 1,
                    "section": None,
                    "paragraph": None,
                    "start_offset": 4,
                    "end_offset": 9,
                },
                "geometry_mapping": "source",
                "bounding_boxes": [{"x0": 1.0, "top": 2.0, "x1": 5.0, "bottom": 6.0}],
            }
        ],
        "diagnostic": None,
    }
    if version == 2:
        source_match["method"] = "exact"
    data = {
        "schema_version": "1",
        "policy_version": f"source-match-and-bounded-semantics-v{version}",
        "implementation_version": f"trusted-local-verification-v{version}",
        "inputs": inputs_data,
        "resolution": {"status": "resolved", "diagnostic": None},
        "source_match": source_match,
        "semantic": {
            "status": "supported",
            "rule_id": "normalized-scalar-equality-v1",
            "diagnostic": None,
        },
    }
    return json.dumps(data, separators=(",", ":"))


def test_matched_v1_v2_verifications_and_policies_round_trip_stored_bytes():
    for version in (1, 2):
        verification_json = _stored_matched_snapshot(version)
        verification_data = json.loads(verification_json)
        policy_data = {
            "policy_version": f"human-review-readiness-v{version}",
            "status": "eligible_for_human_decision",
            "reason": "supported_unique_evidence",
            "inputs": verification_data["inputs"],
            "verification_schema_version": "1",
            "verification_policy_version": verification_data["policy_version"],
            "verification_implementation_version": verification_data["implementation_version"],
        }
        policy_json = json.dumps(policy_data, separators=(",", ":"))
        assert AcceptancePolicyResult.model_validate_json(policy_json).model_dump_json() == (
            policy_json
        )
        round_trip = EvidenceVerification.model_validate_json(verification_json).model_dump_json()
        if version == 1:
            # The pre-branch serializer already emitted method:null for v1 snapshots.
            expected_data = json.loads(verification_json)
            expected_data["source_match"]["method"] = None
            expected_json = json.dumps(expected_data, separators=(",", ":"))
            assert round_trip == expected_json
        else:
            assert round_trip == verification_json


def test_v2_human_review_decision_with_matched_verification_round_trips_stored_bytes():
    verification_json = _stored_matched_snapshot(2)
    verification_data = json.loads(verification_json)
    policy_data = {
        "policy_version": "human-review-readiness-v2",
        "status": "eligible_for_human_decision",
        "reason": "supported_unique_evidence",
        "inputs": verification_data["inputs"],
        "verification_schema_version": "1",
        "verification_policy_version": verification_data["policy_version"],
        "verification_implementation_version": verification_data["implementation_version"],
    }
    decision_data = {
        "decision": "accept",
        "rationale": "The stored source match supports the requirement.",
        "decided_at": "2025-01-02T03:04:05Z",
        "reviewer": "local_unattributed",
        "policy": policy_data,
        "verification": verification_data,
        "metadata_approval": None,
    }
    decision_json = json.dumps(decision_data, separators=(",", ":"))
    assert HumanReviewDecision.model_validate_json(decision_json).model_dump_json() == decision_json


def test_matched_page_text_location_keeps_baseline_and_operation_evidence_ids_pinned():
    verification = EvidenceVerification.model_validate_json(_stored_matched_snapshot(2))
    location_value = verification.source_match.locations[0].location.model_dump(mode="json")
    assert location_value == {
        "page": 1,
        "section": None,
        "paragraph": None,
        "start_offset": 4,
        "end_offset": 9,
    }
    assert _identity(
        "evidence",
        str(UUID(int=4)),
        str(UUID(int=2)),
        "b" * 64,
        str(UUID(int=1)),
        "a" * 64,
        "requirements",
        0,
        0,
        location_value,
        "quoted",
    ) == UUID("dad1d2dc-a084-5301-a16d-55d000798101")
    assert _id(
        "evidence",
        str(UUID(int=4)),
        str(UUID(int=2)),
        "b" * 64,
        str(UUID(int=1)),
        "a" * 64,
        {"collection": "proposals", "candidate_index": 0, "evidence_index": 0},
        location_value,
        "quoted",
    ) == UUID("5c6d50da-2dce-55cd-b83a-c5b98a2b5be6")


def test_ambiguous_and_unmatched_outcomes_keep_their_distinction():
    provenance = inputs()
    alternatives = (location(provenance), location(provenance, start=13, end=18))
    ambiguous = result(provenance, match="ambiguous", locations=alternatives)
    assert ambiguous.source_match.locations == alternatives
    assert EvidenceVerification.model_validate_json(ambiguous.model_dump_json()) == ambiguous
    assert result(provenance, match="not_matched").source_match.locations == ()
    for status, locations in [
        ("unique", ()),
        ("unique", alternatives),
        ("ambiguous", (alternatives[0],)),
        ("ambiguous", (alternatives[0], alternatives[0])),
        ("not_matched", (alternatives[0],)),
        ("unassessed", (alternatives[0],)),
    ]:
        with pytest.raises(ValidationError):
            SourceMatch(status=SourceMatchStatus(status), locations=locations)


@pytest.mark.parametrize(
    "status",
    [
        EvidenceResolutionStatus.UNASSESSED,
        EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE,
        EvidenceResolutionStatus.INVALID_REFERENCE,
        EvidenceResolutionStatus.IDENTITY_MISMATCH,
        EvidenceResolutionStatus.UNSUPPORTED_SOURCE,
    ],
)
def test_unresolved_evidence_cannot_claim_a_match(status):
    provenance = inputs(parse=False)
    unresolved = result(provenance, resolution=status, match="unassessed")
    assert unresolved.resolution.status == status
    with pytest.raises(ValidationError):
        result(provenance, resolution=status, match="unique", locations=(location(inputs()),))
    with pytest.raises(ValidationError):
        result(provenance, resolution=status, match="not_matched")
    with pytest.raises(ValidationError):
        result(provenance, resolution="resolved", match="unassessed")
    for semantic_status in (SemanticStatus.SUPPORTED, SemanticStatus.CONTRADICTED):
        with pytest.raises(ValidationError):
            EvidenceVerification(
                policy_version="evidence-v1",
                implementation_version="contracts-v1",
                inputs=provenance,
                resolution=EvidenceResolution(status=status),
                source_match=SourceMatch(status=SourceMatchStatus.UNASSESSED),
                semantic=SemanticAssessment(status=semantic_status, rule_id="literal-value-v1"),
            )


def test_verified_location_requires_correct_source_parse_and_geometry():
    provenance = inputs()
    valid = location(provenance)
    for change in [
        {"source_document_id": uuid4()},
        {"parse_run_id": uuid4()},
        {"parse_artifact_sha256": "d" * 64},
    ]:
        with pytest.raises(ValidationError):
            result(provenance, locations=(valid.model_copy(update=change),))
    for place in [
        EvidenceLocation(page=1, start_offset=0, end_offset=0),
        EvidenceLocation(start_offset=0, end_offset=1),
        EvidenceLocation(page=1, start_offset=0),
    ]:
        with pytest.raises(ValidationError):
            valid.model_copy(update={"location": place}).model_validate(
                valid.model_copy(update={"location": place}).model_dump()
            )
    with pytest.raises(ValidationError):
        EvidenceLocation(page=0, start_offset=0, end_offset=1)
    with pytest.raises(ValidationError):
        VerifiedLocation(**(valid.model_dump() | {"bounding_boxes": ()}))
    for mapping in [GeometryMapping.SYNTHETIC, GeometryMapping.UNAVAILABLE]:
        assert location(provenance, mapping=mapping).bounding_boxes == ()
        with pytest.raises(ValidationError):
            VerifiedLocation(**(valid.model_dump() | {"geometry_mapping": mapping}))
    with pytest.raises(ValidationError):
        BoundingBox(x0=5, top=0, x1=1, bottom=2)


def test_table_cell_location_shape_and_legacy_page_text_dump_are_enforced():
    provenance = inputs()
    page_text = location(provenance)
    serialized = page_text.model_dump(mode="json")
    assert "representation" not in serialized
    assert "table_cell" not in serialized
    cell = TableCellLocation(
        table_index=0,
        row_index=0,
        column_index=0,
        start_offset=0,
        end_offset=3,
        cell_bounding_box=BoundingBox(x0=0, top=0, x1=2, bottom=2),
    )
    cell_location = VerifiedLocation(
        source_document_id=provenance.source_document_id,
        parse_run_id=provenance.parse_artifact.run_id,
        parse_artifact_sha256=provenance.parse_artifact.artifact_sha256,
        location=EvidenceLocation(page=2),
        geometry_mapping=GeometryMapping.UNAVAILABLE,
        representation="table_cell",
        table_cell=cell,
    )
    for updates in (
        {"location": EvidenceLocation(page=2, start_offset=0, end_offset=3)},
        {"bounding_boxes": (cell.cell_bounding_box,)},
    ):
        with pytest.raises(ValidationError):
            VerifiedLocation.model_validate(cell_location.model_dump() | updates)
    with pytest.raises(ValidationError):
        VerifiedLocation.model_validate(
            page_text.model_dump() | {"location": EvidenceLocation(page=2)}
        )


def test_semantic_assessment_is_independent_and_limitations_are_explicit():
    provenance = inputs()
    for status in SemanticStatus:
        assessment = SemanticAssessment(
            status=status,
            rule_id="literal-value-v1"
            if status in {SemanticStatus.SUPPORTED, SemanticStatus.CONTRADICTED}
            else None,
            diagnostic="context incomplete"
            if status in {SemanticStatus.INSUFFICIENT_CONTEXT, SemanticStatus.UNSUPPORTED}
            else None,
        )
        verification = result(provenance).model_copy(update={"semantic": assessment})
        assert (
            EvidenceVerification.model_validate_json(verification.model_dump_json()).semantic
            == assessment
        )
    with pytest.raises(ValidationError):
        SemanticAssessment(status=SemanticStatus.SUPPORTED)
    with pytest.raises(ValidationError):
        SemanticAssessment(status=SemanticStatus.UNSUPPORTED)


def test_candidate_path_and_identity_fields_are_validated():
    candidate_only = inputs().model_dump()
    candidate_only["candidate"]["evidence_index"] = None
    unresolved = result(
        VerificationInputs.model_validate(candidate_only),
        resolution="invalid_reference",
        match="unassessed",
    )
    assert unresolved.inputs.candidate.evidence_index is None
    with pytest.raises(ValidationError):
        result(unresolved.inputs)
    with pytest.raises(ValidationError):
        CandidateReference(collection="requirements", candidate_index=-1, evidence_index=0)
    with pytest.raises(ValidationError):
        CandidateReference(collection="requirements", candidate_index=0, evidence_index=-1)
    with pytest.raises(ValidationError):
        inputs().model_copy(update={"document_kind": "amendment"}).model_validate(
            inputs().model_copy(update={"document_kind": "amendment"}).model_dump()
        )
    with pytest.raises(ValidationError):
        ParseArtifactReference(run_id=uuid4(), artifact_sha256="not-a-digest")
