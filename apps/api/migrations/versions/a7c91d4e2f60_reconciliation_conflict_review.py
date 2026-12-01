"""Persist versioned reconciliation conflicts and append-only human review.

Revision ID: a7c91d4e2f60
Revises: f4d2a6b9c310
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7c91d4e2f60"
down_revision: str | Sequence[str] | None = "f4d2a6b9c310"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reconciliation_conflicts",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.CheckConstraint("id ~ '^[0-9a-f]{64}$'", name="id_format"),
        sa.CheckConstraint("status IN ('open', 'resolved')", name="status_valid"),
        sa.ForeignKeyConstraint(
            ["issue_id", "tender_id"], ["review_issues.id", "review_issues.tender_id"]
        ),
        sa.UniqueConstraint("id", "tender_id", name="uq_reconciliation_conflicts_owner"),
    )
    op.create_index(
        "ix_reconciliation_conflicts_tender_status",
        "reconciliation_conflicts",
        ["tender_id", "status"],
    )
    op.create_table(
        "reconciliation_conflict_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("conflict_id", sa.String(length=64), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("selected_input_id", sa.Uuid(), nullable=True),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("conflict_id ~ '^[0-9a-f]{64}$'", name="conflict_id_format"),
        sa.CheckConstraint("action IN ('accept', 'reject', 'defer')", name="action_valid"),
        sa.ForeignKeyConstraint(
            ["conflict_id", "tender_id"],
            ["reconciliation_conflicts.id", "reconciliation_conflicts.tender_id"],
        ),
    )
    op.create_index(
        "uq_reconciliation_conflict_terminal_decision",
        "reconciliation_conflict_decisions",
        ["conflict_id"],
        unique=True,
        postgresql_where=sa.text("action IN ('accept', 'reject')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_reconciliation_conflict_terminal_decision",
        table_name="reconciliation_conflict_decisions",
    )
    op.drop_table("reconciliation_conflict_decisions")
    op.drop_index(
        "ix_reconciliation_conflicts_tender_status", table_name="reconciliation_conflicts"
    )
    op.drop_table("reconciliation_conflicts")
