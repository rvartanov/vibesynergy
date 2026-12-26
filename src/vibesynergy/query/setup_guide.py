"""The "Get started" guide: which of the four setup steps are done.

Read from what is already there, nothing of its own is stored: a connected source, a
threshold your zones come from, a coach (an AI app with access, or the API coach on), and a
goal (a race or a plan, also one that is over: the guide does not come back after it).
Whether the athlete put the guide away is a portal preference (``setup_guide_dismissed``).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from vibesynergy.query import thresholds
from vibesynergy.store.schema import calendar_item, plan_session

# Not a step done: the demo data, files you import, and the calendars and the plan, which
# bring no training or health data of your own.
NOT_A_DATA_SOURCE = frozenset({"demo", "files", "caldav", "intervals_icu"})


def state(rt) -> dict[str, Any]:
    steps = {"source": _source(rt), "zones": _zones(rt), "coach": coach_configured(rt)}
    steps["goal"] = _goal(rt)
    # Only the demo data in: the guide says why connecting a source is still to do (#38).
    demo = "demo" in rt.registry.enabled_ids()
    return {"steps": steps, "complete": all(steps.values()), "demo": demo}


def _source(rt) -> bool:
    return any(sid not in NOT_A_DATA_SOURCE for sid in rt.registry.enabled_ids())


def _zones(rt) -> bool:
    current = thresholds.current_values(rt.engine)
    return any(current.get(sport) for sport in thresholds.SPORTS)


def _goal(rt) -> bool:
    race = or_(calendar_item.c.kind.is_(None), calendar_item.c.kind == "race")
    with rt.engine.connect() as conn:
        return bool(
            conn.scalar(select(plan_session.c.id).limit(1))
            or conn.scalar(
                select(calendar_item.c.id)
                .where(race, calendar_item.c.deleted_at.is_(None))
                .limit(1)
            )
        )


def coach_configured(rt) -> bool:
    """An AI app may read and write as your coach, or the API coach is switched on."""
    from vibesynergy.api import oauth
    from vibesynergy.coach_runner import settings as runner_settings

    try:
        runner = runner_settings.load(rt)
        if runner.enabled and runner.api_key_set:
            return True
    except Exception:  # unreadable runner settings: the apps below still count
        pass
    if any(c["approved"] and not c["revoked"] for c in oauth.list_clients(rt.engine)):
        return True
    return any(not t["revoked"] for t in oauth.list_personal_access_tokens(rt.engine))
