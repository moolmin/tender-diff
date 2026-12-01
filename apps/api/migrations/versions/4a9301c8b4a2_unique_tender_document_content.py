"""Enforce one logical source document per tender and content hash.

Revision ID: 4a9301c8b4a2
Revises: c91a5c8e32df
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4a9301c8b4a2"
down_revision: str | Sequence[str] | None = "c91a5c8e32df"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    duplicate = (
        op.get_bind()
        .execute(
            sa.text(
                """
            SELECT tender_id, content_sha256, count(*) AS document_count
            FROM source_documents
            GROUP BY tender_id, content_sha256
            HAVING count(*) > 1
            ORDER BY tender_id, content_sha256
            LIMIT 1
            """
            )
        )
        .first()
    )
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce source-document content identity: existing duplicates for "
            f"tender {duplicate.tender_id}, SHA-256 {duplicate.content_sha256} "
            f"({duplicate.document_count} rows); resolve them explicitly before migrating"
        )
    op.create_unique_constraint(
        "uq_source_documents_tender_content_sha256",
        "source_documents",
        ["tender_id", "content_sha256"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_source_documents_tender_content_sha256", "source_documents", type_="unique"
    )
