"""Start points and routes for planned workouts (#315).

``route_start``: a named place to start from. ``route``: one route made for a planned session,
with its GPX and measures. ``session_route``: which route a session has, and which it had before
the last change, for undo. The first two hold places and stay in this database. The downgrade
drops the tables and their rows.

Revision ID: 0115
Revises: 0114
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Safe to run again on a database that has the tables already."""
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "route_start" not in existing:
        op.create_table(
            "route_start",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("latitude", sa.Float(), nullable=False),
            sa.Column("longitude", sa.Float(), nullable=False),
            sa.Column("is_default", sa.Boolean(), nullable=False),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("removed_at", UTCDateTime()),
            sa.PrimaryKeyConstraint("id", name="pk_route_start"),
        )
    if "route" not in existing:
        op.create_table(
            "route",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("session_id", sa.String(), nullable=False),
            sa.Column("start_name", sa.String(), nullable=False),
            sa.Column("engine", sa.String(), nullable=False),
            sa.Column("gpx", sa.Text(), nullable=False),
            sa.Column("distance_m", sa.Integer(), nullable=False),
            sa.Column("ascent_m", sa.Integer(), nullable=False),
            sa.Column("surface_m", sa.JSON(), nullable=False),
            sa.Column("signals_at_m", sa.JSON(), nullable=False),
            sa.Column("repeated_share", sa.Float(), nullable=False),
            sa.Column("params", sa.JSON(), nullable=False),
            sa.Column("author", sa.String(), nullable=False),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_route"),
        )
    if "session_route" not in existing:
        op.create_table(
            "session_route",
            sa.Column("session_id", sa.String(), nullable=False),
            sa.Column("subject_id", sa.Integer(), nullable=False),
            sa.Column("route_id", sa.String()),
            sa.Column("before_id", sa.String()),
            sa.Column("changed_at", UTCDateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["route_id"], ["route.id"], name="fk_session_route_route_id_route"
            ),
            sa.ForeignKeyConstraint(
                ["before_id"], ["route.id"], name="fk_session_route_before_id_route"
            ),
            sa.PrimaryKeyConstraint("session_id", name="pk_session_route"),
        )


def downgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for name in ("session_route", "route", "route_start"):
        if name in existing:
            op.drop_table(name)
