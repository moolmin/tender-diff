"""Persist append-only document parsing execution history.

Revision ID: 9d7e4c2a1b60
Revises: 4a9301c8b4a2
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9d7e4c2a1b60"
down_revision: str | Sequence[str] | None = "4a9301c8b4a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_source_documents_id_sha256", "source_documents", ["id", "content_sha256"]
    )
    op.create_table(
        "document_parse_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("parser_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=True),
        sa.Column("artifact_size_bytes", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        sa.CheckConstraint(
            "artifact_sha256 IS NULL OR artifact_sha256 ~ '^[0-9a-f]{64}$'",
            name="artifact_sha256_format",
        ),
        sa.CheckConstraint(
            "outcome IN ('success', 'no_text', 'partial', 'failed')", name="outcome_valid"
        ),
        sa.CheckConstraint(
            "artifact_size_bytes IS NULL OR artifact_size_bytes > 0",
            name="artifact_size_positive",
        ),
        sa.CheckConstraint("finished_at >= started_at", name="timestamps_ordered"),
        sa.CheckConstraint(
            "(artifact_sha256 IS NULL) = (artifact_size_bytes IS NULL)",
            name="artifact_metadata_paired",
        ),
        sa.CheckConstraint(
            "(outcome = 'failed' AND failure_code IS NOT NULL) OR "
            "(outcome <> 'failed' AND failure_code IS NULL)",
            name="failure_matches_outcome",
        ),
        sa.CheckConstraint(
            "outcome = 'failed' OR artifact_sha256 IS NOT NULL",
            name="usable_outcome_has_artifact",
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "source_sha256"],
            ["source_documents.id", "source_documents.content_sha256"],
            name="fk_document_parse_runs_source_identity",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_parse_runs"),
    )
    op.create_index(
        "ix_document_parse_runs_source_started_id",
        "document_parse_runs",
        ["source_document_id", "started_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_parse_runs_source_started_id", table_name="document_parse_runs")
    op.drop_table("document_parse_runs")
    op.drop_constraint("uq_source_documents_id_sha256", "source_documents", type_="unique")
