"""Credentials: the certificates included in a credential.

@file 0014_credential_includes.py
@description Adds `credentials.includes`, the ordered list of certificates
earned on the way to a credential (e.g. the courses of the learning plan
behind an AWS Knowledge badge). Additive, with a server default of an empty
list, so the previous API release keeps working against the upgraded
database and every existing row reads as "includes nothing".

Revision ID: 0014
Revises: 0013

@author ChamathDilshanC
@created 2026-12-08
@lastModified 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "credentials",
        sa.Column("includes", JSON, nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("credentials", "includes")
