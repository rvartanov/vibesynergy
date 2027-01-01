"""Which planned sessions are key workouts (#609).

The plan knows a session's role (``plan_preferences.is_key``: key1, key2, key3) only as the
season method derives it for the stored week (``plan_checks``); a stored session carries no
role of its own. This reads that once per plan state and gives the ids of the key sessions, so
every screen marks them from the same source. It informs only: a plan whose roles cannot be
read (no method, no settings) simply has no key sessions here.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select

from vibesynergy.query import plan_model, plan_preferences
from vibesynergy.store.schema import plan

log = logging.getLogger(__name__)

# The last answer per install, keyed by what it was read from, so a screen that asks on every
# load does not derive the roles again until the plan or its settings change.
_CACHE: dict[str, tuple[str, frozenset[str]]] = {}


def _state(engine: Any, data_dir: Any, plan_id: str) -> str:
    from vibesynergy.query import plan_builder

    # Every change to the plan's sessions makes a new plan version; ``updated_at`` moves only
    # when the plan itself is made or imported, so the version is what tells a change.
    with engine.connect() as conn:
        head = conn.execute(
            select(plan.c.current_version, plan.c.updated_at).where(plan.c.id == plan_id)
        ).first()
    version, updated = (head.current_version, head.updated_at) if head else (None, None)
    chosen = json.dumps(plan_builder.chosen_settings(data_dir), sort_keys=True, default=str)
    return f"{plan_id}|{version}|{updated}|{chosen}"


def of_season(season: dict[str, Any]) -> frozenset[str]:
    """The ids of a checked season's key sessions. A test counts as one: it is a hard day, and
    the weeks after it are made from its result."""
    return frozenset(
        str(s["id"])
        for week in season["weeks"]
        for s in week["sessions"]
        if plan_preferences.is_key(s) or s.get("role") == "test"
    )


def ids(engine: Any, data_dir: Any) -> frozenset[str]:
    """The ids of the current plan's planned sessions that are key sessions."""
    if data_dir is None:
        return frozenset()
    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        return frozenset()
    where = str(engine.url)
    try:
        state = _state(engine, data_dir, plan_id)
        cached = _CACHE.get(where)
        if cached is not None and cached[0] == state:
            return cached[1]
        from vibesynergy.query import plan_checks

        found = plan_checks.stored(engine, data_dir, plan_id=plan_id)
        keys = of_season(found.season)
    except Exception:
        log.warning("reading the key sessions failed", exc_info=True)
        return frozenset()
    _CACHE[where] = (state, keys)
    return keys


def mark(engine: Any, data_dir: Any, items: Any) -> None:
    """Set ``key`` on each plan row that is a key session (rows of ``plan.plan`` with a
    ``session_id``), in place, for the screens that read those rows."""
    if not any(i.get("session_id") for i in items):
        return
    keys = ids(engine, data_dir)
    for i in items:
        if i.get("session_id"):
            i["key"] = str(i["session_id"]) in keys
