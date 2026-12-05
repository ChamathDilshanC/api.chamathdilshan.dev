"""Rich text body for articles.

@file 0010_post_body.py
@description Additive only: one nullable column. Existing articles keep their
sections and are not changed, and the previous release ignores the column.

Revision ID: 0010
Revises: 0009

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("posts", sa.Column("body", JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("posts") as batch:
        batch.drop_column("body")
