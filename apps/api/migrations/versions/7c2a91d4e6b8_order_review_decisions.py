"""Order new review decisions for effective authorization.

Revision ID: 7c2a91d4e6b8
Revises: a7c91d4e2f60
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c2a91d4e6b8"
down_revision: str | Sequence[str] | None = "a7c91d4e2f60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "verification_review_decisions",
        sa.Column("decision_order", sa.Integer(), nullable=True),
    )
    op.execute(
        "UPDATE verification_review_decisions AS decisions "
        "SET decision_order = 1 "
        "WHERE (SELECT count(*) FROM verification_review_decisions AS history "
        "WHERE history.verification_execution_id = decisions.verification_execution_id) = 1"
    )
    op.create_unique_constraint(
        "uq_review_decision_execution_order",
        "verification_review_decisions",
        ["verification_execution_id", "decision_order"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_review_decision_execution_order", "verification_review_decisions", type_="unique"
    )
    op.drop_column("verification_review_decisions", "decision_order")
