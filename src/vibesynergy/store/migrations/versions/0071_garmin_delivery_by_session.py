"""Garmin delivery keyed by plan session (#232): ``icu_event_id`` becomes ``session_id``.

Delivery to Garmin read the plan through its intervals.icu copy, so a session whose copy
intervals.icu refused never reached the watch. It now reads the plan itself and remembers a
delivery by the plan session's id. Each existing row moves to its session through the
intervals.icu link (``plan_link``, target ``intervals``: remote id → session id); a
multisport row ``brick:<event>+<event>`` moves when every part does. So the next delivery
run sees the same workouts as already delivered: nothing goes to Garmin twice. A row that
cannot be mapped (its session left the plan) keeps its key; the delivery run takes such a
workout off Garmin when it is still ahead, as it did before.

Revision ID: 0071
Revises: 0070
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None

TABLE = "garmin_strength_delivery"
BRICK = "brick:"

log = logging.getLogger("vibesynergy.store.migrations")


def _rekey(bind, mapping: dict[str, str]) -> None:
    keys = [row[0] for row in bind.execute(sa.text(f"SELECT session_id FROM {TABLE}"))]
    taken = set(keys)
    moved = kept = 0
    for key in keys:
        if key.startswith(BRICK):
            parts = [mapping.get(part, "") for part in key[len(BRICK) :].split("+")]
            new = BRICK + "+".join(parts) if all(parts) else None
        else:
            new = mapping.get(key)
        if not new or new == key or new in taken:
            kept += 1
            continue
        bind.execute(
            sa.text(f"UPDATE {TABLE} SET session_id = :new WHERE session_id = :old"),
            {"new": new, "old": key},
        )
        taken.discard(key)
        taken.add(new)
        moved += 1
    if keys:
        log.info("Garmin delivery: %d rows moved to their plan session, %d kept", moved, kept)


def _links(bind, *, to_session: bool) -> dict[str, str]:
    rows = bind.execute(
        sa.text(
            "SELECT plan_link.session_id, plan_link.remote_id FROM plan_link "
            "JOIN plan_session ON plan_session.id = plan_link.session_id "
            "WHERE plan_link.target = 'intervals' AND plan_link.remote_id IS NOT NULL"
        )
    ).all()
    if to_session:
        return {str(remote): str(session) for session, remote in rows}
    return {str(session): str(remote) for session, remote in rows}


def upgrade() -> None:
    op.execute(f"ALTER TABLE {TABLE} RENAME COLUMN icu_event_id TO session_id")
    bind = op.get_bind()
    _rekey(bind, _links(bind, to_session=True))


def downgrade() -> None:
    bind = op.get_bind()
    _rekey(bind, _links(bind, to_session=False))
    op.execute(f"ALTER TABLE {TABLE} RENAME COLUMN session_id TO icu_event_id")
