"""A plan session tied to a calendar event leaves the plan when the event is gone (#751).

The maintainer's rule: when a workout is no longer an event in the calendar, it leaves the
plan. A planned session is tied to an event in two ways:

* a **fixed moment** (a weekly class, a group training, a training he gives) the plan
  builder placed: the session carries the moment's key, ``event:<event id>`` (an occurrence
  id for a date of a repeating event), in its template stamp (``plan_week_hours.moment_key``);
* a **workout** of an event: the event links the planned session (``calendar_item.workout_id``
  or, for a date of a series, ``links["workouts"]``; ``race_events.link_workout``), as the
  RunSynergy sync and ``race_events.make_workout`` write it.

An event is gone when its row is deleted, when its series ended before the date (``until``), or
when the date was skipped (``exdates``, one cancelled occurrence). ``sync`` takes the
**future** planned sessions of gone events out of the plan as one plan revision (cause
``event``, with undo and room for a comment, no approval step), from tomorrow on: a revision
never changes today or the past, so past sessions stay as history. The hours of the weeks they
were in (and the weekly targets of their sport) go down with them, and the revision marks those
weeks' notes as outdated (``week_note_stale``, #733). The copies on Garmin, intervals.icu and
in the agenda follow the normal removal path: the session is skipped, so the mirror removes its
copy.

When the event comes back, the next sync (or builder run) adds its session again. A revision
the athlete undid is not made again for the same sessions: his undo stands until the event
changes. Read-only parts (``gone``) never write; nothing here sends anything anywhere.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import plan_model, plan_revision, race_series
from vibesynergy.store.schema import calendar_item, plan_session, plan_target, plan_week
from vibesynergy.store.schema import plan_revision as revision_table

log = logging.getLogger(__name__)

AUTHOR = "event_sync"
MOMENT_PREFIX = "event:"
AWAY_REACH = 31  # days around an event in which its moved workout is looked for
REASON = "{count} planned session(s) removed: their event is no longer in the calendar"
CAUSE_TEXT = "Event gone: {names}"
NO_COUNT_SPORTS = ("mobility", "core")


def _rows(engine: Engine) -> dict[str, dict[str, Any]]:
    """Every calendar item, deleted ones too, by id."""
    with engine.connect() as conn:
        return {str(r["id"]): dict(r) for r in conn.execute(select(calendar_item)).mappings()}


def _as_date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def exists(rows: dict[str, dict[str, Any]], event_id: str) -> bool:
    """Whether the event ``event_id`` (an item id, or the occurrence id of one date of a
    repeating event) is still in the calendar."""
    series_id, day = race_series.split_id(event_id)
    if day is None:
        row = rows.get(event_id)
        return row is not None and row["deleted_at"] is None
    # The series decides, as in ``race_series.expand``: a date changed on its own goes with
    # its series, and a deleted row of its own gives the date back to the series.
    series = rows.get(series_id)
    if series is None or series["deleted_at"] is not None or not series.get("repeat"):
        return False
    return day in race_series.dates(series["repeat"], _as_date(series["date"]), day, day)


def moment_of(workout: Any) -> str | None:
    """The id of the event (or date of one) a planned session was made of as a fixed moment."""
    stamp = (workout or {}).get("template") or {}
    key = str(stamp.get("moment") or "") if stamp.get("id") == "fixed" else ""
    return key[len(MOMENT_PREFIX) :] if key.startswith(MOMENT_PREFIX) else None


def moment_sessions(engine: Engine, first: date, last: date) -> dict[tuple[str, date], str]:
    """Per event (or date of one) and day, the planned session that stands for it as a fixed
    moment. A session the athlete moved to another day is no longer that moment, so the day is
    part of the key. ``race_events.session_states`` reads it: a moment the plan has as a
    session carries that session as its workout, for every reader."""
    plan_id = plan_model.leading_plan(engine)
    if plan_id is None:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.id, plan_session.c.date, plan_session.c.workout).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == "planned",
                plan_session.c.date.between(first, last),
            )
        ).all()
    return {(tie, day): str(i) for i, day, workout in rows if (tie := moment_of(workout))}


def away(engine: Engine, rows: list[dict[str, Any]], today: date) -> dict[str, dict[str, Any]]:
    """Per event row (by id) whose workout of the plan is not on its day any more, what became
    of it: ``{"state": "skipped"}`` (by the athlete) or ``{"state": "moved", "date"}``. An
    event that has a planned workout on its day is left out."""
    plan_id = plan_model.leading_plan(engine)
    days = {str(r["id"]): r["date"] for r in rows}
    if plan_id is None or not days:
        return {}
    of = {str(r["workout_id"]): str(r["id"]) for r in rows if r.get("workout_id")}
    with engine.connect() as conn:
        sessions = conn.execute(
            select(
                plan_session.c.id,
                plan_session.c.date,
                plan_session.c.status,
                plan_session.c.workout,
            ).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.date.between(
                    min(days.values()) - timedelta(days=AWAY_REACH),
                    max(days.values()) + timedelta(days=AWAY_REACH),
                ),
            )
        ).all()
    there: set[str] = set()
    found: dict[str, dict[str, Any]] = {}
    skipped: dict[str, str] = {}
    for s in sessions:
        ident = of.get(str(s.id)) or moment_of(s.workout) or ""
        if ident not in days:
            continue
        if s.status == "planned" and s.date == days[ident]:
            there.add(ident)
        elif s.status == "planned":
            found[ident] = {"state": "moved", "date": s.date.isoformat()}
        elif s.status == "skipped":
            skipped[str(s.id)] = ident
    if skipped:  # only what the athlete skipped: what a change of the plan took out is no skip
        first, last = min(s.date for s in sessions), max(s.date for s in sessions)
        for s in plan_model.skipped_sessions(engine, first, last, today, plan_id):
            if ident := skipped.get(str(s["session_id"])):
                found.setdefault(ident, {"state": "skipped"})
    return {ident: what for ident, what in found.items() if ident not in there}


def _linked_workouts(rows: dict[str, dict[str, Any]]) -> dict[str, str]:
    """``plan_session.id`` to the id of the event (or date of one) that links it."""
    out: dict[str, str] = {}
    for r in rows.values():
        if r.get("workout_id"):
            own = r["id"]
            if r.get("series_id") and r.get("occurrence"):
                own = race_series.occurrence_id(str(r["series_id"]), r["occurrence"])
            out[str(r["workout_id"])] = str(own)
        for iso, session_id in race_series.workouts(r).items():
            out[str(session_id)] = race_series.occurrence_id(str(r["id"]), date.fromisoformat(iso))
    return out


def _undone(engine: Engine, plan_id: str) -> set[str]:
    """Sessions an earlier revision of this module took out and the athlete undid."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(revision_table.c.changes).where(
                revision_table.c.plan_id == plan_id,
                revision_table.c.author == AUTHOR,
                revision_table.c.status == plan_revision.REVERTED,
            )
        ).all()
    return {str(s["id"]) for (changes,) in rows for s in (changes or {}).get("sessions", [])}


def gone(
    engine: Engine, today: date, plan_id: str | None = None, *, undone: bool = False
) -> list[dict[str, Any]]:
    """The planned sessions after ``today`` whose event is no longer in the calendar, by
    date: ``{"id", "date", "name", "sport", "event_id", "event", "seconds"}``. Sessions
    whose removal the athlete undid are left out unless ``undone``."""
    plan_id = plan_id or plan_model.current_plan_id(engine)
    if not plan_id:
        return []
    with engine.connect() as conn:
        sessions = [
            dict(r)
            for r in conn.execute(
                select(plan_session)
                .where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.date > today,
                )
                .order_by(plan_session.c.date, plan_session.c.id)
            ).mappings()
        ]
    if not sessions:
        return []
    rows = _rows(engine)
    links = _linked_workouts(rows)
    skip = set() if undone else _undone(engine, plan_id)
    out: list[dict[str, Any]] = []
    for s in sessions:
        event_id = moment_of(s["workout"]) or links.get(str(s["id"]))
        if event_id is None or s["id"] in skip or exists(rows, event_id):
            continue
        series_id, _day = race_series.split_id(event_id)
        named = rows.get(event_id) or rows.get(series_id) or {}
        out.append(
            {
                "id": s["id"],
                "date": s["date"],
                "name": s["name"],
                "sport": s["sport"],
                "event_id": event_id,
                "event": named.get("name") or s["name"],
                "seconds": s["duration_s"],
                "counts": ((s["workout"] or {}).get("template") or {}).get("counts"),
                "moment": moment_of(s["workout"]) is not None,
            }
        )
    return out


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _hours_changes(
    engine: Engine, plan_id: str, found: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The week hours and sport targets without the sessions that leave: per week and sport
    family the counting minutes come off (never below zero; a sport the week has no hours
    for is left alone)."""
    from vibesynergy.query import plan as plan_q

    cut: dict[tuple[date, str], float] = {}
    for s in found:
        family = plan_q.family(s["sport"]) or str(s["sport"] or "").lower()
        if family in NO_COUNT_SPORTS:
            continue
        if s["moment"] and not s["counts"]:
            continue  # a fixed moment that does not count toward the hours
        key = (_monday(s["date"]), family)
        cut[key] = cut.get(key, 0.0) + float(s["seconds"] or 0) / 3600
    if not cut:
        return [], []
    weeks: list[dict[str, Any]] = []
    targets: list[dict[str, Any]] = []
    with engine.connect() as conn:
        week_rows = {
            r["monday"]: dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id)
            ).mappings()
        }
        target_rows = {
            (r["week"], r["sport"]): dict(r)
            for r in conn.execute(
                select(plan_target).where(plan_target.c.plan_id == plan_id)
            ).mappings()
        }
    by_week: dict[date, dict[str, float]] = {}
    for (monday, family), hours in cut.items():
        by_week.setdefault(monday, {})[family] = hours
    for monday, sports in sorted(by_week.items()):
        row = week_rows.get(monday)
        if row is None:
            continue
        stored = dict(row["hours"] or {})
        changed = False
        for family, hours in sports.items():
            if family in stored:
                stored[family] = max(0.0, round(float(stored[family]) - hours, 2))
                changed = True
            target = target_rows.get((row["n"], family))
            if target is not None and target.get("time_s"):
                left = float(target["time_s"]) - hours * 3600
                targets.append(
                    {
                        "monday": monday,
                        "sport": family,
                        "time_s": round(left) if left > 0 else None,
                        "distance_m": target.get("distance_m"),
                        "load": target.get("load"),
                    }
                )
        if changed:
            weeks.append({"monday": monday, "hours": stored})
    return weeks, targets


def sync(
    engine: Engine,
    today: date,
    *,
    settings: Any = None,
    horizon_end: date | None = None,
    plan_id: str | None = None,
    again: bool = True,
) -> dict[str, Any]:
    """Take the future sessions of gone events out of the plan as one revision. Returns
    ``{"revision", "removed", "sessions"}`` (``revision`` None when nothing was to go, with
    ``error`` when it could not be written). ``settings`` gives the language of the entry and
    the plan horizon. When the plan moves just then it is worked out ``again``: a session the
    athlete put in the place of the event's stays."""
    from vibesynergy import i18n

    plan_id = plan_id or plan_model.current_plan_id(engine)
    read_at = plan_model.version_now(engine, plan_id)
    found = gone(engine, today, plan_id)
    out: dict[str, Any] = {"revision": None, "removed": len(found), "sessions": found}
    if not found or not plan_id:
        return out
    tr = i18n.for_settings(settings) if settings is not None else i18n.translator("en")
    if horizon_end is None:
        from vibesynergy.query import horizon

        horizon_end = (
            horizon.window(settings.data_dir, today)[1]
            if settings is not None
            else today + timedelta(days=13)
        )
    names = sorted({str(s["event"]) for s in found})
    shown = ", ".join(names[:3]) + (f" (+{len(names) - 3})" if len(names) > 3 else "")
    reason = tr(REASON, count=len(found))
    cause = {
        "kind": "event",
        "text": tr(CAUSE_TEXT, names=shown),
        "items": [
            {"kind": "event", "id": s["event_id"], "what": "gone", "text": str(s["event"])}
            for s in found
        ],
    }
    weeks, targets = _hours_changes(engine, plan_id, found)
    from vibesynergy.query import plan_changes

    language = plan_changes.plan_language(settings.data_dir) if settings is not None else "en"

    def still(conn: Any, _revision: int) -> None:
        """Nobody else writes from here on: an event that came back since keeps its session."""
        if {s["id"] for s in found} - {s["id"] for s in gone(engine, today, plan_id)}:
            raise plan_model.PlanMoved("an event came back in the meantime")

    try:
        done = plan_revision.apply(
            engine,
            reason=reason,
            author=AUTHOR,
            cause=cause,
            today=today,
            horizon_end=horizon_end,
            plan_id=plan_id,
            weeks=weeks,
            targets=targets,
            sessions=[{"id": s["id"], "remove": True} for s in found],
            language=language,
            read_at=read_at,
            within=still,
        )
    except (LookupError, ValueError) as exc:
        if again and isinstance(exc, plan_model.PlanMoved):
            return sync(
                engine,
                today,
                settings=settings,
                horizon_end=horizon_end,
                plan_id=plan_id,
                again=False,
            )
        log.warning("sessions of gone events not removed: %s", exc)
        out["error"] = str(exc)
        return out
    out["revision"] = done.get("revision")
    return out
