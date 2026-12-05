"""First-party analytics events.

Additive only: one new table; nothing existing is altered.

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "analytics_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("at", TS, nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("path", sa.String(300), nullable=False),
        sa.Column("visitor", sa.String(32), nullable=False),
        sa.Column("session", sa.String(32), nullable=False),
        sa.Column("referrer", sa.String(200), nullable=False),
        sa.Column("source", sa.String(60), nullable=False),
        sa.Column("device", sa.String(10), nullable=False),
        sa.Column("browser", sa.String(30), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("target", sa.String(300), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analytics_events")),
    )
    op.create_index("ix_analytics_events_day_kind", "analytics_events", ["day", "kind"])
    op.create_index("ix_analytics_events_visitor_at", "analytics_events", ["visitor", "at"])


def downgrade() -> None:
    op.drop_index("ix_analytics_events_visitor_at", table_name="analytics_events")
    op.drop_index("ix_analytics_events_day_kind", table_name="analytics_events")
    op.drop_table("analytics_events")
