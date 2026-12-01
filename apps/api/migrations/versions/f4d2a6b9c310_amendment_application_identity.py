"""Keep one change per operation and its exact human acceptance.

Revision ID: f4d2a6b9c310
Revises: e8a4c6d71b20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f4d2a6b9c310"
down_revision: str | Sequence[str] | None = "e8a4c6d71b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Historical duplicates need explicit reconciliation; never discard them in a migration.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM change_records "
        "GROUP BY tender_id, operation_id HAVING count(*) > 1) THEN "
        "RAISE EXCEPTION 'duplicate applied amendment operations require manual reconciliation'; "
        "END IF; END $$"
    )
    op.create_unique_constraint(
        "uq_change_records_tender_operation", "change_records", ["tender_id", "operation_id"]
    )
    op.create_table(
        "amendment_acceptances",
        sa.Column("operation_id", sa.Uuid(), primary_key=True),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("decision_version", sa.String(length=64), nullable=False),
        sa.Column("decision_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("verification_execution_id", sa.Uuid(), nullable=False),
        sa.Column("source_document_id", sa.Uuid(), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("operation_sha256", sa.String(length=64), nullable=False),
        sa.CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_format"),
        sa.CheckConstraint("operation_sha256 ~ '^[0-9a-f]{64}$'", name="operation_sha256_format"),
        sa.ForeignKeyConstraint(
            ["operation_id", "tender_id"],
            ["amendment_operations.id", "amendment_operations.tender_id"],
        ),
        sa.ForeignKeyConstraint(
            ["verification_execution_id", "tender_id", "source_document_id"],
            [
                "verification_executions.id",
                "verification_executions.tender_id",
                "verification_executions.source_document_id",
            ],
        ),
        sa.UniqueConstraint("tender_id", "decision_id", name="uq_amendment_acceptances_decision"),
    )


def downgrade() -> None:
    op.drop_table("amendment_acceptances")
    op.drop_constraint("uq_change_records_tender_operation", "change_records", type_="unique")
