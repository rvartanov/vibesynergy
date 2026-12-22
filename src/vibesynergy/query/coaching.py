"""Coaching load: one source, the session purpose.

An activity is a training you give (kind ``coaching``, kept out of your own load when you
choose) when its purpose is ``coached_by_me``: automatic from the title ("training geven",
``session_purpose.derive``) or chosen on the activity page. The former name rules and
coaching overrides were carried into purposes once (migration 0045) and are not read any
more. Plan workouts are recognised by the same title rule.
"""

from __future__ import annotations

from sqlalchemy import Engine, select, update

from vibesynergy import ai_view
from vibesynergy.query import session_purpose
from vibesynergy.store.schema import activity_unified, activity_unified_ai

COACHED = "coached_by_me"


def kind(purpose: str | None) -> str | None:
    """The activity kind for its effective purpose."""
    return "coaching" if purpose == COACHED else None


def is_coached_title(title: str | None, sport: str | None = None) -> bool:
    """A plan workout you give as a trainer (you run along easy)."""
    return session_purpose.derive(sport, title) == COACHED


def backfill(engine: Engine, *, dry_run: bool = False) -> dict[str, int]:
    """Recompute the kind from the stored purpose. Safe to repeat."""
    with ai_view.full_engine(engine).begin() as conn:
        found = _backfill(conn, activity_unified, dry_run)
        _backfill(conn, activity_unified_ai, dry_run)
    return found


def _backfill(conn, table, dry_run: bool) -> dict[str, int]:
    rows = conn.execute(select(table.c.group_id, table.c.purpose, table.c.kind)).all()
    changed = 0
    coaching = 0
    for group_id, purpose, old in rows:
        new = kind(purpose)
        coaching += new == "coaching"
        if new != old:
            changed += 1
            if not dry_run:
                conn.execute(update(table).where(table.c.group_id == group_id).values(kind=new))
    return {"scanned": len(rows), "changed": changed, "coaching": coaching}


def set_override(engine: Engine, activity_id: str, is_coaching: bool | None) -> dict[str, int]:
    """Older callers (MCP ``vibesynergy_activity_set_coaching``): coaching sets the purpose
    "coached by me", not coaching sets "training", null goes back to automatic."""
    from vibesynergy.query.views import resolve_activity

    group_id = resolve_activity(engine, activity_id)
    purpose = None if is_coaching is None else (COACHED if is_coaching else "training")
    session_purpose.set_override(engine, group_id, purpose, reason="coaching classification")
    return backfill(engine)
