"""Require JSON strings for tagged procurement value kinds.

Revision ID: c91a5c8e32df
Revises: bd1d65cb6f27
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c91a5c8e32df"
down_revision: str | Sequence[str] | None = "bd1d65cb6f27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _value_check(column: str, *, require_string_kind: bool = True) -> str:
    kind_type = f"AND jsonb_typeof({column}->'kind') = 'string' " if require_string_kind else ""
    return (
        f"jsonb_typeof({column}) = 'object' AND {column} ? 'kind' AND {column} ? 'value' "
        f"AND {column} - 'kind' - 'value' = '{{}}'::jsonb "
        f"{kind_type}"
        f"AND ({column}->>'kind', jsonb_typeof({column}->'value')) IN "
        "(('text', 'string'), ('date', 'string'), ('decimal', 'string'), ('boolean', 'boolean'))"
    )


def upgrade() -> None:
    # JSON null made the kind comparison unknown, which PostgreSQL CHECK accepts.
    for table, name, column in (
        ("extracted_facts", "value_shape_valid", "value"),
        ("accepted_facts", "value_shape_valid", "value"),
        ("requirement_revisions", "value_shape_valid", "value"),
        ("amendment_operations", "proposed_value_valid", "proposed_value"),
    ):
        op.drop_constraint(f"ck_{table}_{name}", table)
        op.create_check_constraint(
            op.f(f"ck_{table}_{name}"),
            table,
            _value_check(column)
            if column == "value"
            else f"{column} IS NULL OR ({_value_check(column)})",
        )

    op.drop_constraint("ck_change_records_values_valid", "change_records")
    op.create_check_constraint(
        op.f("ck_change_records_values_valid"),
        "change_records",
        f"(previous_value IS NULL OR ({_value_check('previous_value')})) AND "
        f"(new_value IS NULL OR ({_value_check('new_value')}))",
    )


def downgrade() -> None:
    # Restore the original weak checks so this revision remains reversible.
    for table, name, column in (
        ("extracted_facts", "value_shape_valid", "value"),
        ("accepted_facts", "value_shape_valid", "value"),
        ("requirement_revisions", "value_shape_valid", "value"),
        ("amendment_operations", "proposed_value_valid", "proposed_value"),
    ):
        op.drop_constraint(f"ck_{table}_{name}", table)
        weak_check = _value_check(column, require_string_kind=False)
        if column == "proposed_value":
            weak_check = f"{column} IS NULL OR ({weak_check})"
        op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, weak_check)

    op.drop_constraint("ck_change_records_values_valid", "change_records")
    weak_check = (
        f"(previous_value IS NULL OR "
        f"({_value_check('previous_value', require_string_kind=False)})) AND "
        f"(new_value IS NULL OR ({_value_check('new_value', require_string_kind=False)}))"
    )
    op.create_check_constraint(op.f("ck_change_records_values_valid"), "change_records", weak_check)
