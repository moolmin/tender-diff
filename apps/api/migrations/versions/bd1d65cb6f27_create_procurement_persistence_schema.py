"""create procurement persistence schema

Revision ID: bd1d65cb6f27
Revises:
Create Date: 2026-11-30 15:05:26.916139
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "bd1d65cb6f27"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _value_check(column: str) -> str:
    return (
        f"jsonb_typeof({column}) = 'object' AND {column} ? 'kind' AND {column} ? 'value' "
        f"AND {column} - 'kind' - 'value' = '{{}}'::jsonb "
        f"AND ({column}->>'kind', jsonb_typeof({column}->'value')) IN "
        "(('text', 'string'), ('date', 'string'), ('decimal', 'string'), ('boolean', 'boolean'))"
    )


def upgrade() -> None:
    op.create_table(
        "tenders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("buyer", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(title) > 0", name=op.f("ck_tenders_title_nonempty")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenders")),
    )
    op.create_table(
        "requirements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tender_id"], ["tenders.id"], name=op.f("fk_requirements_tender_id_tenders")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requirements")),
        sa.UniqueConstraint("id", "tender_id", name="uq_requirements_id_tender"),
    )
    op.create_index("ix_requirements_tender_id", "requirements", ["tender_id"], unique=False)
    op.create_table(
        "source_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("published_at", sa.Date(), nullable=True),
        sa.Column("amendment_order", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "content_sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_source_documents_sha256_format")
        ),
        sa.CheckConstraint(
            "kind <> 'original' OR amendment_order IS NULL",
            name=op.f("ck_source_documents_original_has_no_order"),
        ),
        sa.CheckConstraint(
            "kind IN ('original', 'amendment')", name=op.f("ck_source_documents_kind_valid")
        ),
        sa.CheckConstraint(
            "amendment_order IS NULL OR amendment_order >= 1",
            name=op.f("ck_source_documents_order_positive"),
        ),
        sa.CheckConstraint(
            "length(filename) > 0", name=op.f("ck_source_documents_filename_nonempty")
        ),
        sa.ForeignKeyConstraint(
            ["tender_id"], ["tenders.id"], name=op.f("fk_source_documents_tender_id_tenders")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_documents")),
        sa.UniqueConstraint("id", "tender_id", name="uq_source_documents_id_tender"),
    )
    op.create_index(
        "ix_source_documents_tender_id", "source_documents", ["tender_id"], unique=False
    )
    op.create_index(
        "uq_source_documents_amendment_order",
        "source_documents",
        ["tender_id", "amendment_order"],
        unique=True,
        postgresql_where=sa.text("kind = 'amendment' AND amendment_order IS NOT NULL"),
    )
    op.create_index(
        "uq_source_documents_one_original",
        "source_documents",
        ["tender_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'original'"),
    )
    op.create_table(
        "tender_states",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("as_of_order", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "as_of_order >= 0", name=op.f("ck_tender_states_as_of_order_nonnegative")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_tender_states_version_positive")),
        sa.ForeignKeyConstraint(
            ["tender_id"], ["tenders.id"], name=op.f("fk_tender_states_tender_id_tenders")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tender_states")),
        sa.UniqueConstraint("id", "tender_id", name="uq_tender_states_id_tender"),
        sa.UniqueConstraint("tender_id", "version", name="uq_tender_states_tender_id_version"),
    )
    op.create_table(
        "accepted_facts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("state_id", sa.Uuid(), nullable=False),
        sa.Column("field_name", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            _value_check("value"),
            name=op.f("ck_accepted_facts_value_shape_valid"),
        ),
        sa.CheckConstraint(
            "length(field_name) > 0", name=op.f("ck_accepted_facts_field_name_nonempty")
        ),
        sa.ForeignKeyConstraint(
            ["state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
            name=op.f("fk_accepted_facts_state_id_tender_states"),
        ),
        sa.PrimaryKeyConstraint("id", "state_id", name=op.f("pk_accepted_facts")),
        sa.UniqueConstraint(
            "id", "state_id", "tender_id", name="uq_accepted_facts_state_reference"
        ),
    )
    op.create_index(
        "ix_accepted_facts_tender_id_state_id",
        "accepted_facts",
        ["tender_id", "state_id"],
        unique=False,
    )
    op.create_table(
        "amendment_operations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=True),
        sa.Column("proposed_name", sa.Text(), nullable=True),
        sa.Column("proposed_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint(
            "kind <> 'add' OR requirement_id IS NOT NULL",
            name=op.f("ck_amendment_operations_add_has_requirement"),
        ),
        sa.CheckConstraint(
            "kind IN ('add', 'update', 'remove')", name=op.f("ck_amendment_operations_kind_valid")
        ),
        sa.CheckConstraint(
            "(kind = 'add' AND proposed_name IS NOT NULL AND proposed_value IS NOT NULL) OR "
            "(kind = 'update' AND proposed_name IS NULL AND proposed_value IS NOT NULL) OR "
            "(kind = 'remove' AND proposed_name IS NULL AND proposed_value IS NULL)",
            name=op.f("ck_amendment_operations_proposal_shape_matches_kind"),
        ),
        sa.CheckConstraint(
            "proposed_name IS NULL OR length(proposed_name) > 0",
            name=op.f("ck_amendment_operations_proposed_name_nonempty"),
        ),
        sa.CheckConstraint(
            f"proposed_value IS NULL OR ({_value_check('proposed_value')})",
            name=op.f("ck_amendment_operations_proposed_value_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["requirement_id", "tender_id"],
            ["requirements.id", "requirements.tender_id"],
            name=op.f("fk_amendment_operations_requirement_id_requirements"),
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name=op.f("fk_amendment_operations_source_document_id_source_documents"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_amendment_operations")),
        sa.UniqueConstraint(
            "id",
            "tender_id",
            "source_document_id",
            "requirement_id",
            "kind",
            name="uq_amendment_operations_change_reference",
        ),
        sa.UniqueConstraint("id", "tender_id", name="uq_amendment_operations_id_tender"),
    )
    op.create_index(
        "ix_amendment_operations_tender_id_source_document_id",
        "amendment_operations",
        ["tender_id", "source_document_id"],
        unique=False,
    )
    op.create_table(
        "evidence_spans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("section", sa.Text(), nullable=True),
        sa.Column("paragraph", sa.Integer(), nullable=True),
        sa.Column("start_offset", sa.Integer(), nullable=True),
        sa.Column("end_offset", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "end_offset IS NULL OR end_offset >= 0",
            name=op.f("ck_evidence_spans_end_offset_nonnegative"),
        ),
        sa.CheckConstraint("length(quote) > 0", name=op.f("ck_evidence_spans_quote_nonempty")),
        sa.CheckConstraint(
            "page IS NULL OR page >= 1", name=op.f("ck_evidence_spans_page_positive")
        ),
        sa.CheckConstraint(
            "paragraph IS NULL OR paragraph >= 1", name=op.f("ck_evidence_spans_paragraph_positive")
        ),
        sa.CheckConstraint(
            "start_offset IS NULL OR end_offset IS NULL OR end_offset >= start_offset",
            name=op.f("ck_evidence_spans_offset_order_valid"),
        ),
        sa.CheckConstraint(
            "start_offset IS NULL OR start_offset >= 0",
            name=op.f("ck_evidence_spans_start_offset_nonnegative"),
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name=op.f("fk_evidence_spans_source_document_id_source_documents"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_spans")),
        sa.UniqueConstraint("id", "tender_id", name="uq_evidence_spans_id_tender"),
        sa.UniqueConstraint(
            "id", "tender_id", "source_document_id", name="uq_evidence_spans_document_reference"
        ),
    )
    op.create_index(
        "ix_evidence_spans_tender_id_source_document_id",
        "evidence_spans",
        ["tender_id", "source_document_id"],
        unique=False,
    )
    op.create_table(
        "extracted_facts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("field_name", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_match", sa.String(length=16), nullable=False),
        sa.Column("structural_validation", sa.String(length=16), nullable=False),
        sa.Column("semantic_status", sa.String(length=16), nullable=False),
        sa.Column("verification_notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            _value_check("value"),
            name=op.f("ck_extracted_facts_value_shape_valid"),
        ),
        sa.CheckConstraint(
            "semantic_status IN ('supported', 'uncertain', 'contradicted', 'unreviewed')",
            name=op.f("ck_extracted_facts_semantic_status_valid"),
        ),
        sa.CheckConstraint(
            "source_match IN ('matched', 'not_matched', 'unverified')",
            name=op.f("ck_extracted_facts_source_match_valid"),
        ),
        sa.CheckConstraint(
            "structural_validation IN ('valid', 'invalid', 'unverified')",
            name=op.f("ck_extracted_facts_structural_validation_valid"),
        ),
        sa.CheckConstraint(
            "length(field_name) > 0", name=op.f("ck_extracted_facts_field_name_nonempty")
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name=op.f("fk_extracted_facts_source_document_id_source_documents"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extracted_facts")),
        sa.UniqueConstraint("id", "tender_id", name="uq_extracted_facts_id_tender"),
        sa.UniqueConstraint(
            "id",
            "tender_id",
            "source_document_id",
            name="uq_extracted_facts_document_reference",
        ),
    )
    op.create_index(
        "ix_extracted_facts_tender_id_source_document_id",
        "extracted_facts",
        ["tender_id", "source_document_id"],
        unique=False,
    )
    op.create_table(
        "requirement_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("introduced_in_state_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            _value_check("value"),
            name=op.f("ck_requirement_revisions_value_shape_valid"),
        ),
        sa.CheckConstraint("length(name) > 0", name=op.f("ck_requirement_revisions_name_nonempty")),
        sa.ForeignKeyConstraint(
            ["introduced_in_state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
            name=op.f("fk_requirement_revisions_introduced_in_state_id_tender_states"),
        ),
        sa.ForeignKeyConstraint(
            ["requirement_id", "tender_id"],
            ["requirements.id", "requirements.tender_id"],
            name=op.f("fk_requirement_revisions_requirement_id_requirements"),
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name=op.f("fk_requirement_revisions_source_document_id_source_documents"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requirement_revisions")),
        sa.UniqueConstraint(
            "id",
            "tender_id",
            "requirement_id",
            "introduced_in_state_id",
            name="uq_requirement_revisions_state_identity",
        ),
        sa.UniqueConstraint(
            "id", "tender_id", "requirement_id", name="uq_requirement_revisions_identity"
        ),
        sa.UniqueConstraint("id", "tender_id", name="uq_requirement_revisions_id_tender"),
    )
    op.create_index(
        "ix_requirement_revisions_tender_id_requirement_id",
        "requirement_revisions",
        ["tender_id", "requirement_id"],
        unique=False,
    )
    op.create_table(
        "accepted_fact_evidence",
        sa.Column("fact_id", sa.Uuid(), nullable=False),
        sa.Column("state_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
            name=op.f("fk_accepted_fact_evidence_evidence_id_evidence_spans"),
        ),
        sa.ForeignKeyConstraint(
            ["fact_id", "state_id", "tender_id"],
            ["accepted_facts.id", "accepted_facts.state_id", "accepted_facts.tender_id"],
            name=op.f("fk_accepted_fact_evidence_fact_id_accepted_facts"),
        ),
        sa.PrimaryKeyConstraint(
            "fact_id", "state_id", "evidence_id", name=op.f("pk_accepted_fact_evidence")
        ),
    )
    op.create_table(
        "amendment_operation_evidence",
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
            name=op.f("fk_amendment_operation_evidence_evidence_id_evidence_spans"),
        ),
        sa.ForeignKeyConstraint(
            ["operation_id", "tender_id"],
            ["amendment_operations.id", "amendment_operations.tender_id"],
            name=op.f("fk_amendment_operation_evidence_operation_id_amendment_operations"),
        ),
        sa.PrimaryKeyConstraint(
            "operation_id", "evidence_id", name=op.f("pk_amendment_operation_evidence")
        ),
    )
    op.create_table(
        "change_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("previous_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("from_state_id", sa.Uuid(), nullable=False),
        sa.Column("to_state_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(kind = 'add' AND previous_value IS NULL AND new_value IS NOT NULL) OR "
            "(kind = 'update' AND previous_value IS NOT NULL AND new_value IS NOT NULL) OR "
            "(kind = 'remove' AND previous_value IS NOT NULL AND new_value IS NULL)",
            name=op.f("ck_change_records_value_shape_matches_kind"),
        ),
        sa.CheckConstraint(
            f"(previous_value IS NULL OR ({_value_check('previous_value')})) AND "
            f"(new_value IS NULL OR ({_value_check('new_value')}))",
            name=op.f("ck_change_records_values_valid"),
        ),
        sa.CheckConstraint(
            "kind IN ('add', 'update', 'remove')", name=op.f("ck_change_records_kind_valid")
        ),
        sa.CheckConstraint(
            "from_state_id <> to_state_id", name=op.f("ck_change_records_states_distinct")
        ),
        sa.ForeignKeyConstraint(
            ["from_state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
            name=op.f("fk_change_records_from_state_id_tender_states"),
        ),
        sa.ForeignKeyConstraint(
            ["operation_id", "tender_id", "source_document_id", "requirement_id", "kind"],
            [
                "amendment_operations.id",
                "amendment_operations.tender_id",
                "amendment_operations.source_document_id",
                "amendment_operations.requirement_id",
                "amendment_operations.kind",
            ],
            name=op.f("fk_change_records_operation_id_amendment_operations"),
        ),
        sa.ForeignKeyConstraint(
            ["requirement_id", "tender_id"],
            ["requirements.id", "requirements.tender_id"],
            name=op.f("fk_change_records_requirement_id_requirements"),
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name=op.f("fk_change_records_source_document_id_source_documents"),
        ),
        sa.ForeignKeyConstraint(
            ["to_state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
            name=op.f("fk_change_records_to_state_id_tender_states"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_records")),
        sa.UniqueConstraint(
            "id", "tender_id", "to_state_id", name="uq_change_records_state_reference"
        ),
        sa.UniqueConstraint("id", "tender_id", name="uq_change_records_id_tender"),
    )
    op.create_index(
        "ix_change_records_tender_id_requirement_id",
        "change_records",
        ["tender_id", "requirement_id"],
        unique=False,
    )
    op.create_index(
        "ix_change_records_tender_id_source_document_id",
        "change_records",
        ["tender_id", "source_document_id"],
        unique=False,
    )
    op.create_table(
        "extracted_fact_evidence",
        sa.Column("fact_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id", "tender_id", "source_document_id"],
            ["evidence_spans.id", "evidence_spans.tender_id", "evidence_spans.source_document_id"],
            name=op.f("fk_extracted_fact_evidence_evidence_id_evidence_spans"),
        ),
        sa.ForeignKeyConstraint(
            ["fact_id", "tender_id", "source_document_id"],
            [
                "extracted_facts.id",
                "extracted_facts.tender_id",
                "extracted_facts.source_document_id",
            ],
            name=op.f("fk_extracted_fact_evidence_fact_id_extracted_facts"),
        ),
        sa.PrimaryKeyConstraint("fact_id", "evidence_id", name=op.f("pk_extracted_fact_evidence")),
    )
    op.create_table(
        "requirement_revision_evidence",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
            name=op.f("fk_requirement_revision_evidence_evidence_id_evidence_spans"),
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "tender_id"],
            ["requirement_revisions.id", "requirement_revisions.tender_id"],
            name=op.f("fk_requirement_revision_evidence_revision_id_requirement_revisions"),
        ),
        sa.PrimaryKeyConstraint(
            "revision_id", "evidence_id", name=op.f("pk_requirement_revision_evidence")
        ),
    )
    op.create_table(
        "review_issues",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("operation_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('ambiguity', 'conflict', 'unresolved_target', 'missing_evidence', 'other')",
            name=op.f("ck_review_issues_kind_valid"),
        ),
        sa.CheckConstraint(
            "length(description) > 0", name=op.f("ck_review_issues_description_nonempty")
        ),
        sa.ForeignKeyConstraint(
            ["operation_id", "tender_id"],
            ["amendment_operations.id", "amendment_operations.tender_id"],
            name=op.f("fk_review_issues_operation_id_amendment_operations"),
        ),
        sa.ForeignKeyConstraint(
            ["tender_id"], ["tenders.id"], name=op.f("fk_review_issues_tender_id_tenders")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_issues")),
        sa.UniqueConstraint("id", "tender_id", name="uq_review_issues_id_tender"),
    )
    op.create_index(
        "ix_review_issues_unresolved_tender",
        "review_issues",
        ["tender_id"],
        unique=False,
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.create_table(
        "tender_state_requirements",
        sa.Column("state_id", sa.Uuid(), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["requirement_id", "tender_id"],
            ["requirements.id", "requirements.tender_id"],
            name=op.f("fk_tender_state_requirements_requirement_id_requirements"),
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "tender_id", "requirement_id"],
            [
                "requirement_revisions.id",
                "requirement_revisions.tender_id",
                "requirement_revisions.requirement_id",
            ],
            name=op.f("fk_tender_state_requirements_revision_id_requirement_revisions"),
        ),
        sa.ForeignKeyConstraint(
            ["state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
            name=op.f("fk_tender_state_requirements_state_id_tender_states"),
        ),
        sa.PrimaryKeyConstraint(
            "state_id", "requirement_id", name=op.f("pk_tender_state_requirements")
        ),
    )
    op.create_index(
        "ix_tender_state_requirements_tender_id_requirement_id",
        "tender_state_requirements",
        ["tender_id", "requirement_id"],
        unique=False,
    )
    op.create_table(
        "change_evidence",
        sa.Column("change_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["change_id", "tender_id"],
            ["change_records.id", "change_records.tender_id"],
            name=op.f("fk_change_evidence_change_id_change_records"),
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
            name=op.f("fk_change_evidence_evidence_id_evidence_spans"),
        ),
        sa.PrimaryKeyConstraint("change_id", "evidence_id", name=op.f("pk_change_evidence")),
    )
    op.create_table(
        "review_issue_evidence",
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id", "tender_id"],
            ["evidence_spans.id", "evidence_spans.tender_id"],
            name=op.f("fk_review_issue_evidence_evidence_id_evidence_spans"),
        ),
        sa.ForeignKeyConstraint(
            ["issue_id", "tender_id"],
            ["review_issues.id", "review_issues.tender_id"],
            name=op.f("fk_review_issue_evidence_issue_id_review_issues"),
        ),
        sa.PrimaryKeyConstraint("issue_id", "evidence_id", name=op.f("pk_review_issue_evidence")),
    )
    op.create_table(
        "review_issue_source_documents",
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["issue_id", "tender_id"],
            ["review_issues.id", "review_issues.tender_id"],
            name=op.f("fk_review_issue_source_documents_issue_id_review_issues"),
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name=op.f("fk_review_issue_source_documents_source_document_id_source_documents"),
        ),
        sa.PrimaryKeyConstraint(
            "issue_id", "source_document_id", name=op.f("pk_review_issue_source_documents")
        ),
    )
    op.create_table(
        "tender_state_changes",
        sa.Column("state_id", sa.Uuid(), nullable=False),
        sa.Column("change_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["change_id", "tender_id", "state_id"],
            ["change_records.id", "change_records.tender_id", "change_records.to_state_id"],
            name=op.f("fk_tender_state_changes_change_id_change_records"),
        ),
        sa.ForeignKeyConstraint(
            ["state_id", "tender_id"],
            ["tender_states.id", "tender_states.tender_id"],
            name=op.f("fk_tender_state_changes_state_id_tender_states"),
        ),
        sa.PrimaryKeyConstraint("state_id", "change_id", name=op.f("pk_tender_state_changes")),
    )
    op.create_index(
        "ix_accepted_fact_evidence_evidence_id_tender_id",
        "accepted_fact_evidence",
        ["evidence_id", "tender_id"],
        unique=False,
    )
    op.create_index(
        "ix_amendment_operation_evidence_evidence_id_tender_id",
        "amendment_operation_evidence",
        ["evidence_id", "tender_id"],
        unique=False,
    )
    op.create_index(
        "ix_amendment_operations_tender_id_requirement_id",
        "amendment_operations",
        ["tender_id", "requirement_id"],
        unique=False,
    )
    op.create_index(
        "ix_change_evidence_evidence_id_tender_id",
        "change_evidence",
        ["evidence_id", "tender_id"],
        unique=False,
    )
    op.create_index(
        "ix_extracted_fact_evidence_evidence_id_tender_id",
        "extracted_fact_evidence",
        ["evidence_id", "tender_id"],
        unique=False,
    )
    op.create_index(
        "ix_requirement_revision_evidence_evidence_id_tender_id",
        "requirement_revision_evidence",
        ["evidence_id", "tender_id"],
        unique=False,
    )
    op.create_index(
        "ix_requirement_revisions_tender_id_source_document_id",
        "requirement_revisions",
        ["tender_id", "source_document_id"],
        unique=False,
    )
    op.create_index(
        "ix_review_issue_evidence_evidence_id_tender_id",
        "review_issue_evidence",
        ["evidence_id", "tender_id"],
        unique=False,
    )
    op.create_index(
        "ix_review_issue_source_documents_source_document_id_tender_id",
        "review_issue_source_documents",
        ["source_document_id", "tender_id"],
        unique=False,
    )
    op.create_index(
        "ix_review_issues_tender_id_operation_id",
        "review_issues",
        ["tender_id", "operation_id"],
        unique=False,
        postgresql_where=sa.text("operation_id IS NOT NULL"),
    )
    op.create_index(
        "ix_tender_state_changes_change_id_tender_id",
        "tender_state_changes",
        ["change_id", "tender_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_tender_state_changes_change_id_tender_id", table_name="tender_state_changes")
    op.drop_index(
        "ix_review_issues_tender_id_operation_id",
        table_name="review_issues",
        postgresql_where=sa.text("operation_id IS NOT NULL"),
    )
    op.drop_index(
        "ix_review_issue_source_documents_source_document_id_tender_id",
        table_name="review_issue_source_documents",
    )
    op.drop_index(
        "ix_review_issue_evidence_evidence_id_tender_id", table_name="review_issue_evidence"
    )
    op.drop_index(
        "ix_requirement_revisions_tender_id_source_document_id",
        table_name="requirement_revisions",
    )
    op.drop_index(
        "ix_requirement_revision_evidence_evidence_id_tender_id",
        table_name="requirement_revision_evidence",
    )
    op.drop_index(
        "ix_extracted_fact_evidence_evidence_id_tender_id",
        table_name="extracted_fact_evidence",
    )
    op.drop_index("ix_change_evidence_evidence_id_tender_id", table_name="change_evidence")
    op.drop_index(
        "ix_amendment_operations_tender_id_requirement_id", table_name="amendment_operations"
    )
    op.drop_index(
        "ix_amendment_operation_evidence_evidence_id_tender_id",
        table_name="amendment_operation_evidence",
    )
    op.drop_index(
        "ix_accepted_fact_evidence_evidence_id_tender_id", table_name="accepted_fact_evidence"
    )
    op.drop_table("tender_state_changes")
    op.drop_table("review_issue_source_documents")
    op.drop_table("review_issue_evidence")
    op.drop_table("change_evidence")
    op.drop_index(
        "ix_tender_state_requirements_tender_id_requirement_id",
        table_name="tender_state_requirements",
    )
    op.drop_table("tender_state_requirements")
    op.drop_index(
        "ix_review_issues_unresolved_tender",
        table_name="review_issues",
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.drop_table("review_issues")
    op.drop_table("requirement_revision_evidence")
    op.drop_table("extracted_fact_evidence")
    op.drop_index("ix_change_records_tender_id_source_document_id", table_name="change_records")
    op.drop_index("ix_change_records_tender_id_requirement_id", table_name="change_records")
    op.drop_table("change_records")
    op.drop_table("amendment_operation_evidence")
    op.drop_table("accepted_fact_evidence")
    op.drop_index(
        "ix_requirement_revisions_tender_id_requirement_id", table_name="requirement_revisions"
    )
    op.drop_table("requirement_revisions")
    op.drop_index("ix_extracted_facts_tender_id_source_document_id", table_name="extracted_facts")
    op.drop_table("extracted_facts")
    op.drop_index("ix_evidence_spans_tender_id_source_document_id", table_name="evidence_spans")
    op.drop_table("evidence_spans")
    op.drop_index(
        "ix_amendment_operations_tender_id_source_document_id", table_name="amendment_operations"
    )
    op.drop_table("amendment_operations")
    op.drop_index("ix_accepted_facts_tender_id_state_id", table_name="accepted_facts")
    op.drop_table("accepted_facts")
    op.drop_table("tender_states")
    op.drop_index(
        "uq_source_documents_one_original",
        table_name="source_documents",
        postgresql_where=sa.text("kind = 'original'"),
    )
    op.drop_index(
        "uq_source_documents_amendment_order",
        table_name="source_documents",
        postgresql_where=sa.text("kind = 'amendment' AND amendment_order IS NOT NULL"),
    )
    op.drop_index("ix_source_documents_tender_id", table_name="source_documents")
    op.drop_table("source_documents")
    op.drop_index("ix_requirements_tender_id", table_name="requirements")
    op.drop_table("requirements")
    op.drop_table("tenders")
