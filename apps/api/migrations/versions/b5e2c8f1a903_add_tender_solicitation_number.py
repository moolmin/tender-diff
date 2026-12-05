"""Record the notice's solicitation number on tenders.

Revision ID: b5e2c8f1a903
Revises: 9f3a2b7c1d60
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5e2c8f1a903"
down_revision: str | Sequence[str] | None = "9f3a2b7c1d60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable and unconstrained: formats vary by portal, and existing tenders have no value.
    op.add_column("tenders", sa.Column("solicitation_number", sa.Text(), nullable=True))


def downgrade() -> None:
    populated = op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM tenders WHERE solicitation_number IS NOT NULL)")
    )
    if populated:
        raise RuntimeError("Cannot downgrade while tender solicitation numbers exist")
    op.drop_column("tenders", "solicitation_number")
