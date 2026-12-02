"""Persist versioned verification and explicit review history.

Revision ID: e8a4c6d71b20
Revises: 2e6bf141a7c9
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e8a4c6d71b20"
down_revision: str | Sequence[str] | None = "2e6bf141a7c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_extraction_runs_source_identity",
        "extraction_runs",
        ["id", "source_document_id", "source_sha256"],
    )
    op.create_unique_constraint(
        "uq_document_parse_runs_artifact_identity",
        "document_parse_runs",
        ["id", "source_document_id", "source_sha256", "artifact_sha256"],
    )
    op.create_table(
        "verification_executions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("document_kind", sa.String(length=16), nullable=False),
        sa.Column("extraction_run_id", sa.Uuid(), nullable=False),
        sa.Column("extraction_artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("candidate_collection", sa.String(length=16), nullable=False),
        sa.Column("candidate_index", sa.Integer(), nullable=False),
        sa.Column("candidate_evidence_index", sa.Integer(), nullable=True),
        sa.Column("parse_run_id", sa.Uuid(), nullable=True),
        sa.Column("parse_artifact_sha256", sa.String(length=64), nullable=True),
        sa.Column("verification", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("policy", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        sa.CheckConstraint(
            "extraction_artifact_sha256 ~ '^[0-9a-f]{64}$'",
            name="extraction_artifact_sha256_format",
        ),
        sa.CheckConstraint(
            "parse_artifact_sha256 IS NULL OR parse_artifact_sha256 ~ '^[0-9a-f]{64}$'",
            name="parse_artifact_sha256_format",
        ),
        sa.CheckConstraint("candidate_index >= 0", name="candidate_index_nonnegative"),
        sa.CheckConstraint(
            "candidate_evidence_index IS NULL OR candidate_evidence_index >= 0",
            name="candidate_evidence_index_nonnegative",
        ),
        sa.CheckConstraint(
            "(parse_run_id IS NULL) = (parse_artifact_sha256 IS NULL)",
            name="parse_identity_paired",
        ),
        sa.CheckConstraint(
            "(document_kind = 'original' AND candidate_collection IN ('metadata', "
            "'requirements')) OR (document_kind = 'amendment' AND candidate_collection IN "
            "('proposals', 'instructions'))",
            name="candidate_collection_matches_kind",
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "tender_id"],
            ["source_documents.id", "source_documents.tender_id"],
            name="fk_verification_executions_source_owner",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_run_id", "source_document_id", "source_sha256"],
            [
                "extraction_runs.id",
                "extraction_runs.source_document_id",
                "extraction_runs.source_sha256",
            ],
            name="fk_verification_executions_extraction_identity",
        ),
        sa.ForeignKeyConstraint(
            ["parse_run_id", "source_document_id", "source_sha256", "parse_artifact_sha256"],
            [
                "document_parse_runs.id",
                "document_parse_runs.source_document_id",
                "document_parse_runs.source_sha256",
                "document_parse_runs.artifact_sha256",
            ],
            name="fk_verification_executions_parse_identity",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_verification_executions"),
        sa.UniqueConstraint(
            "id", "tender_id", "source_document_id", name="uq_verification_executions_owner"
        ),
    )
    op.create_index(
        "ix_verification_executions_candidate",
        "verification_executions",
        [
            "tender_id",
            "source_document_id",
            "extraction_run_id",
            "candidate_collection",
            "candidate_index",
            "candidate_evidence_index",
            "id",
        ],
    )
    op.create_table(
        "verification_review_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("verification_execution_id", sa.Uuid(), nullable=False),
        sa.Column("decision", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["verification_execution_id", "tender_id", "source_document_id"],
            [
                "verification_executions.id",
                "verification_executions.tender_id",
                "verification_executions.source_document_id",
            ],
            name="fk_verification_review_decisions_execution_owner",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_verification_review_decisions"),
    )
    op.create_index(
        "ix_verification_review_decisions_execution_id_id",
        "verification_review_decisions",
        ["verification_execution_id", "id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_verification_review_decisions_execution_id_id",
        table_name="verification_review_decisions",
    )
    op.drop_table("verification_review_decisions")
    op.drop_index("ix_verification_executions_candidate", table_name="verification_executions")
    op.drop_table("verification_executions")
    op.drop_constraint(
        "uq_document_parse_runs_artifact_identity", "document_parse_runs", type_="unique"
    )
    op.drop_constraint("uq_extraction_runs_source_identity", "extraction_runs", type_="unique")
