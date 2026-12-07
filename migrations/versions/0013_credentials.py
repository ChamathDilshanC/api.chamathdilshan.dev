"""Credentials: certificates and digital badges for /credentials.

@file 0013_credentials.py
@description Adds the `credentials` table: one row per certificate (LinkedIn
Learning, Coursera, …) or digital badge (AWS through Credly, …). Additive: no
existing table or row changes, so the previous API release keeps working
against the upgraded database.

Revision ID: 0013
Revises: 0012

@author ChamathDilshanC
@created 2026-12-08
@lastModified 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "credentials",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("issuer", sa.String(120), nullable=False),
        sa.Column("issuer_logo", sa.String(1000), nullable=True),
        sa.Column("image", sa.String(1000), nullable=True),
        sa.Column("issued_on", sa.String(7), nullable=False),
        sa.Column("expires_on", sa.String(7), nullable=True),
        sa.Column("credential_id", sa.String(120), nullable=False),
        sa.Column("credential_url", sa.String(500), nullable=True),
        sa.Column("skills", JSON, nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("published", sa.Boolean(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credentials")),
    )
    op.create_index(op.f("ix_credentials_issued_on"), "credentials", ["issued_on"])
    op.create_index(op.f("ix_credentials_published"), "credentials", ["published"])


def downgrade() -> None:
    op.drop_index(op.f("ix_credentials_published"), table_name="credentials")
    op.drop_index(op.f("ix_credentials_issued_on"), table_name="credentials")
    op.drop_table("credentials")
