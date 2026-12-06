"""One skill per name, ignoring case.

@file 0012_unique_skill_names.py
@description Adds a unique index on lower(name) to skills, so "React" and
"react" can never both exist, even when two saves race past the API's own
check or a script writes directly. Additive: no row is changed. If duplicates
already exist the upgrade stops and names them, instead of deleting anything;
merge them in the admin, then run it again. The previous release keeps working
with the index (it only ever adds distinct names through the admin).

Revision ID: 0012
Revises: 0011

@author ChamathDilshanC
@created 2026-12-07
@lastModified 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "uq_skills_name_lower"


def upgrade() -> None:
    duplicates = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT lower(name) AS name, count(*) AS n FROM skills "
                "GROUP BY lower(name) HAVING count(*) > 1 ORDER BY 1"
            )
        )
        .all()
    )
    if duplicates:
        names = ", ".join(f"{row.name} (x{row.n})" for row in duplicates)
        raise RuntimeError(
            f"Skills with the same name exist: {names}. Merge or rename them, then upgrade again."
        )
    op.create_index(INDEX, "skills", [sa.text("lower(name)")], unique=True)


def downgrade() -> None:
    op.drop_index(INDEX, table_name="skills")
