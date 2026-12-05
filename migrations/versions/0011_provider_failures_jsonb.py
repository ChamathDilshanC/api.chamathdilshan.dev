"""Store Studio provider failures as JSONB on PostgreSQL, like every other JSON column.

@file 0011_provider_failures_jsonb.py
@description Migration 0005 created project_studio_drafts.provider_failures as
plain `json`, while the model (and every other JSON column) uses `jsonb` on
PostgreSQL, so `alembic check` reported drift there. This converts the column in
place; values are kept as they are. SQLite has one JSON type, so nothing runs
there.

Revision ID: 0011
Revises: 0010

@author ChamathDilshanC
@created 2026-12-05
@lastModified 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _alter(kind: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    # The default is dropped and restored around the change, because the
    # existing default is typed for the old column type.
    op.execute("ALTER TABLE project_studio_drafts ALTER COLUMN provider_failures DROP DEFAULT")
    op.execute(
        "ALTER TABLE project_studio_drafts ALTER COLUMN provider_failures "
        f"TYPE {kind} USING provider_failures::{kind}"
    )
    op.execute(
        "ALTER TABLE project_studio_drafts ALTER COLUMN provider_failures SET DEFAULT '[]'"
    )


def upgrade() -> None:
    _alter("jsonb")


def downgrade() -> None:
    _alter("json")
