"""Routes without a planned session (#1000).

``own_route``: the name and sport of a route the athlete made for any day. The route itself stands
in ``route`` and ``session_route``, with this id in the place of a session's. It holds no places.
The downgrade drops the table; the routes in ``route`` then count as routes of a session that left
the plan.

Revision ID: 0117
Revises: 0116
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Safe to run again on a database that has the table already."""
    if "own_route" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "own_route",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("sport", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("removed_at", UTCDateTime()),
        sa.PrimaryKeyConstraint("id", name="pk_own_route"),
    )


def downgrade() -> None:
    if "own_route" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("own_route")
