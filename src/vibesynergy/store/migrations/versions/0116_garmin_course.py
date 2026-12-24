"""The courses VibeSynergy put on Garmin (#988).

``garmin_course``: which course on Garmin holds the route of a planned session, one per session,
so that only our own courses are ever replaced or deleted. It holds no places. The downgrade
drops the table: courses that are on Garmin then stay there until the athlete deletes them.

Revision ID: 0116
Revises: 0115
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0116"
down_revision = "0115"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Safe to run again on a database that has the table already."""
    if "garmin_course" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "garmin_course",
        sa.Column("course_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("route_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("queued_at", UTCDateTime()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("course_id", name="pk_garmin_course"),
    )
    op.create_index("ix_garmin_course_session_id", "garmin_course", ["session_id"])


def downgrade() -> None:
    if "garmin_course" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("garmin_course")
