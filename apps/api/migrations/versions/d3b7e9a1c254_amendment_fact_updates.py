"""Let amendment updates target an explicitly selected accepted fact row.

Revision ID: d3b7e9a1c254
Revises: c8d4f1a2b670
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d3b7e9a1c254"
down_revision: str | Sequence[str] | None = "c8d4f1a2b670"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Additive only: every existing row targets a requirement and satisfies the new checks.
    op.add_column("amendment_operations", sa.Column("accepted_fact_id", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        op.f("ck_amendment_operations_fact_target_is_update"),
        "amendment_operations",
        "accepted_fact_id IS NULL OR (kind = 'update' AND requirement_id IS NULL)",
    )
    op.create_unique_constraint(
        "uq_amendment_operations_fact_change_reference",
        "amendment_operations",
        ["id", "tender_id", "source_document_id", "accepted_fact_id", "kind"],
    )
    op.alter_column("change_records", "requirement_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("change_records", sa.Column("accepted_fact_id", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        op.f("ck_change_records_one_target"),
        "change_records",
        "(requirement_id IS NULL) <> (accepted_fact_id IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_change_records_fact_target_is_update"),
        "change_records",
        "accepted_fact_id IS NULL OR kind = 'update'",
    )
    # MATCH SIMPLE skips a key containing NULL, so the one-target check above is what keeps
    # either this binding or the requirement binding fully populated and enforced.
    op.create_foreign_key(
        "fk_change_records_fact_operation",
        "change_records",
        "amendment_operations",
        ["operation_id", "tender_id", "source_document_id", "accepted_fact_id", "kind"],
        ["id", "tender_id", "source_document_id", "accepted_fact_id", "kind"],
    )
    # The updated fact must exist in the snapshot the change starts from.
    op.create_foreign_key(
        "fk_change_records_from_state_fact",
        "change_records",
        "accepted_facts",
        ["accepted_fact_id", "from_state_id", "tender_id"],
        ["id", "state_id", "tender_id"],
    )
    op.create_index(
        "ix_change_records_tender_id_accepted_fact_id",
        "change_records",
        ["tender_id", "accepted_fact_id"],
    )


def downgrade() -> None:
    # Fact updates have no representation in the earlier schema; never drop them silently.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM change_records WHERE accepted_fact_id IS NOT NULL) "
        "OR EXISTS (SELECT 1 FROM amendment_operations WHERE accepted_fact_id IS NOT NULL) "
        # Recorded conflicts embed fact references the earlier contract cannot parse.
        "OR EXISTS (SELECT 1 FROM reconciliation_conflicts "
        "WHERE jsonb_path_exists(snapshot, 'strict $.**.target_fact_id')) THEN "
        "RAISE EXCEPTION 'accepted fact amendment updates exist; downgrade would discard them'; "
        "END IF; END $$"
    )
    op.drop_index("ix_change_records_tender_id_accepted_fact_id", table_name="change_records")
    op.drop_constraint("fk_change_records_from_state_fact", "change_records", type_="foreignkey")
    op.drop_constraint("fk_change_records_fact_operation", "change_records", type_="foreignkey")
    op.drop_constraint(
        op.f("ck_change_records_fact_target_is_update"), "change_records", type_="check"
    )
    op.drop_constraint(op.f("ck_change_records_one_target"), "change_records", type_="check")
    op.drop_column("change_records", "accepted_fact_id")
    op.alter_column("change_records", "requirement_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_constraint(
        "uq_amendment_operations_fact_change_reference", "amendment_operations", type_="unique"
    )
    op.drop_constraint(
        op.f("ck_amendment_operations_fact_target_is_update"), "amendment_operations", type_="check"
    )
    op.drop_column("amendment_operations", "accepted_fact_id")
