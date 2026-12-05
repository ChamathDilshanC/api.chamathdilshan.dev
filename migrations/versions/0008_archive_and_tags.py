"""Project archive flag and article tags.

@file 0008_archive_and_tags.py
@description Additive only: projects can be archived and articles can be tagged.
Existing rows become "not archived" with no tags; nothing is altered or removed.

Revision ID: 0008
Revises: 0007

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "posts",
        sa.Column("tags", JSON, nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("posts", "tags")
    op.drop_column("projects", "archived")
