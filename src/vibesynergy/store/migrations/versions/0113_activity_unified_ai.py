"""The merged workout without Strava's copy, for the AI coach and MCP (``ai_view``).

``activity_unified_ai``: the same columns as ``activity_unified``, one row per workout that has
a copy from Strava's API and at least one other copy. Derived data: ``derive.unify`` rebuilds
it with ``activity_unified``; the first start after the update fills it. The downgrade drops it.

The first version of a workout's name in ``workout_text`` gets the source ``strava`` when the title
is Strava's; the text stays. The downgrade leaves that.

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


# A first version of a name (``seed``) carried the workout's main source also when the title
# was Strava's: its name is this text and no other copy has it.
STRAVA_SEEDS = """
    UPDATE workout_text SET source = 'strava'
    WHERE field = 'name' AND kind = 'seed' AND source <> 'strava' AND
    EXISTS (SELECT 1 FROM activity_link k
        JOIN activity_link l ON l.group_id = k.group_id
        JOIN activity a ON a.source = l.source AND a.source_id = l.source_id
        WHERE k.source = substr(workout_text.group_id, 1, instr(workout_text.group_id, ':') - 1)
          AND k.source_id = substr(workout_text.group_id, instr(workout_text.group_id, ':') + 1)
          AND a.source = 'strava' AND trim(a.name) = workout_text.text)
    AND NOT EXISTS (SELECT 1 FROM activity_link k
        JOIN activity_link l ON l.group_id = k.group_id
        JOIN activity a ON a.source = l.source AND a.source_id = l.source_id
        WHERE k.source = substr(workout_text.group_id, 1, instr(workout_text.group_id, ':') - 1)
          AND k.source_id = substr(workout_text.group_id, instr(workout_text.group_id, ':') + 1)
          AND a.source <> 'strava' AND trim(a.name) = workout_text.text)
"""


def _exists() -> bool:
    return sa.inspect(op.get_bind()).has_table(TABLE)


def upgrade() -> None:
    """Safe to run again on a database that has the table already."""
    op.execute(STRAVA_SEEDS)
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
