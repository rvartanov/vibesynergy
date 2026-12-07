"""intervals.icu put-backs of VibeSynergy's own writes no longer count (#427).

Before #427 an event that is not a race but has a sport was copied as a ``NOTE`` with a
``type``. intervals.icu does not keep ``type`` on a note, so every mirror run saw the copy
differ, wrote it again and counted that as another app changing the plan. A few runs later
the intervals.icu mirror was held and the athlete was told to switch another app off.

Such a put-back is recognised by the copy itself: its recorded ``changed_at`` is the very
version VibeSynergy's own last write left (``plan_link.remote_version``, to the second). A
real outside change is newer than VibeSynergy's write before it, and the put-back that
follows moves the copy to a newer version again, so it never matches. Those put-backs are
removed. A hold is lifted when the put-backs left no longer make a fight (the default
thresholds of ``plan_conflict``); the alert then resolves through the usual check. A
database without such put-backs is left as it is, and so are Garmin and the calendar.

Revision ID: 0096
Revises: 0095
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None

MIRROR = "intervals"
# ``plan_conflict.REPEATS``, ``HOURS`` and ``STOP_AFTER`` as of this revision.
REPEATS = 2
WINDOW = timedelta(hours=3)
STOP_AFTER = 3


def _moment(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        found = value
    else:
        try:
            found = datetime.fromisoformat(str(value).strip())
        except ValueError:
            return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _second(value: Any) -> str | None:
    found = _moment(value)
    return found.astimezone(UTC).isoformat(timespec="seconds") if found else None


def _is_fight(rows: list[dict[str, Any]]) -> bool:
    """The latest chain of put-back runs makes a hold (``plan_conflict._streak`` and
    ``_is_fight`` with the default thresholds)."""
    runs: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        runs.setdefault(str(row["run"]), []).append(row)
    ordered = sorted(runs.values(), key=lambda items: max(r["at"] for r in items), reverse=True)
    chain: list[list[dict[str, Any]]] = []
    for items in ordered:
        if chain and min(r["at"] for r in chain[-1]) - max(r["at"] for r in items) > WINDOW:
            break
        chain.append(items)
    if len(chain) < STOP_AFTER:
        return False
    counts: dict[str, int] = {}
    for items in chain:
        for key in {r["item"] for r in items} | {f"w:{r['writer']}" for r in items if r["writer"]}:
            counts[key] = counts.get(key, 0) + 1
    return any(n >= REPEATS for n in counts.values())


def upgrade() -> None:
    conn = op.get_bind()
    written = {
        r.session_id: _second(r.remote_version)
        for r in conn.execute(
            sa.text(
                "SELECT session_id, remote_version FROM plan_link "
                "WHERE target = :mirror AND remote_version IS NOT NULL"
            ),
            {"mirror": MIRROR},
        )
    }
    own = [
        r.id
        for r in conn.execute(
            sa.text(
                "SELECT id, item, changed_at FROM mirror_putback "
                "WHERE mirror = :mirror AND changed_at IS NOT NULL"
            ),
            {"mirror": MIRROR},
        )
        if written.get(r.item) and _second(r.changed_at) == written[r.item]
    ]
    if not own:
        return
    conn.execute(
        sa.text("DELETE FROM mirror_putback WHERE id IN :ids").bindparams(
            sa.bindparam("ids", expanding=True)
        ),
        {"ids": own},
    )
    hold = conn.execute(
        sa.text("SELECT held_at, reset_at FROM mirror_hold WHERE mirror = :mirror"),
        {"mirror": MIRROR},
    ).first()
    if hold is None or hold.held_at is None:
        return
    reset = _moment(hold.reset_at)
    left = []
    for r in conn.execute(
        sa.text("SELECT item, run, at, writer FROM mirror_putback WHERE mirror = :mirror"),
        {"mirror": MIRROR},
    ):
        at = _moment(r.at)
        if at is not None and (reset is None or at > reset):
            left.append({"item": r.item, "run": r.run, "at": at, "writer": r.writer})
    if not _is_fight(left):
        conn.execute(
            sa.text("UPDATE mirror_hold SET held_at = NULL WHERE mirror = :mirror"),
            {"mirror": MIRROR},
        )


def downgrade() -> None:
    # The removed put-backs were VibeSynergy's own writes: nothing to undo.
    pass
