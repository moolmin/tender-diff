"""Persist immutable evaluation artifacts."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "ab91c7d4e620"
down_revision: str | Sequence[str] | None = "b5e2c8f1a903"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("dataset_version", sa.Text(), nullable=False),
        sa.Column("dataset_fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("provider_kind", sa.String(16), nullable=False),
        sa.Column("protocol_version", sa.Text(), nullable=False),
        sa.Column("scoring_version", sa.Text(), nullable=False),
        sa.Column("git_revision", sa.Text()),
        sa.Column("git_dirty", sa.Boolean()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("artifact", postgresql.JSONB(), nullable=False),
        sa.Column("artifact_sha256", sa.String(64), nullable=False),
        sa.Column("rescored_from_run_id", sa.Uuid(), sa.ForeignKey("evaluation_runs.id")),
        sa.CheckConstraint("mode IN ('extraction', 'end_to_end')", name="mode_valid"),
        sa.CheckConstraint(
            "dataset_fingerprint ~ '^[0-9a-f]{64}$'", name="dataset_fingerprint_format"
        ),
        sa.CheckConstraint("status IN ('completed', 'partial', 'failed')", name="status_valid"),
        sa.CheckConstraint(
            "provider_kind IN ('scripted_fake', 'openai', 'mixed')", name="provider_kind_valid"
        ),
        sa.CheckConstraint("artifact_sha256 ~ '^[0-9a-f]{64}$'", name="artifact_sha256_format"),
        sa.CheckConstraint("finished_at >= created_at", name="timestamps_ordered"),
    )
    op.create_index(
        "ix_evaluation_runs_mode_created_id",
        "evaluation_runs",
        ["mode", sa.text("created_at DESC"), sa.text("id")],
    )


def downgrade() -> None:
    op.drop_index("ix_evaluation_runs_mode_created_id", table_name="evaluation_runs")
    op.drop_table("evaluation_runs")
