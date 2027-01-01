"""The distance at a gear's last service, for totals that count a session once (#1227).

``gear_service.counted_once``: this item's ``last_km`` is from a total in which a session that
was recorded twice counts once. Empty: from before that; ``query.gear_sessions.correct``
(after ``vibesynergy db upgrade``, or ``vibesynergy gear correct``) lowers it and keeps the old
value in ``last_km_before``. This migration only adds the two columns and changes no value.
The downgrade puts the old values back first.

Revision ID: 0120
Revises: 0119
"""

import sqlalchemy as sa
from alembic import op

revision = "0120"
down_revision = "0119"
branch_labels = None
depends_on = None

TABLE = "gear_service"


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    """Safe to run again on a database that has part of it already."""
    there = _columns()
    if "last_km_before" not in there:
        op.add_column(TABLE, sa.Column("last_km_before", sa.Float()))
    if "counted_once" not in there:
        op.add_column(TABLE, sa.Column("counted_once", sa.Boolean()))


def downgrade() -> None:
    there = _columns()
    if "last_km_before" in there:
        op.execute(
            "UPDATE gear_service SET last_km = last_km_before WHERE last_km_before IS NOT NULL"
        )
        op.drop_column(TABLE, "last_km_before")
    if "counted_once" in there:
        op.drop_column(TABLE, "counted_once")
