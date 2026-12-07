import json
from uuid import uuid4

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
