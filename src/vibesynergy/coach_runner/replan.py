"""The replan trigger (#229): when the season plan should be revised.

Phase 1 only watches and logs. Phase 3 adds the replan task, which this check will then
queue; until then a change is written down and nothing runs.

What it watches, as a fingerprint like the advice inputs (``triggers``): values, not
``updated_at``, so a rewrite of the same data is no change, and no write path needs a hook
(the portal, the MCP, an approved proposal, an import).

- ``races``: every race and event that is not over: date, end date, priority, distance,
  sport, kind and whether it is deleted (one short hash per race, so the change names it);
- ``settings``: the plan builder settings the athlete stored (``prefs`` ``plan_builder``:
  hours, rest days, fixed sessions, method, rhythm, taper weeks and the rest), one hash per
  setting;
- ``injury``: the injuries (kind ``injury``) that started: a new one is a change; one
  that ends is not;
- ``missed_week``: last week (Monday to Sunday) had planned sessions and no activity at
  all. A newly missed week is a change; the week rolling out of view is not.

``check`` runs on every scheduler tick, next to the advice triggers (``schedule.due_runs``),
with a few small reads. The first check stores the fingerprint and reports nothing. A change
is logged, kept in the runner's state (``STATE_DOC``: the fingerprint, when it was checked and
the last change) and written to the audit log as ``replan.would_run`` with what changed.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from vibesynergy.core.timeutil import utc_now

log = logging.getLogger(__name__)

STATE_DOC = "replan_trigger"
ACTION = "replan.would_run"
KINDS = ("races", "settings", "injury", "missed_week")
# The race fields a revision depends on (#229); notes, links and the like are not.
RACE_FIELDS = ("date", "end_date", "priority", "distance_m", "sport", "kind")


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _races(rt, today: date) -> dict[str, str]:
    """One hash per race or event that is not over yet (a deleted one included)."""
    from vibesynergy.store.schema import race

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(race.c.id, race.c.deleted_at, *[race.c[k] for k in RACE_FIELDS]).where(
                func.coalesce(race.c.end_date, race.c.date) >= today
            )
        ).mappings()
        return {
            row["id"]: _digest([*(row[k] for k in RACE_FIELDS), row["deleted_at"] is not None])
            for row in rows
        }


def _settings(rt) -> dict[str, str]:
    """One hash per stored plan builder setting."""
    from vibesynergy.portal import prefs

    data_dir = getattr(getattr(rt, "settings", None), "data_dir", None)
    stored = prefs.load(data_dir).get("plan_builder") if data_dir is not None else None
    return {key: _digest(value) for key, value in (stored or {}).items()}


def _injuries(rt) -> list[str]:
    """The injuries that started (kind ``injury``), as ``id@onset``."""
    from vibesynergy.store.schema import injury

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(injury.c.id, injury.c.onset)
            .where(injury.c.kind == "injury")
            .order_by(injury.c.onset, injury.c.id)
        ).all()
    return [f"{ident}@{onset.isoformat()}" for ident, onset in rows]


def _missed_week(rt, today: date) -> str | None:
    """Last week's Monday when that week had planned sessions and no activity at all."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import activity_unified, plan_session

    own = plan_model.leading_plan(rt.engine)
    if own is None:
        return None
    monday = today - timedelta(days=today.weekday() + 7)
    sunday = monday + timedelta(days=6)
    with rt.engine.connect() as conn:
        planned = conn.scalar(
            select(func.count()).where(
                plan_session.c.plan_id == own,
                plan_session.c.status == "planned",
                plan_session.c.date.between(monday, sunday),
            )
        )
        done = conn.scalar(
            select(func.count()).where(activity_unified.c.local_date.between(monday, sunday))
        )
    return monday.isoformat() if planned and not done else None


def fingerprint(rt, today: date) -> dict[str, Any]:
    return {
        "races": _races(rt, today),
        "settings": _settings(rt),
        "injury": _injuries(rt),
        "missed_week": _missed_week(rt, today),
    }


def _keyed(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    out = {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "changed": sorted(k for k in set(before) & set(after) if before[k] != after[k]),
    }
    return {k: v for k, v in out.items() if v}


def changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """What changed that a revision would follow, per kind (empty: nothing)."""
    out: dict[str, Any] = {}
    races = _keyed(before.get("races") or {}, after["races"])
    # A race that is over leaves the fingerprint; that is no change to the plan ahead.
    races.pop("removed", None)
    if races:
        out["races"] = races
    settings = _keyed(before.get("settings") or {}, after["settings"])
    if settings:
        out["settings"] = settings
    started = sorted(set(after["injury"]) - set(before.get("injury") or []))
    if started:
        out["injury"] = {"started": started}
    missed = after["missed_week"]
    if missed is not None and missed != before.get("missed_week"):
        out["missed_week"] = {"monday": missed}
    return out


def check(rt, now: datetime | None = None) -> dict[str, Any] | None:
    """Compare the fingerprint with the stored one; log and record a change. Returns the
    changes (None when there were none, or on the first check). Never queues a run."""
    from vibesynergy.coach_runner import runner
    from vibesynergy.coach_runner import settings as runner_settings

    now = now or utc_now()
    today = now.astimezone(runner.zone(rt)).date()
    current = fingerprint(rt, today)
    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    stored = doc.get("fingerprint")
    found = changes(stored, current) if isinstance(stored, dict) else {}
    if stored == current:
        return None
    doc["fingerprint"] = current
    doc["checked_at"] = now.isoformat()
    if found:
        doc["last"] = {"at": now.isoformat(), "changes": found}
        log.info("replan would run (phase 1 logs only): %s", found)
        _audit(rt, now, found)
    store.set(STATE_DOC, doc)
    return found or None


def _audit(rt, now: datetime, found: dict[str, Any]) -> None:
    from vibesynergy.store.schema import audit_log

    with rt.engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="coach_runner",
                action=ACTION,
                target="plan",
                outcome="logged",
                detail={"changes": found, "kinds": sorted(found), "queued": False},
            )
        )


def state(rt) -> dict[str, Any]:
    """The stored fingerprint, when it was last checked and the last change."""
    from vibesynergy.coach_runner import settings as runner_settings

    return dict(runner_settings.store(rt).get(STATE_DOC) or {})
