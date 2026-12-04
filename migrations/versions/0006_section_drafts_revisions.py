"""Section drafts and revision history.

Additive only: two new tables; nothing existing is altered.

Revision ID: 0006
Revises: 0005_ai_provider_metadata
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0006"
down_revision: str | None = "0005_ai_provider_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "section_drafts",
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("data", JSON, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_section_drafts")),
    )
    op.create_table(
        "section_revisions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("data", JSON, nullable=False),
        sa.Column("actor", sa.String(320), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_section_revisions")),
    )
    op.create_index(op.f("ix_section_revisions_key"), "section_revisions", ["key"])


def downgrade() -> None:
    op.drop_index(op.f("ix_section_revisions_key"), table_name="section_revisions")
    op.drop_table("section_revisions")
    op.drop_table("section_drafts")
