"""The merged workout without Strava's copy, for the AI coach and MCP (``ai_view``).

``activity_unified_ai``: the same columns as ``activity_unified``, one row per workout that has
a copy from Strava's API and at least one other copy. Derived data: ``derive.unify`` rebuilds
it with ``activity_unified``; the first start after the update fills it. The downgrade drops it.

Revision ID: 0113
Revises: 0112
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None

TABLE = "activity_unified_ai"
_NUMBERS = (
    "elapsed_s",
    "moving_s",
    "distance_m",
    "ascent_m",
    "avg_hr",
    "max_hr",
    "avg_power",
    "norm_power",
    "avg_speed",
    "calories",
    "training_load",
)


def _exists() -> bool:
    return sa.inspect(op.get_bind()).has_table(TABLE)


def upgrade() -> None:
    """Safe to run again on a database that has the table already."""
    if _exists():
        return
    op.create_table(
        TABLE,
        sa.Column("group_id", sa.String(), primary_key=True),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("start_utc", UTCDateTime(), nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("tz_offset_s", sa.Integer()),
        sa.Column("sport", sa.String(), nullable=False),
        sa.Column("name", sa.String()),
        sa.Column("kind", sa.String()),
        sa.Column("purpose", sa.String()),
        *(sa.Column(name, sa.Float()) for name in _NUMBERS),
        sa.Column("stream_key", sa.String()),
        sa.Column("primary_source", sa.String(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_activity_unified_ai_local_date", TABLE, ["local_date"])


def downgrade() -> None:
    if _exists():
        op.drop_table(TABLE)
