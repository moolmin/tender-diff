"""PostgreSQL persistence mappings for the current procurement domain."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _value_check(column: str) -> str:
    """Require the exact JSON shape emitted by the discriminated domain values."""
    return (
        f"jsonb_typeof({column}) = 'object' "
        f"AND {column} ? 'kind' AND {column} ? 'value' "
        f"AND {column} - 'kind' - 'value' = '{{}}'::jsonb "
        f"AND jsonb_typeof({column}->'kind') = 'string' "
        f"AND ({column}->>'kind', jsonb_typeof({column}->'value')) IN "
        "(('text', 'string'), ('date', 'string'), ('decimal', 'string'), ('boolean', 'boolean'))"
    )


class TenderRecord(Base):
    __tablename__ = "tenders"
    __table_args__ = (CheckConstraint("length(title) > 0", name="title_nonempty"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    buyer: Mapped[str | None] = mapped_column(Text)
    solicitation_number: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    documents: Mapped[list["SourceDocumentRecord"]] = relationship(back_populates="tender")
    states: Mapped[list["TenderStateRecord"]] = relationship(back_populates="tender")


class EvaluationRunRecord(Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (
        CheckConstraint("mode IN ('extraction', 'end_to_end')", name="mode_valid"),
        CheckConstraint(
            "dataset_fingerprint ~ '^[0-9a-f]{64}$'", name="dataset_fingerprint_format"
        ),
        CheckConstraint("status IN ('completed', 'partial', 'failed')", name="status_valid"),
        CheckConstraint(
            "provider_kind IN ('scripted_fake', 'openai', 'mixed')", name="provider_kind_valid"
        ),
        CheckConstraint("artifact_sha256 ~ '^[0-9a-f]{64}$'", name="artifact_sha256_format"),
        CheckConstraint("finished_at >= created_at", name="timestamps_ordered"),
        Index("ix_evaluation_runs_mode_created_id", "mode", text("created_at DESC"), text("id")),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    dataset_version: Mapped[str] = mapped_column(Text, nullable=False)
    dataset_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    protocol_version: Mapped[str] = mapped_column(Text, nullable=False)
    scoring_version: Mapped[str] = mapped_column(Text, nullable=False)
    git_revision: Mapped[str | None] = mapped_column(Text)
    git_dirty: Mapped[bool | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    artifact: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rescored_from_run_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("evaluation_runs.id")
    )


class SourceDocumentRecord(Base):
    __tablename__ = "source_documents"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_source_documents_id_tender"),
        UniqueConstraint("id", "content_sha256", name="uq_source_documents_id_sha256"),
        UniqueConstraint(
            "tender_id", "content_sha256", name="uq_source_documents_tender_content_sha256"
        ),
        CheckConstraint("length(filename) > 0", name="filename_nonempty"),
        CheckConstraint("content_sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint("amendment_order IS NULL OR amendment_order >= 1", name="order_positive"),
        CheckConstraint(
            "kind <> 'original' OR amendment_order IS NULL", name="original_has_no_order"
        ),
        CheckConstraint("kind IN ('original', 'amendment')", name="kind_valid"),
        Index(
            "uq_source_documents_one_original",
            "tender_id",
            unique=True,
            postgresql_where=text("kind = 'original'"),
        ),
        Index(
            "uq_source_documents_amendment_order",
            "tender_id",
            "amendment_order",
            unique=True,
            postgresql_where=text("kind = 'amendment' AND amendment_order IS NOT NULL"),
        ),
        Index("ix_source_documents_tender_id", "tender_id"),
        ForeignKeyConstraint(["tender_id"], ["tenders.id"]),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    published_at: Mapped[date | None] = mapped_column(Date)
    amendment_order: Mapped[int | None] = mapped_column(Integer)

    tender: Mapped[TenderRecord] = relationship(back_populates="documents")
    evidence_spans: Mapped[list["EvidenceSpanRecord"]] = relationship(
        back_populates="source_document"
    )
    parse_runs: Mapped[list["DocumentParseRunRecord"]] = relationship(
        back_populates="source_document"
    )
    extracted_facts: Mapped[list["ExtractedFactRecord"]] = relationship(
        back_populates="source_document"
    )


class DocumentParseRunRecord(Base):
    __tablename__ = "document_parse_runs"
    __table_args__ = (
        CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        CheckConstraint(
            "artifact_sha256 IS NULL OR artifact_sha256 ~ '^[0-9a-f]{64}$'",
            name="artifact_sha256_format",
        ),
        CheckConstraint(
            "outcome IN ('success', 'no_text', 'partial', 'failed')", name="outcome_valid"
        ),
        CheckConstraint(
            "artifact_size_bytes IS NULL OR artifact_size_bytes > 0", name="artifact_size_positive"
        ),
        CheckConstraint("finished_at >= started_at", name="timestamps_ordered"),
        CheckConstraint(
            "(artifact_sha256 IS NULL) = (artifact_size_bytes IS NULL)",
            name="artifact_metadata_paired",
        ),
        CheckConstraint(
            "(outcome = 'failed' AND failure_code IS NOT NULL) OR "
            "(outcome <> 'failed' AND failure_code IS NULL)",
            name="failure_matches_outcome",
        ),
        CheckConstraint(
            "outcome = 'failed' OR artifact_sha256 IS NOT NULL", name="usable_outcome_has_artifact"
        ),
        ForeignKeyConstraint(
            ["source_document_id", "source_sha256"],
            ["source_documents.id", "source_documents.content_sha256"],
            name="fk_document_parse_runs_source_identity",
        ),
        UniqueConstraint(
            "id",
            "source_document_id",
            "source_sha256",
            "artifact_sha256",
            name="uq_document_parse_runs_artifact_identity",
        ),
        Index(
            "ix_document_parse_runs_source_started_id",
            "source_document_id",
            "started_at",
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    artifact_sha256: Mapped[str | None] = mapped_column(String(64))
    artifact_size_bytes: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    failure_code: Mapped[str | None] = mapped_column(String(64))

    source_document: Mapped[SourceDocumentRecord] = relationship(back_populates="parse_runs")


class ExtractionRunRecord(Base):
    __tablename__ = "extraction_runs"
    __table_args__ = (
        CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        CheckConstraint("finished_at >= started_at", name="timestamps_ordered"),
        CheckConstraint("outcome IN ('success', 'failed')", name="outcome_valid"),
        CheckConstraint(
            "(outcome = 'success') = (result_artifact IS NOT NULL)", name="artifact_matches_outcome"
        ),
        CheckConstraint(
            "(outcome = 'failed') = (failure IS NOT NULL)", name="failure_matches_outcome"
        ),
        ForeignKeyConstraint(
            ["source_document_id", "source_sha256"],
            ["source_documents.id", "source_documents.content_sha256"],
            name="fk_extraction_runs_source_identity",
        ),
        UniqueConstraint(
            "id", "source_document_id", "source_sha256", name="uq_extraction_runs_source_identity"
        ),
        Index("ix_extraction_runs_source_started_id", "source_document_id", "started_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    result_artifact: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    failure: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EvidenceSpanRecord(Base):
    __tablename__ = "evidence_spans"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_evidence_spans_id_tender"),
        UniqueConstraint(
            "id", "tender_id", "source_document_id", name="uq_evidence_spans_document_reference"
        ),
        CheckConstraint("length(quote) > 0", name="quote_nonempty"),
        CheckConstraint("page IS NULL OR page >= 1", name="page_positive"),
        CheckConstraint("paragraph IS NULL OR paragraph >= 1", name="paragraph_positive"),
        CheckConstraint(
            "start_offset IS NULL OR start_offset >= 0", name="start_offset_nonnegative"
        ),
        CheckConstraint("end_offset IS NULL OR end_offset >= 0", name="end_offset_nonnegative"),
        CheckConstraint(
            "start_offset IS NULL OR end_offset IS NULL OR end_offset >= start_offset",
            name="offset_order_valid",
        ),
        # Tenant ownership in the FK prevents an otherwise valid foreign-tender document ID.
        ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
        ),
        Index("ix_evidence_spans_tender_id_source_document_id", "tender_id", "source_document_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(Text)
    paragraph: Mapped[int | None] = mapped_column(Integer)
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)

    source_document: Mapped[SourceDocumentRecord] = relationship(back_populates="evidence_spans")


class ExtractedFactRecord(Base):
    __tablename__ = "extracted_facts"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_extracted_facts_id_tender"),
        UniqueConstraint(
            "id",
            "tender_id",
            "source_document_id",
            name="uq_extracted_facts_document_reference",
        ),
        CheckConstraint("length(field_name) > 0", name="field_name_nonempty"),
        CheckConstraint(_value_check("value"), name="value_shape_valid"),
        CheckConstraint(
            "source_match IN ('matched', 'not_matched', 'unverified')",
            name="source_match_valid",
        ),
        CheckConstraint(
            "structural_validation IN ('valid', 'invalid', 'unverified')",
            name="structural_validation_valid",
        ),
        CheckConstraint(
            "semantic_status IN ('supported', 'uncertain', 'contradicted', 'unreviewed')",
            name="semantic_status_valid",
        ),
        ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
        ),
        Index("ix_extracted_facts_tender_id_source_document_id", "tender_id", "source_document_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    field_name: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source_match: Mapped[str] = mapped_column(String(16), nullable=False)
    structural_validation: Mapped[str] = mapped_column(String(16), nullable=False)
    semantic_status: Mapped[str] = mapped_column(String(16), nullable=False)
    verification_notes: Mapped[str | None] = mapped_column(Text)

    source_document: Mapped[SourceDocumentRecord] = relationship(back_populates="extracted_facts")


class ExtractedFactEvidence(Base):
    __tablename__ = "extracted_fact_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["fact_id", "tender_id", "source_document_id"],
            [
                "extracted_facts.id",
                "extracted_facts.tender_id",
                "extracted_facts.source_document_id",
            ],
        ),
        ForeignKeyConstraint(
            ["evidence_id", "tender_id", "source_document_id"],
            [
                "evidence_spans.id",
                "evidence_spans.tender_id",
                "evidence_spans.source_document_id",
            ],
        ),
        Index("ix_extracted_fact_evidence_evidence_id_tender_id", "evidence_id", "tender_id"),
    )

    fact_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class AcceptedFactRecord(Base):
    """Accepted facts are copied into each explicit state snapshot."""

    __tablename__ = "accepted_facts"
    __table_args__ = (
        UniqueConstraint("id", "state_id", "tender_id", name="uq_accepted_facts_state_reference"),
        ForeignKeyConstraint(
            ["state_id", "tender_id"], ["tender_states.id", "tender_states.tender_id"]
        ),
        CheckConstraint("length(field_name) > 0", name="field_name_nonempty"),
        CheckConstraint(_value_check("value"), name="value_shape_valid"),
        Index("ix_accepted_facts_tender_id_state_id", "tender_id", "state_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    state_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    field_name: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    state: Mapped["TenderStateRecord"] = relationship(back_populates="accepted_facts")


class AcceptedFactEvidence(Base):
    __tablename__ = "accepted_fact_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["fact_id", "state_id", "tender_id"],
            ["accepted_facts.id", "accepted_facts.state_id", "accepted_facts.tender_id"],
        ),
        ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
        ),
        Index("ix_accepted_fact_evidence_evidence_id_tender_id", "evidence_id", "tender_id"),
    )

    fact_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    state_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class RequirementIdentity(Base):
    """Stable tender-scoped identity; values live in immutable state revisions."""

    __tablename__ = "requirements"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_requirements_id_tender"),
        ForeignKeyConstraint(["tender_id"], ["tenders.id"]),
        Index("ix_requirements_tender_id", "tender_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)

    revisions: Mapped[list["RequirementRevision"]] = relationship(back_populates="requirement")


class TenderStateRecord(Base):
    __tablename__ = "tender_states"
    __table_args__ = (
        UniqueConstraint("tender_id", "version", name="uq_tender_states_tender_id_version"),
        UniqueConstraint("id", "tender_id", name="uq_tender_states_id_tender"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("as_of_order >= 0", name="as_of_order_nonnegative"),
        ForeignKeyConstraint(["tender_id"], ["tenders.id"]),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    as_of_order: Mapped[int] = mapped_column(Integer, nullable=False)

    tender: Mapped[TenderRecord] = relationship(back_populates="states")
    requirement_memberships: Mapped[list["TenderStateRequirement"]] = relationship(
        back_populates="state"
    )
    accepted_facts: Mapped[list["AcceptedFactRecord"]] = relationship(back_populates="state")


class RequirementRevision(Base):
    """One accepted value revision, tied to the state/document that introduced it."""

    __tablename__ = "requirement_revisions"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_requirement_revisions_id_tender"),
        UniqueConstraint(
            "id", "tender_id", "requirement_id", name="uq_requirement_revisions_identity"
        ),
        UniqueConstraint(
            "id",
            "tender_id",
            "requirement_id",
            "introduced_in_state_id",
            name="uq_requirement_revisions_state_identity",
        ),
        ForeignKeyConstraint(
            ["requirement_id", "tender_id"],
            ["requirements.id", "requirements.tender_id"],
        ),
        ForeignKeyConstraint(
            ["introduced_in_state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
        ),
        ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
        ),
        CheckConstraint("length(name) > 0", name="name_nonempty"),
        CheckConstraint(_value_check("value"), name="value_shape_valid"),
        Index("ix_requirement_revisions_tender_id_requirement_id", "tender_id", "requirement_id"),
        Index(
            "ix_requirement_revisions_tender_id_source_document_id",
            "tender_id",
            "source_document_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    requirement_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    introduced_in_state_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    approved_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))

    requirement: Mapped[RequirementIdentity] = relationship(back_populates="revisions")


class TenderStateRequirement(Base):
    """Explicit state membership lets later snapshots reuse unchanged revisions."""

    __tablename__ = "tender_state_requirements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["state_id", "tender_id"], ["tender_states.id", "tender_states.tender_id"]
        ),
        ForeignKeyConstraint(
            ["requirement_id", "tender_id"], ["requirements.id", "requirements.tender_id"]
        ),
        ForeignKeyConstraint(
            ["revision_id", "tender_id", "requirement_id"],
            [
                "requirement_revisions.id",
                "requirement_revisions.tender_id",
                "requirement_revisions.requirement_id",
            ],
        ),
        Index(
            "ix_tender_state_requirements_tender_id_requirement_id", "tender_id", "requirement_id"
        ),
    )

    state_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    requirement_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)

    state: Mapped[TenderStateRecord] = relationship(back_populates="requirement_memberships")


class RequirementRevisionEvidence(Base):
    __tablename__ = "requirement_revision_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["revision_id", "tender_id"],
            ["requirement_revisions.id", "requirement_revisions.tender_id"],
        ),
        ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
        ),
        Index("ix_requirement_revision_evidence_evidence_id_tender_id", "evidence_id", "tender_id"),
    )

    revision_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class AmendmentOperationRecord(Base):
    __tablename__ = "amendment_operations"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_amendment_operations_id_tender"),
        UniqueConstraint(
            "id",
            "tender_id",
            "source_document_id",
            "requirement_id",
            "kind",
            name="uq_amendment_operations_change_reference",
        ),
        UniqueConstraint(
            "id",
            "tender_id",
            "source_document_id",
            "accepted_fact_id",
            "kind",
            name="uq_amendment_operations_fact_change_reference",
        ),
        ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
        ),
        ForeignKeyConstraint(
            ["requirement_id", "tender_id"],
            ["requirements.id", "requirements.tender_id"],
        ),
        CheckConstraint("kind IN ('add', 'update', 'remove')", name="kind_valid"),
        CheckConstraint("kind <> 'add' OR requirement_id IS NOT NULL", name="add_has_requirement"),
        CheckConstraint(
            "accepted_fact_id IS NULL OR (kind = 'update' AND requirement_id IS NULL)",
            name="fact_target_is_update",
        ),
        CheckConstraint(
            "(kind = 'add' AND proposed_name IS NOT NULL AND proposed_value IS NOT NULL) OR "
            "(kind = 'update' AND proposed_name IS NULL AND proposed_value IS NOT NULL) OR "
            "(kind = 'remove' AND proposed_name IS NULL AND proposed_value IS NULL)",
            name="proposal_shape_matches_kind",
        ),
        CheckConstraint(
            "proposed_name IS NULL OR length(proposed_name) > 0", name="proposed_name_nonempty"
        ),
        CheckConstraint(
            f"proposed_value IS NULL OR ({_value_check('proposed_value')})",
            name="proposed_value_valid",
        ),
        Index(
            "ix_amendment_operations_tender_id_source_document_id",
            "tender_id",
            "source_document_id",
        ),
        Index("ix_amendment_operations_tender_id_requirement_id", "tender_id", "requirement_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    requirement_id: Mapped[UUID | None] = mapped_column(Uuid)
    # The prior-state accepted fact row an update targets; facts have no stable identity table.
    accepted_fact_id: Mapped[UUID | None] = mapped_column(Uuid)
    proposed_name: Mapped[str | None] = mapped_column(Text)
    proposed_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))

    changes: Mapped[list["ChangeRecordORM"]] = relationship(
        back_populates="operation",
        primaryjoin="AmendmentOperationRecord.id == foreign(ChangeRecordORM.operation_id)",
    )
    review_issues: Mapped[list["ReviewIssueRecord"]] = relationship(back_populates="operation")


class AmendmentOperationEvidence(Base):
    __tablename__ = "amendment_operation_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["operation_id", "tender_id"],
            ["amendment_operations.id", "amendment_operations.tender_id"],
        ),
        ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
        ),
        Index("ix_amendment_operation_evidence_evidence_id_tender_id", "evidence_id", "tender_id"),
    )

    operation_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class ChangeRecordORM(Base):
    __tablename__ = "change_records"
    __table_args__ = (
        UniqueConstraint("tender_id", "operation_id", name="uq_change_records_tender_operation"),
        UniqueConstraint("id", "tender_id", name="uq_change_records_id_tender"),
        UniqueConstraint(
            "id", "tender_id", "to_state_id", name="uq_change_records_state_reference"
        ),
        ForeignKeyConstraint(
            ["operation_id", "tender_id", "source_document_id", "requirement_id", "kind"],
            [
                "amendment_operations.id",
                "amendment_operations.tender_id",
                "amendment_operations.source_document_id",
                "amendment_operations.requirement_id",
                "amendment_operations.kind",
            ],
        ),
        # MATCH SIMPLE skips a composite key containing NULL; the exactly-one-target check keeps
        # one of the two operation bindings fully populated and therefore enforced.
        ForeignKeyConstraint(
            ["operation_id", "tender_id", "source_document_id", "accepted_fact_id", "kind"],
            [
                "amendment_operations.id",
                "amendment_operations.tender_id",
                "amendment_operations.source_document_id",
                "amendment_operations.accepted_fact_id",
                "amendment_operations.kind",
            ],
            name="fk_change_records_fact_operation",
        ),
        ForeignKeyConstraint(
            ["accepted_fact_id", "from_state_id", "tender_id"],
            ["accepted_facts.id", "accepted_facts.state_id", "accepted_facts.tender_id"],
            name="fk_change_records_from_state_fact",
        ),
        ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
        ),
        ForeignKeyConstraint(
            ["requirement_id", "tender_id"], ["requirements.id", "requirements.tender_id"]
        ),
        ForeignKeyConstraint(
            ["from_state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
        ),
        ForeignKeyConstraint(
            ["to_state_id", "tender_id"], ["tender_states.id", "tender_states.tender_id"]
        ),
        CheckConstraint("kind IN ('add', 'update', 'remove')", name="kind_valid"),
        CheckConstraint(
            "(kind = 'add' AND previous_value IS NULL AND new_value IS NOT NULL) OR "
            "(kind = 'update' AND previous_value IS NOT NULL AND new_value IS NOT NULL) OR "
            "(kind = 'remove' AND previous_value IS NOT NULL AND new_value IS NULL)",
            name="value_shape_matches_kind",
        ),
        CheckConstraint("from_state_id <> to_state_id", name="states_distinct"),
        CheckConstraint(
            "(requirement_id IS NULL) <> (accepted_fact_id IS NULL)", name="one_target"
        ),
        CheckConstraint(
            "accepted_fact_id IS NULL OR kind = 'update'", name="fact_target_is_update"
        ),
        CheckConstraint(
            f"(previous_value IS NULL OR ({_value_check('previous_value')})) AND "
            f"(new_value IS NULL OR ({_value_check('new_value')}))",
            name="values_valid",
        ),
        Index("ix_change_records_tender_id_source_document_id", "tender_id", "source_document_id"),
        Index("ix_change_records_tender_id_requirement_id", "tender_id", "requirement_id"),
        Index("ix_change_records_tender_id_accepted_fact_id", "tender_id", "accepted_fact_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    operation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    requirement_id: Mapped[UUID | None] = mapped_column(Uuid)
    accepted_fact_id: Mapped[UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    new_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    from_state_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    to_state_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)

    operation: Mapped[AmendmentOperationRecord] = relationship(
        back_populates="changes",
        primaryjoin="AmendmentOperationRecord.id == foreign(ChangeRecordORM.operation_id)",
    )


class AmendmentAcceptanceRecord(Base):
    """The exact separate human decision that authorized a durable operation."""

    __tablename__ = "amendment_acceptances"
    __table_args__ = (
        ForeignKeyConstraint(
            ["operation_id", "tender_id"],
            ["amendment_operations.id", "amendment_operations.tender_id"],
        ),
        ForeignKeyConstraint(
            ["verification_execution_id", "tender_id", "source_document_id"],
            [
                "verification_executions.id",
                "verification_executions.tender_id",
                "verification_executions.source_document_id",
            ],
        ),
        UniqueConstraint("tender_id", "decision_id", name="uq_amendment_acceptances_decision"),
        CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        CheckConstraint("operation_sha256 ~ '^[0-9a-f]{64}$'", name="operation_sha256_format"),
    )

    operation_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    decision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    decision_version: Mapped[str] = mapped_column(String(64), nullable=False)
    decision_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    verification_execution_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    operation_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class ReconciliationConflictRecord(Base):
    __tablename__ = "reconciliation_conflicts"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_reconciliation_conflicts_owner"),
        ForeignKeyConstraint(
            ["issue_id", "tender_id"], ["review_issues.id", "review_issues.tender_id"]
        ),
        CheckConstraint("id ~ '^[0-9a-f]{64}$'", name="id_format"),
        CheckConstraint("status IN ('open', 'resolved')", name="status_valid"),
        Index("ix_reconciliation_conflicts_tender_status", "tender_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    issue_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)


class ReconciliationConflictDecisionRecord(Base):
    __tablename__ = "reconciliation_conflict_decisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conflict_id", "tender_id"],
            ["reconciliation_conflicts.id", "reconciliation_conflicts.tender_id"],
        ),
        Index(
            "uq_reconciliation_conflict_terminal_decision",
            "conflict_id",
            unique=True,
            postgresql_where=text("action IN ('accept', 'reject')"),
        ),
        CheckConstraint("conflict_id ~ '^[0-9a-f]{64}$'", name="conflict_id_format"),
        CheckConstraint("action IN ('accept', 'reject', 'defer')", name="action_valid"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    conflict_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    selected_input_id: Mapped[UUID | None] = mapped_column(Uuid)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ChangeEvidence(Base):
    __tablename__ = "change_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["change_id", "tender_id"], ["change_records.id", "change_records.tender_id"]
        ),
        ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
        ),
        Index("ix_change_evidence_evidence_id_tender_id", "evidence_id", "tender_id"),
    )

    change_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class TenderStateChange(Base):
    __tablename__ = "tender_state_changes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["state_id", "tender_id"], ["tender_states.id", "tender_states.tender_id"]
        ),
        # The change must be included in the state it actually produced.
        ForeignKeyConstraint(
            ["change_id", "tender_id", "state_id"],
            ["change_records.id", "change_records.tender_id", "change_records.to_state_id"],
        ),
        Index("ix_tender_state_changes_change_id_tender_id", "change_id", "tender_id"),
    )

    state_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    change_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class ReviewIssueRecord(Base):
    __tablename__ = "review_issues"
    __table_args__ = (
        UniqueConstraint("id", "tender_id", name="uq_review_issues_id_tender"),
        ForeignKeyConstraint(
            ["operation_id", "tender_id"],
            ["amendment_operations.id", "amendment_operations.tender_id"],
        ),
        ForeignKeyConstraint(["tender_id"], ["tenders.id"]),
        CheckConstraint(
            "kind IN ('ambiguity', 'conflict', 'unresolved_target', 'missing_evidence', 'other')",
            name="kind_valid",
        ),
        CheckConstraint("length(description) > 0", name="description_nonempty"),
        Index(
            "ix_review_issues_unresolved_tender",
            "tender_id",
            postgresql_where=text("resolved_at IS NULL"),
        ),
        Index(
            "ix_review_issues_tender_id_operation_id",
            "tender_id",
            "operation_id",
            postgresql_where=text("operation_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    operation_id: Mapped[UUID | None] = mapped_column(Uuid)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    operation: Mapped[AmendmentOperationRecord | None] = relationship(
        back_populates="review_issues"
    )


class ReviewIssueSourceDocument(Base):
    __tablename__ = "review_issue_source_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["issue_id", "tender_id"], ["review_issues.id", "review_issues.tender_id"]
        ),
        ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
        ),
        Index(
            "ix_review_issue_source_documents_source_document_id_tender_id",
            "source_document_id",
            "tender_id",
        ),
    )

    issue_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class ReviewIssueEvidence(Base):
    __tablename__ = "review_issue_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["issue_id", "tender_id"], ["review_issues.id", "review_issues.tender_id"]
        ),
        ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
        ),
        Index("ix_review_issue_evidence_evidence_id_tender_id", "evidence_id", "tender_id"),
    )

    issue_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class VerificationExecutionRecord(Base):
    """Immutable verification and policy snapshots bound to selected artifacts."""

    __tablename__ = "verification_executions"
    __table_args__ = (
        UniqueConstraint(
            "id", "tender_id", "source_document_id", name="uq_verification_executions_owner"
        ),
        CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        CheckConstraint(
            "extraction_artifact_sha256 ~ '^[0-9a-f]{64}$'",
            name="extraction_artifact_sha256_format",
        ),
        CheckConstraint(
            "parse_artifact_sha256 IS NULL OR parse_artifact_sha256 ~ '^[0-9a-f]{64}$'",
            name="parse_artifact_sha256_format",
        ),
        CheckConstraint("candidate_index >= 0", name="candidate_index_nonnegative"),
        CheckConstraint(
            "candidate_evidence_index IS NULL OR candidate_evidence_index >= 0",
            name="candidate_evidence_index_nonnegative",
        ),
        CheckConstraint(
            "(parse_run_id IS NULL) = (parse_artifact_sha256 IS NULL)",
            name="parse_identity_paired",
        ),
        UniqueConstraint("record_sequence", name="uq_verification_executions_record_sequence"),
        CheckConstraint(
            "(record_sequence IS NULL) = (recorded_at IS NULL)",
            name="verification_executions_recording_pair",
        ),
        CheckConstraint(
            "(document_kind = 'original' AND candidate_collection IN ('metadata', "
            "'requirements')) OR (document_kind = 'amendment' AND candidate_collection IN "
            "('proposals', 'instructions'))",
            name="candidate_collection_matches_kind",
        ),
        ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name="fk_verification_executions_source_owner",
        ),
        ForeignKeyConstraint(
            ["extraction_run_id", "source_document_id", "source_sha256"],
            [
                "extraction_runs.id",
                "extraction_runs.source_document_id",
                "extraction_runs.source_sha256",
            ],
            name="fk_verification_executions_extraction_identity",
        ),
        ForeignKeyConstraint(
            ["parse_run_id", "source_document_id", "source_sha256", "parse_artifact_sha256"],
            [
                "document_parse_runs.id",
                "document_parse_runs.source_document_id",
                "document_parse_runs.source_sha256",
                "document_parse_runs.artifact_sha256",
            ],
            name="fk_verification_executions_parse_identity",
        ),
        Index(
            "ix_verification_executions_candidate",
            "tender_id",
            "source_document_id",
            "extraction_run_id",
            "candidate_collection",
            "candidate_index",
            "candidate_evidence_index",
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    document_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    extraction_run_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    extraction_artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_collection: Mapped[str] = mapped_column(String(16), nullable=False)
    candidate_index: Mapped[int] = mapped_column(Integer, nullable=False)
    candidate_evidence_index: Mapped[int | None] = mapped_column(Integer)
    parse_run_id: Mapped[UUID | None] = mapped_column(Uuid)
    parse_artifact_sha256: Mapped[str | None] = mapped_column(String(64))
    verification: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    policy: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    record_sequence: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        server_default=text("nextval('verification_execution_record_sequence'::regclass)"),
    )
    recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, server_default=text("clock_timestamp()")
    )


class ReviewDecisionRecord(Base):
    """Append-only explicit review decision attached to one verification execution."""

    __tablename__ = "verification_review_decisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["verification_execution_id", "tender_id", "source_document_id"],
            [
                "verification_executions.id",
                "verification_executions.tender_id",
                "verification_executions.source_document_id",
            ],
            name="fk_verification_review_decisions_execution_owner",
        ),
        Index(
            "ix_verification_review_decisions_execution_id_id",
            "verification_execution_id",
            "id",
        ),
        UniqueConstraint(
            "verification_execution_id", "decision_order", name="uq_review_decision_execution_order"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    tender_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    verification_execution_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    decision_order: Mapped[int | None] = mapped_column(Integer)
    decision: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
