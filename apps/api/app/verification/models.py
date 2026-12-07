"""Versioned verification outcomes; no contract here authorizes a domain write.

Candidate paths index the ordered output and normalization arrays in the same
immutable extraction artifact. The extraction artifact digest binds the path to
both representations without adding IDs to model-generated candidates.
"""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.domain.models import DomainModel, EvidenceLocation
from app.parsing.models import BoundingBox, GeometryMapping


class CandidateReference(DomainModel):
    collection: Literal["metadata", "requirements", "proposals", "instructions"]
    candidate_index: int = Field(ge=0)
    evidence_index: int | None = Field(default=None, ge=0)


class ParseArtifactReference(DomainModel):
    run_id: UUID
    artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class VerificationInputs(DomainModel):
    extraction_run_id: UUID
    extraction_artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_kind: Literal["original", "amendment"]
    candidate: CandidateReference
    source_document_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    parse_artifact: ParseArtifactReference | None = None

    @model_validator(mode="after")
    def valid_collection(self) -> "VerificationInputs":
        collections = {
            "original": {"metadata", "requirements"},
            "amendment": {"proposals", "instructions"},
        }
        if self.candidate.collection not in collections[self.document_kind]:
            raise ValueError("Candidate collection must belong to the extraction document kind")
        return self


class EvidenceResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    UNASSESSED = "unassessed"
    ARTIFACT_UNAVAILABLE = "artifact_unavailable"
    INVALID_REFERENCE = "invalid_reference"
    IDENTITY_MISMATCH = "identity_mismatch"
    UNSUPPORTED_SOURCE = "unsupported_source"


class EvidenceResolution(DomainModel):
    status: EvidenceResolutionStatus
    diagnostic: str | None = Field(default=None, min_length=1)


class SourceMatchStatus(StrEnum):
    UNIQUE = "unique"
    AMBIGUOUS = "ambiguous"
    NOT_MATCHED = "not_matched"
    UNASSESSED = "unassessed"


class TableCellLocation(DomainModel):
    table_index: int = Field(ge=0)
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    cell_bounding_box: BoundingBox

    @model_validator(mode="after")
    def valid_range(self) -> "TableCellLocation":
        if self.end_offset <= self.start_offset:
            raise ValueError("Table cell location requires a non-empty cell text range")
        return self


class VerifiedLocation(DomainModel):
    source_document_id: UUID
    parse_run_id: UUID
    parse_artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    location: EvidenceLocation
    geometry_mapping: GeometryMapping
    bounding_boxes: tuple[BoundingBox, ...] = ()
    representation: Literal["page_text", "table_cell"] = Field(
        default="page_text", exclude_if=lambda value: value == "page_text"
    )
    table_cell: TableCellLocation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def valid_location(self) -> "VerifiedLocation":
        place = self.location
        if place.page is None:
            raise ValueError("Verified locations require a physical page")
        if self.representation == "page_text":
            if (
                place.start_offset is None
                or place.end_offset is None
                or place.end_offset <= place.start_offset
                or self.table_cell is not None
            ):
                raise ValueError("Page text locations require page offsets and no table cell")
            if (self.geometry_mapping == GeometryMapping.SOURCE) != bool(self.bounding_boxes):
                raise ValueError("Only source-backed geometry may contain bounding boxes")
        elif (
            place.section is not None
            or place.paragraph is not None
            or place.start_offset is not None
            or place.end_offset is not None
            or self.geometry_mapping != GeometryMapping.UNAVAILABLE
            or self.bounding_boxes
            or self.table_cell is None
        ):
            raise ValueError(
                "Table cell locations require page-only location and unavailable geometry"
            )
        return self


class SourceMatch(DomainModel):
    status: SourceMatchStatus
    locations: tuple[VerifiedLocation, ...] = ()
    diagnostic: str | None = Field(default=None, min_length=1)
    method: Literal["exact", "whitespace_normalized"] | None = None
    source_text_limitations: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def valid_locations(self) -> "SourceMatch":
        count = len(self.locations)
        if (
            (self.status == SourceMatchStatus.UNIQUE and count != 1)
            or (self.status == SourceMatchStatus.AMBIGUOUS and count < 2)
            or (
                self.status in {SourceMatchStatus.NOT_MATCHED, SourceMatchStatus.UNASSESSED}
                and count
            )
        ):
            raise ValueError("Source match outcome must agree with possible locations")
        if len(set(self.locations)) != count:
            raise ValueError("Ambiguous locations must be distinct")
        if (
            self.status in {SourceMatchStatus.NOT_MATCHED, SourceMatchStatus.UNASSESSED}
            and self.method is not None
        ):
            raise ValueError("Unmatched outcomes cannot have a matching method")
        if self.status in {SourceMatchStatus.UNIQUE, SourceMatchStatus.AMBIGUOUS} and (
            self.source_text_limitations
        ):
            raise ValueError("Located outcomes cannot carry source text limitations")
        return self


class SemanticStatus(StrEnum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    INSUFFICIENT_CONTEXT = "insufficient_context"
    UNSUPPORTED = "unsupported"
    UNASSESSED = "unassessed"


class SemanticAssessment(DomainModel):
    status: SemanticStatus
    rule_id: str | None = Field(default=None, min_length=1)
    diagnostic: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def valid_assessment(self) -> "SemanticAssessment":
        if (
            self.status in {SemanticStatus.SUPPORTED, SemanticStatus.CONTRADICTED}
            and not self.rule_id
        ):
            raise ValueError("Decisive semantic assessments require a rule identity")
        if (
            self.status in {SemanticStatus.INSUFFICIENT_CONTEXT, SemanticStatus.UNSUPPORTED}
            and not self.diagnostic
        ):
            raise ValueError("Limited semantic assessments require a diagnostic")
        return self


class EvidenceVerification(DomainModel):
    schema_version: Literal["1"] = "1"
    policy_version: str = Field(min_length=1)
    implementation_version: str = Field(min_length=1)
    inputs: VerificationInputs
    resolution: EvidenceResolution
    source_match: SourceMatch
    semantic: SemanticAssessment

    @model_validator(mode="after")
    def valid_provenance(self) -> "EvidenceVerification":
        parse = self.inputs.parse_artifact
        if self.resolution.status != EvidenceResolutionStatus.RESOLVED and self.semantic.status in {
            SemanticStatus.SUPPORTED,
            SemanticStatus.CONTRADICTED,
        }:
            raise ValueError("Decisive semantic assessments require resolved evidence")
        if (
            self.resolution.status == EvidenceResolutionStatus.RESOLVED
            and self.inputs.candidate.evidence_index is None
        ):
            raise ValueError("Resolved evidence requires a candidate evidence reference")
        if self.resolution.status == EvidenceResolutionStatus.RESOLVED and parse is None:
            raise ValueError("Resolved evidence requires a specific parse artifact")
        if (
            self.source_match.status == SourceMatchStatus.NOT_MATCHED
            and self.resolution.status != EvidenceResolutionStatus.RESOLVED
        ):
            raise ValueError("No-match assessments require resolved evidence")
        if self.source_match.status in {SourceMatchStatus.UNIQUE, SourceMatchStatus.AMBIGUOUS}:
            if self.resolution.status != EvidenceResolutionStatus.RESOLVED or parse is None:
                raise ValueError("Matched evidence requires resolved source and parse artifacts")
        for location in self.source_match.locations:
            if (
                location.source_document_id != self.inputs.source_document_id
                or parse is None
                or location.parse_run_id != parse.run_id
                or location.parse_artifact_sha256 != parse.artifact_sha256
            ):
                raise ValueError(
                    "Verified locations must belong to the selected source and parse artifact"
                )
        return self
