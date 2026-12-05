"""Garmin put-backs count anew (#323).

Before #323 a Garmin calendar reply that left out every scheduled workout made VibeSynergy
see all its delivered workouts as removed: it put them all back and counted that as another
app changing the plan. Those put-backs were VibeSynergy's own doing, so they must not keep
the plan-conflict alert alive or count toward a hold.

The mirror's own reset does that, as when the athlete confirms under Waiting for you
(``plan_conflict.resume``): ``mirror_hold.reset_at`` for Garmin becomes the time of the
latest Garmin put-back and a hold is lifted. The count only takes put-backs after the reset,
so every earlier one is ignored; the rows stay as history and expire after 30 days. A
database without Garmin put-backs is left as it is, and so are intervals.icu and the
calendar.

Revision ID: 0080
Revises: 0079
"""

import sqlalchemy as sa
from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None

MIRROR = "garmin"
BY = "update #323"


def upgrade() -> None:
    conn = op.get_bind()
    latest = conn.execute(
        sa.text("SELECT max(at) FROM mirror_putback WHERE mirror = :mirror"), {"mirror": MIRROR}
    ).scalar()
    if latest is None:
        return
    found = conn.execute(
        sa.text("SELECT mirror FROM mirror_hold WHERE mirror = :mirror"), {"mirror": MIRROR}
    ).first()
    values = {"mirror": MIRROR, "now": latest, "by": BY}
    if found is None:
        conn.execute(
            sa.text(
                "INSERT INTO mirror_hold (mirror, held_at, reset_at, reset_by) "
                "VALUES (:mirror, NULL, :now, :by)"
            ),
            values,
        )
    else:
        conn.execute(
            sa.text(
                "UPDATE mirror_hold SET held_at = NULL, reset_at = :now, reset_by = :by "
                "WHERE mirror = :mirror"
            ),
            values,
        )


def downgrade() -> None:
    # The old count cannot come back, and it was wrong: nothing to undo.
    pass
