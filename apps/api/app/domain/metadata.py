"""Explicitly authorized category and normalized requirement metadata."""

from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.domain.models import DomainModel
from app.extraction.models import ProcurementCategory


class MetadataChoice(DomainModel):
    action: Literal["approved", "unknown", "inherit"]
    value: ProcurementCategory | None = None

    @model_validator(mode="after")
    def valid_choice(self) -> "MetadataChoice":
        if (self.action == "approved") != (self.value is not None):
            raise ValueError("Approved metadata choices require exactly one value")
        return self


class NormalizedSemantics(DomainModel):
    status: Literal["normalized", "unknown"]
    version: str | None = None
    kind: (
        Literal["date", "datetime", "money", "quantity", "percentage", "score", "duration"] | None
    ) = None
    value: str | None = None
    operator: Literal["equal", "minimum", "maximum"] | None = None
    unit: str | None = None
    currency: str | None = None
    timezone: str | None = None

    @model_validator(mode="after")
    def complete(self) -> "NormalizedSemantics":
        if self.status == "normalized" and not all(
            (self.version, self.kind, self.value, self.operator)
        ):
            raise ValueError("Normalized semantics require version, type, value, and operator")
        if self.status == "unknown" and any(
            value is not None
            for value in (
                self.version,
                self.kind,
                self.value,
                self.operator,
                self.unit,
                self.currency,
                self.timezone,
            )
        ):
            raise ValueError("Unknown semantics cannot carry a normalized value")
        return self


class NormalizationChoice(DomainModel):
    action: Literal["approved", "unknown", "inherit"]
    value: NormalizedSemantics | None = None

    @model_validator(mode="after")
    def valid_choice(self) -> "NormalizationChoice":
        if (self.action == "approved") != (self.value is not None):
            raise ValueError("Approved normalization choices require normalized semantics")
        if self.value is not None and self.value.status != "normalized":
            raise ValueError("An approved normalization must be normalized")
        return self


class MetadataApproval(DomainModel):
    category: MetadataChoice | None = None
    normalized: NormalizationChoice | None = None

    @model_validator(mode="after")
    def nonempty(self) -> "MetadataApproval":
        if self.category is None and self.normalized is None:
            raise ValueError("Metadata approval must decide at least one component")
        return self


class RequirementMetadata(DomainModel):
    category: ProcurementCategory | None = None
    normalized: NormalizedSemantics = NormalizedSemantics(status="unknown")
    category_decision_id: UUID | None = None
    normalized_decision_id: UUID | None = None
    inherited_from_revision_id: UUID | None = None
    category_content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    normalized_content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def authorized(self) -> "RequirementMetadata":
        if self.category is not None and self.category_decision_id is None:
            raise ValueError("Category and its authorizing decision must be paired")
        if self.normalized.status == "normalized" and self.normalized_decision_id is None:
            raise ValueError("Normalized semantics and its authorizing decision must be paired")
        return self
