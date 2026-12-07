"""Record verification execution order without assigning legacy chronology."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8d4f1a2b670"
down_revision: str | Sequence[str] | None = "ab91c7d4e620"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SEQUENCE verification_execution_record_sequence AS bigint")
    op.add_column(
        "verification_executions", sa.Column("record_sequence", sa.BigInteger(), nullable=True)
    )
    op.add_column(
        "verification_executions",
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "ALTER SEQUENCE verification_execution_record_sequence "
        "OWNED BY verification_executions.record_sequence"
    )
    op.alter_column(
        "verification_executions",
        "record_sequence",
        server_default=sa.text("nextval('verification_execution_record_sequence'::regclass)"),
    )
    op.alter_column(
        "verification_executions",
        "recorded_at",
        server_default=sa.text("clock_timestamp()"),
    )
    op.create_unique_constraint(
        "uq_verification_executions_record_sequence",
        "verification_executions",
        ["record_sequence"],
    )
    op.create_check_constraint(
        "verification_executions_recording_pair",
        "verification_executions",
        "(record_sequence IS NULL) = (recorded_at IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "verification_executions_recording_pair", "verification_executions", type_="check"
    )
    op.drop_constraint(
        "uq_verification_executions_record_sequence", "verification_executions", type_="unique"
    )
    op.execute("ALTER SEQUENCE verification_execution_record_sequence OWNED BY NONE")
    op.drop_column("verification_executions", "recorded_at")
    op.drop_column("verification_executions", "record_sequence")
    op.execute("DROP SEQUENCE verification_execution_record_sequence")
