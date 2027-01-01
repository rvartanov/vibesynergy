"""One calendar-item model (#424 phase d2): every item of the calendar in one shape.

An item is the calendar part (when and what: its kind, title, date, time, sport and origin)
and, optionally, its workout part (the content that goes to the watch). The items are:

- the ``calendar_item`` rows (races and every other event, one row per date of a repeating
  one), each with its workout when it links a planned session (``workout_id``, or for a date
  of a series without a row of its own the series' ``links["workouts"]``);
- a fixed moment (a club training) the plan made a session of, with that session as its
  workout (``race_events.session_states``; nothing is stored for it);
- every planned session of the plan VibeSynergy leads (status ``planned``) that no item
  points to, as an item with origin ``plan``, kind ``workout``, id ``plan:<session id>`` and
  its session as the workout part.

So a planned session that an item links appears once, as that item's workout. The plan's
sessions stay in ``plan_session`` with their versions, revisions and delivery: a change of
the date of a plan item goes through ``plan_model`` (``move_session``, ``skip_session``),
never through this module, which only reads.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.i18n import Refusal
from vibesynergy.query import (
    event_gone,
    item_sports,
    key_sessions,
    plan_model,
    race_events,
    race_series,
    races,
    workout_method,
    workout_model,
)
from vibesynergy.query.plan import family
from vibesynergy.store.schema import calendar_item, plan, plan_session, plan_week

PLAN_PREFIX = "plan:"
MAX_DAYS = 366  # a reader asks for a window; a year at most


def plan_item_id(session_id: str) -> str:
    """The item id of a planned session that no item points to."""
    return f"{PLAN_PREFIX}{session_id}"


def session_of(ident: str) -> str | None:
    """The planned session's id of a plan item id (``plan:<session id>``), else None."""
    if ident and ident.startswith(PLAN_PREFIX) and len(ident) > len(PLAN_PREFIX):
        return ident[len(PLAN_PREFIX) :]
    return None


def item_sport(plan_sport: str | None) -> str:
    """The item sport of a planned session's sport ("Run" is ``run``)."""
    return item_sports.of_plan(plan_sport)


def _rows(conn: Any) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            select(calendar_item)
            .where(calendar_item.c.deleted_at.is_(None))
            .order_by(calendar_item.c.date, calendar_item.c.id)
        ).mappings()
    ]


def linked_sessions(rows: list[dict[str, Any]]) -> set[str]:
    """Every planned session an item points to: a row's ``workout_id`` and the workouts a
    series keeps for its dates (``links["workouts"]``). Deleted rows point to nothing."""
    found: set[str] = set()
    for r in rows:
        if r.get("deleted_at") is not None:
            continue
        if r.get("workout_id"):
            found.add(str(r["workout_id"]))
        found.update(str(s) for s in race_series.workouts(r).values() if s)
    return found


def _sessions(
    conn: Any, plan_id: str, *, start: date | None = None, end: date | None = None, ids=None
) -> list[dict[str, Any]]:
    where = [plan_session.c.plan_id == plan_id, plan_session.c.status == "planned"]
    if start is not None and end is not None:
        where.append(plan_session.c.date.between(start, end))
    if ids is not None:
        where.append(plan_session.c.id.in_(sorted(ids)))
    return [
        dict(r)
        for r in conn.execute(
            select(plan_session).where(*where).order_by(plan_session.c.date, plan_session.c.id)
        ).mappings()
    ]


def _weeks(conn: Any, plan_id: str) -> list[tuple[date, int]]:
    """The plan's weeks as (Monday, number). Without stored weeks, the week of the plan's
    start is week 1 (as ``plan_model`` counts a week it adds)."""
    found = [
        (r.monday, r.n)
        for r in conn.execute(
            select(plan_week.c.monday, plan_week.c.n).where(plan_week.c.plan_id == plan_id)
        )
    ]
    if found:
        return found
    start = conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
    return [(start - timedelta(days=start.weekday()), 1)] if start else []


def _week_of(weeks: list[tuple[date, int]], day: date) -> int | None:
    """The plan's week number of ``day``, counted on from the nearest known week."""
    if not weeks:
        return None
    monday = day - timedelta(days=day.weekday())
    known, n = min(weeks, key=lambda w: abs((w[0] - monday).days))
    number = n + (monday - known).days // 7
    return number if number >= 1 else None


def _workout(s: dict[str, Any], keys: frozenset[str] = frozenset()) -> dict[str, Any]:
    """A planned session as the workout part of an item; ``key`` when it is a key session
    (#609)."""
    seconds, metres = s.get("duration_s"), s.get("distance_m")
    if seconds is None and metres is None:
        seconds, metres = workout_model.planned_totals(
            (s.get("workout") or {}).get("steps") or [], swim=family(s.get("sport")) == "swim"
        )
    return {
        "state": "filled",
        "session_id": str(s["id"]),
        "name": s.get("name"),
        "sport": item_sport(s.get("sport")),
        "plan_sport": s.get("sport"),
        "duration_s": seconds,
        "distance_m": metres,
        "description": plan_model.session_text(s),
        "key": str(s["id"]) in keys,
    }


def _plan_item(
    s: dict[str, Any],
    weeks: list[tuple[date, int]],
    today: date,
    keys: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    workout = _workout(s, keys)
    seconds = workout["duration_s"]
    return {
        "id": plan_item_id(str(s["id"])),
        "kind": "workout",
        "origin": "plan",
        "title": s.get("name") or "",
        "date": s["date"].isoformat(),
        "end_date": None,
        "start_time": None,
        "duration_min": round(seconds / 60) if seconds else None,
        "sport": workout["sport"],
        "plan_week": _week_of(weeks, s["date"]),
        "series_id": None,
        "runsynergy": None,
        # What a plan item allows here: its date moves and it is skipped through the plan
        # (a past day is history); repeat, race fields and a kind switch it has not.
        "can": {"move": s["date"] >= today, "skip": s["date"] >= today, "delete": False},
        "workout": workout,
    }


def can_skip(state: dict[str, Any] | None, day: date, today: date) -> bool:
    """Whether an event's workout is skipped as a session of the plan is: the one the plan made
    of a fixed moment, today or later. A workout of its own is removed from the event."""
    return bool(state and state.get("moment")) and day >= today


def _row_item(
    r: dict[str, Any],
    states: dict[str, Any],
    sessions: dict[str, dict[str, Any]],
    today: date,
    keys: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    shown = race_events.public(r)
    state = states.get(str(r["id"]))
    workout: dict[str, Any] | None = None
    if state is not None:
        workout = {"state": state["state"], "sport": state.get("sport")}
        if state.get("duration_min"):
            workout["duration_s"] = float(state["duration_min"]) * 60
        found = sessions.get(str(state.get("session_id") or ""))
        if found is not None:
            workout.update({k: v for k, v in _workout(found, keys).items() if k != "sport"})
    source = bool(shown.get("runsynergy"))
    return {
        "id": shown["id"],
        "kind": shown["kind"],
        "origin": shown["origin"],
        "title": shown["name"],
        "date": shown["date"],
        "end_date": shown["end_date"],
        "start_time": shown["start_time"],
        "duration_min": shown["duration_min"],
        "sport": shown["sport"],
        "priority": shown["priority"],
        "location": shown["location"],
        "series_id": shown.get("series_id"),
        "repeat": shown["repeat"] or shown.get("series_repeat"),
        "runsynergy": shown["runsynergy"],
        "can": {
            "move": not source,
            "skip": can_skip(state, r["date"], today),
            "delete": not source,
        },
        "workout": workout,
    }


def items(
    engine: Engine, start: date, end: date, today: date, data_dir: Any = None
) -> list[dict[str, Any]]:
    """Every calendar item that touches ``start`` to ``end``, in one shape, by date: the
    rows of ``calendar_item`` and the planned sessions no item points to (see the module).
    Each has ``id``, ``kind``, ``origin`` (plan, own, runsynergy or coach), ``title``,
    ``date``, ``end_date``, ``start_time``, ``duration_min``, ``sport``, ``can`` (what may
    change here: ``move``, ``skip``, ``delete``) and ``workout`` (None, or its ``state``
    ``empty`` or ``filled``; a filled one with ``session_id``, ``name``, ``duration_s``,
    ``distance_m``, ``description`` and ``key``, true for a key session, #609; ``key`` is read
    when ``data_dir`` is given). A plan item also has ``plan_week``."""
    if end < start:
        raise ValueError("end before start")
    workout_method.use_athlete_css(engine)  # a stored-less swim is sized at the athlete's CSS
    if (end - start).days + 1 > MAX_DAYS:
        raise Refusal("Choose at most {n} days.", n=MAX_DAYS)
    plan_id = plan_model.leading_plan(engine)
    with engine.connect() as conn:
        rows = _rows(conn)
        linked = linked_sessions(rows)
        weeks = _weeks(conn, plan_id) if plan_id else []
        own = _sessions(conn, plan_id, start=start, end=end) if plan_id else []
    expanded = [
        r
        for r in race_series.expand(rows, start, end, today)
        if (r.get("end_date") or r["date"]) >= start and r["date"] <= end
    ]
    states = race_events.session_states(
        engine, [r for r in expanded if (r.get("kind") or races.RACE) != races.RACE]
    )
    linked |= {str(s["session_id"]) for s in states.values() if s.get("session_id")}
    with engine.connect() as conn:
        filled = _sessions(conn, plan_id, ids=linked) if plan_id and linked else []
    by_id = {str(s["id"]): s for s in filled}
    keys = key_sessions.ids(engine, data_dir)
    out = [_row_item(r, states, by_id, today, keys) for r in expanded]
    out += [_plan_item(s, weeks, today, keys) for s in own if str(s["id"]) not in linked]
    return sorted(out, key=lambda i: (i["date"], i.get("start_time") or "", i["id"]))


def item(engine: Engine, ident: str, today: date, data_dir: Any = None) -> dict[str, Any] | None:
    """One item by its id: ``plan:<session id>`` for a planned session no item points to
    (None when it is no longer planned, or an item links it: then that item is the one to
    open), else a race or event (one date of a repeating one as ``<series>@<date>``)."""
    workout_method.use_athlete_css(engine)
    session_id = session_of(ident)
    if session_id is None:
        found = race_events.get(engine, ident)
        if found is None or found.get("deleted_at") is not None:
            return None
        day = found["date"]
        hits = [i for i in items(engine, day, day, today, data_dir) if i["id"] == ident]
        return hits[0] if hits else _row_item(found, {}, {}, today)
    plan_id = plan_model.leading_plan(engine)
    if plan_id is None:
        return None
    with engine.connect() as conn:
        found_sessions = _sessions(conn, plan_id, ids={session_id})
        if not found_sessions or session_id in linked_sessions(_rows(conn)):
            return None
        if _moment_of(engine, found_sessions[0]) is not None:
            return None
        weeks = _weeks(conn, plan_id)
    return _plan_item(found_sessions[0], weeks, today, key_sessions.ids(engine, data_dir))


def _moment_of(engine: Engine, s: dict[str, Any]) -> str | None:
    """The id of the fixed moment (one date of an event) that planned session ``s`` is the
    workout of, or None: then it is an item of its own."""
    ident = event_gone.moment_of(s.get("workout"))
    row = race_events.get(engine, ident) if ident else None
    if row is None or row.get("deleted_at") is not None:
        return None
    state = race_events.session_states(engine, [row]).get(str(row["id"])) or {}
    return ident if str(state.get("session_id") or "") == str(s["id"]) else None


def owner_of(engine: Engine, session_id: str) -> str | None:
    """The id of the item that points to planned session ``session_id`` (one date of a
    series as ``<series>@<date>``), or None when no item does."""
    with engine.connect() as conn:
        rows = _rows(conn)
    for r in rows:
        if str(r.get("workout_id") or "") == session_id:
            return str(r["id"])
        for day, linked in race_series.workouts(r).items():
            if str(linked) == session_id:
                return race_series.occurrence_id(str(r["id"]), date.fromisoformat(day))
    plan_id = plan_model.leading_plan(engine)
    if plan_id is None:
        return None
    with engine.connect() as conn:
        found = _sessions(conn, plan_id, ids={session_id})
    return _moment_of(engine, found[0]) if found else None
