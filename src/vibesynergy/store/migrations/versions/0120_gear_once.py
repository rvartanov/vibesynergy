"""The distance at a gear's last service, for totals that count a session once (#1227).

``gear_service.counted_at``: the ``updated_at`` of the item when its ``last_km`` was settled for
totals in which a session that was recorded twice counts once. Empty or another moment: written
by the version before this one, also when that one still runs during the upgrade;
``query.gear_sessions.correct`` (after ``vibesynergy db upgrade``, or ``vibesynergy gear
correct``) looks at it and keeps the old value in ``last_km_before``. This migration only adds
the two columns and changes no value. The downgrade puts the old values back first, except where
a later service was stored since; upgrading again changes only what is the old total.

Revision ID: 0120
Revises: 0119
"""

import sqlalchemy as sa
from alembic import op

from vibesynergy.store.types import UTCDateTime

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
    if "counted_at" not in there:
        op.add_column(TABLE, sa.Column("counted_at", UTCDateTime()))


def downgrade() -> None:
    there = _columns()
    if {"last_km_before", "counted_at"} <= there:
        op.execute(
            "UPDATE gear_service SET last_km = last_km_before "
            "WHERE last_km_before IS NOT NULL AND counted_at = updated_at"
        )
    for name in ("last_km_before", "counted_at"):
        if name in there:
            op.drop_column(TABLE, name)
