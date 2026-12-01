"""Persist immutable extraction results and execution history.

Revision ID: 2e6bf141a7c9
Revises: 9d7e4c2a1b60
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2e6bf141a7c9"
down_revision: str | Sequence[str] | None = "9d7e4c2a1b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "extraction_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("configuration", postgresql.JSONB(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("result_artifact", postgresql.JSONB(), nullable=True),
        sa.Column("failure", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        sa.CheckConstraint("finished_at >= started_at", name="timestamps_ordered"),
        sa.CheckConstraint("outcome IN ('success', 'failed')", name="outcome_valid"),
        sa.CheckConstraint(
            "(outcome = 'success') = (result_artifact IS NOT NULL)", name="artifact_matches_outcome"
        ),
        sa.CheckConstraint(
            "(outcome = 'failed') = (failure IS NOT NULL)", name="failure_matches_outcome"
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id", "source_sha256"],
            ["source_documents.id", "source_documents.content_sha256"],
            name="fk_extraction_runs_source_identity",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_extraction_runs"),
    )
    op.create_index(
        "ix_extraction_runs_source_started_id",
        "extraction_runs",
        ["source_document_id", "started_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_extraction_runs_source_started_id", table_name="extraction_runs")
    op.drop_table("extraction_runs")
