"""One-off: really delete coach feed entry 779 (#80).

The athlete decided on 2026-11-17 that this one entry, an app-development note an AI coach
wrote into the coach feed by mistake, is removed, not retracted. It is a one-time exception
to the rule that the coach decision log is never changed; from now on retraction (an
appended row) is the only way.

The live database is never written by hand, so the deletion is this data migration. It
deletes exactly one row, and only if every condition holds: ``id = 779``, ``at`` starts with
``2026-11-17``, ``entry_type = 'note'`` and ``text`` starts with ``Voor de bouwsessie
(17-11)`` (the exact opening of the entry). Any other row, and a 779 that differs in any
condition (or has a forecast attached), is left alone. It logs what it removed (the id, the
day, the type and the length, not the text). A database without that row (a fresh install)
does nothing. The downgrade does nothing: the row is not restored.

Revision ID: 0088
Revises: 0085
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "0088"
down_revision = "0085"
branch_labels = None
depends_on = None

log = logging.getLogger("vibesynergy.store.migrations")

ENTRY_ID = 779
DAY = "2026-11-17"
ENTRY_TYPE = "note"
TEXT_START = "Voor de bouwsessie (17-11)"


def upgrade() -> None:
    bind = op.get_bind()
    matching = (
        "id = :id AND substr(at, 1, 10) = :day AND entry_type = :type "
        "AND substr(text, 1, :n) = :start"
    )
    params = {
        "id": ENTRY_ID,
        "day": DAY,
        "type": ENTRY_TYPE,
        "n": len(TEXT_START),
        "start": TEXT_START,
    }
    found = bind.execute(
        sa.text(
            "SELECT id, substr(at, 1, 10), entry_type, length(text) "
            f"FROM coach_decision_log WHERE {matching}"
        ),
        params,
    ).all()
    if len(found) != 1:
        log.info("Coach entry %d: no row matches every condition, nothing deleted", ENTRY_ID)
        return
    attached = bind.execute(
        sa.text("SELECT count(*) FROM coach_prediction WHERE entry_id = :id"), {"id": ENTRY_ID}
    ).scalar()
    if attached:
        log.warning("Coach entry %d has forecasts attached, nothing deleted", ENTRY_ID)
        return
    bind.execute(sa.text(f"DELETE FROM coach_decision_log WHERE {matching}"), params)
    log.info(
        "Coach entry %d deleted (one-off, #80): day %s, type %s, %d characters",
        found[0][0],
        found[0][1],
        found[0][2],
        found[0][3],
    )


def downgrade() -> None:
    """The deleted entry is not restored."""
