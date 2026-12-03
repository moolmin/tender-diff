"""Store explicitly approved metadata on immutable requirement revisions.

Revision ID: 9f3a2b7c1d60
Revises: 7c2a91d4e6b8
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9f3a2b7c1d60"
down_revision: str | Sequence[str] | None = "7c2a91d4e6b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "requirement_revisions",
        sa.Column("approved_metadata", postgresql.JSONB(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    populated = op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM requirement_revisions "
            "WHERE approved_metadata IS NOT NULL)"
        )
    )
    if populated:
        raise RuntimeError("Cannot downgrade while approved requirement metadata exists")
    op.drop_column("requirement_revisions", "approved_metadata")
