"""Repeating events and an attached workout (#424, part 1).

- ``race.repeat``: the repeat rule of an event (JSON, RFC 5545 shaped: ``freq``,
  ``interval``, ``byday``, ``until``, ``exdates``), or null for one that does not repeat.
- ``race.series_id`` and ``race.occurrence``: a date of a series changed on its own (its
  series and the date it replaces), or null.
- ``race.duration_min``: how long the event takes, in minutes, or null.
- ``race.session``: the workout that goes with the event (``sport`` and ``duration_min``
  until it is filled in), or null.

Existing rows keep every value; none of them repeats.

Revision ID: 0097
Revises: 0095
"""

import sqlalchemy as sa
from alembic import op

revision = "0097"
down_revision = "0095"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("race") as batch:
        batch.add_column(sa.Column("repeat", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("series_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("occurrence", sa.Date(), nullable=True))
        batch.add_column(sa.Column("duration_min", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("session", sa.JSON(), nullable=True))
        batch.create_index("ix_race_series_id", ["series_id"])


def downgrade() -> None:
    with op.batch_alter_table("race") as batch:
        batch.drop_index("ix_race_series_id")
        batch.drop_column("session")
        batch.drop_column("duration_min")
        batch.drop_column("occurrence")
        batch.drop_column("series_id")
        batch.drop_column("repeat")
