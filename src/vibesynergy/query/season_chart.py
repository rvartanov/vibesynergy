"""The season as weeks, for the season chart (#1191): what is planned and what was done, per
sport, in load, time and distance, with the phases, the kind of week and the races.

One source for every number, so the chart never says something else than the page around it:

- load: what the projection to the races counts for a planned session, or for the week's
  targets when it has no session to count (``planning.SessionLoads``; ``estimate``), and
  the load behind fitness for what was done (``training.activity_loads``);
- time and distance: the goal and the done training of the calendar's week bar
  (``week_progress.goal_s_of`` and ``counts_as_done``). An optional session is in neither the
  time nor the load of the plan.

What is not known is counted as missing (``no_load``, ``no_distance``), never as a zero. A
training you gave that is no part of your plan is its own row (``coaching``), beside the
totals of your own training.

``season`` reads the stored plan; ``compare`` gives the plan as it would be after a change
next to the plan as it is (the preview), from a dry run's changes; nothing is written.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window
from vibesynergy.query import (
    activity_effort,
    coaching,
    horizon,
    key_sessions,
    plan_blocks,
    plan_changes,
    plan_model,
    plan_revision,
    planning,
    races,
    template_season,
    training,
    week_goals,
    week_progress,
)
from vibesynergy.query import plan as plan_q
from vibesynergy.store.schema import plan_session, plan_target, plan_week

log = logging.getLogger(__name__)

COACHING = "coaching"
OTHER = "other"
# Sports whose distance says something: for these a missing distance is named.
BY_DISTANCE = frozenset({"swim", "ride", "run", "walk"})
MAX_WEEKS = 130  # two years and a half; a longer range keeps the weeks around today
PAST_WEEKS = 12  # without a plan: this many weeks back
RACE_WEEKS = 26  # without a plan: ahead to the last race within this many weeks
STALE_PLAN_WEEKS = 4  # a plan that ended longer ago is no longer the season shown

_monday = planning.monday_of
_WEEK = timedelta(days=7)


def _blank(monday: date) -> dict[str, Any]:
    return {
        "start": monday.isoformat(),
        "n": None,
        "phase": None,
        "kind": None,
        "races": [],
        "planned": {},
        "done": {},
        "sessions": [],
    }


def _put_away(weeks: dict[date, dict[str, Any]], away: set[date]) -> None:
    for monday in away & set(weeks):
        weeks[monday]["away"] = True


def _weeks(first: date, last: date) -> dict[date, dict[str, Any]]:
    out, monday = {}, first
    while monday <= last:
        out[monday] = _blank(monday)
        monday += _WEEK
    return out


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(float(value), digits)


# What is planned -----------------------------------------------------------------------


def _session(
    item: dict[str, Any],
    steps: list | None,
    loads: planning.SessionLoads | None,
    keys: Iterable[str],
) -> dict[str, Any]:
    """One planned session as the chart's week shows it; without ``loads`` its load is unknown."""
    found = loads.of_item(item, steps) if loads else None
    ident = item.get("session_id")
    return {
        "id": ident,
        "date": str(item["date"]),
        "family": plan_q.report_family(plan_q.item_family(item)) or OTHER,
        "title": item.get("title"),
        "status": item.get("status") or "upcoming",
        "optional": horizon.optional(item.get("title")),
        "key": ident is not None and str(ident) in keys,
        "hard": not item.get("coached") and plan_q.planned_intensity(item) == "hard",
        "planned": {
            "s": _round(plan_q.planned_duration_s(item)),
            "m": _round(plan_q.planned_distance_m(item)),
            "load": _round(found[0]) if found else None,
        },
        "done": None,
    }


def _put_planned(
    week: dict[str, Any], targets: list[dict[str, Any]], loads: planning.SessionLoads | None
) -> None:
    """The week's plan per sport from its sessions and week targets."""
    by_family: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in week["sessions"]:
        if s["planned"]:
            by_family[s["family"]].append(s)
    goals = {t.get("family") or OTHER: t for t in targets}
    # As the projection: the targets give the load of a week without a session to count.
    counted = any(
        s["planned"]["load"] is not None and not s["optional"]
        for sessions in by_family.values()
        for s in sessions
    )
    less = {
        None if fam == OTHER else fam: (
            sum(s["planned"]["s"] or 0 for s in sessions if s["optional"]),
            sum(s["planned"]["load"] or 0 for s in sessions if s["optional"]),
        )
        for fam, sessions in by_family.items()
    }
    of_targets = {} if counted or loads is None else loads.of_targets(targets, less)
    for fam in {*by_family, *goals}:
        mine = by_family.get(fam, [])
        goal = goals.get(fam) or {}
        required = [s["planned"] for s in mine if not s["optional"]]
        if not required and not goal:
            continue  # only what the athlete may skip
        optional = [s["planned"] for s in mine if s["optional"]]
        seconds, metres = (
            week_progress.goal_s_of(
                week_goals.own_s(goal) if target == "time_s" else goal.get(target),
                sum(p[unit] or 0 for p in required),
                sum(p[unit] or 0 for p in optional),
            )
            for unit, target in (("s", "time_s"), ("m", "distance_m"))
        )
        known = [p["load"] for p in required if p["load"] is not None]
        load = sum(known) if known else of_targets.get(None if fam == OTHER else fam)
        estimate = not known and load is not None
        no_distance = 0
        if fam in BY_DISTANCE and not goal.get("distance_m"):
            no_distance = sum(not p["m"] for p in required) if required else 1
        week["planned"][fam] = {
            "s": _round(seconds) or None,
            "m": _round(metres) or None,
            "load": _round(load),
            "no_load": 0 if estimate else max(len(required) - len(known), int(load is None)),
            "no_distance": no_distance,
            "estimate": estimate,  # the load is the target's, not of workouts
        }


# What was done -------------------------------------------------------------------------


def _paired(engine: Engine, raw: Any, activities: list[dict[str, Any]]) -> dict[str, str]:
    """Activity id per plan workout's intervals.icu copy, where intervals.icu paired them, as
    the week bar counts them (``week_progress``)."""
    if raw is None or not activities:
        return {}
    found = activity_effort.icu_for_groups(engine, raw, activities)
    return week_progress.paired_with(found, activities)


def _put_done(
    engine: Engine,
    weeks: dict[date, dict[str, Any]],
    items: list[tuple[dict[str, Any], dict[str, Any]]],
    today: date,
    *,
    raw: Any,
    parquet: Any,
    athlete: dict[str, Any] | None,
) -> None:
    """Match the done activities to the sessions (``items``: a row of ``plan.plan`` with its
    chart session) and add what was done per week and sport."""
    first = min(weeks)
    if first > today:
        return
    window = Window(first, min(today, max(weeks) + timedelta(days=6)))
    activities = week_progress.activities_between(engine, window.start, window.end)
    by_id = {a["group_id"]: a for a in activities}
    paired = _paired(engine, raw, activities)
    counted = training.activity_loads(engine, window, athlete, parquet=parquet, keep_twins=True)
    twins = {a["group_id"] for a in activities if a["twin"]}
    load_of = {i["id"]: float(i["load"]) for i in counted if i["method"] and i["id"] not in twins}

    def numbers(act: dict[str, Any]) -> dict[str, Any]:
        return {
            "s": _round(week_progress.seconds_of(act)) or None,
            "m": _round(act.get("distance_m")) or None,
            "load": _round(load_of.get(act["group_id"])),
            "twin": act["group_id"] in twins,  # recorded twice: the other one counts
        }

    used: set[str] = set()
    for item, session in items:
        gid = next((m.get("id") for m in item.get("done_by") or []), None)
        icu_id = str((item.get("extra") or {}).get("icu_id") or "")
        if paired.get(icu_id) in by_id:
            gid = paired[icu_id]
            if session["status"] not in ("done", "changed"):
                departs = plan_q.departs_from_plan(item, by_id[gid])
                session["status"] = "changed" if departs else "done"
        if gid is not None and gid in by_id:
            used.add(gid)
            session["done"] = numbers(by_id[gid])
            session["activity"] = gid
        elif session["optional"] and session["status"] == "missed":
            session["status"] = "optional"

    wholes = week_progress.multisport_wholes(activities)
    for act in activities:
        gid = act["group_id"]
        coached = act["kind"] == "coaching" and gid not in used
        counts = coached and gid not in wholes and gid not in twins
        counts = counts or week_progress.counts_as_done(act, used, wholes)
        week = weeks[_monday(act["local_date"])]
        if gid not in used and (counts or gid in twins):
            week["sessions"].append(
                {
                    "id": None,
                    "date": str(act["local_date"]),
                    "family": act["family"] or OTHER,
                    "title": act.get("name"),
                    "status": COACHING if coached else "extra",
                    "optional": False,
                    "key": False,
                    "hard": False,
                    "planned": None,
                    "done": numbers(act),
                    "activity": gid,
                }
            )
        if not counts and gid not in load_of:
            continue
        fam = COACHING if coached else act["family"] or OTHER
        row = week["done"].setdefault(
            fam, {"s": 0.0, "m": 0.0, "load": None, "no_load": 0, "no_distance": 0}
        )
        got = numbers(act)
        if got["load"] is not None:
            row["load"] = (row["load"] or 0.0) + load_of[gid]
        row["no_load"] += counts and gid not in load_of
        if not counts:
            continue
        row["s"] += got["s"] or 0
        row["m"] += got["m"] or 0
        row["no_distance"] += not got["m"] and act["family"] in BY_DISTANCE and not coached
    for week in weeks.values():
        for row in week["done"].values():
            row.update(s=_round(row["s"]) or None, m=_round(row["m"]) or None)
            row["load"] = _round(row["load"])


# The season ----------------------------------------------------------------------------


def _race(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": row["title"],
        "date": row["date"].isoformat(),
        "priority": row.get("priority"),
        "sport": row.get("sport"),
    }


def _put_races(weeks: dict[date, dict[str, Any]], rows: list[dict[str, Any]]) -> None:
    for row in rows:
        week = weeks.get(_monday(row["date"]))
        if week is not None:
            week["races"].append(_race(row))


def _put_end(weeks: dict[date, dict[str, Any]], day: date | None) -> None:
    """The last day of a block without a race (#1226): nothing follows it by itself."""
    if day is not None and (week := weeks.get(_monday(day))) is not None:
        week["ends"] = day.isoformat()


def _range(engine: Engine, today: date) -> tuple[date, date]:
    """The first and last Monday of the season: the plan's weeks with this week in them, or
    without a plan the last weeks and the weeks to the races."""
    this = _monday(today)
    own = plan_model.leading_plan(engine)
    if own:
        first = plan_model.first_week(engine, own)
        with engine.connect() as conn:
            last = conn.execute(
                select(plan_week.c.monday)
                .where(plan_week.c.plan_id == own)
                .order_by(plan_week.c.monday.desc())
                .limit(1)
            ).scalar()
        day = plan_model.last_planned_day(engine, own, date.min)
        ends = [_monday(d) for d in (last, day) if d is not None]
        if first is not None and ends and max(ends) >= this - STALE_PLAN_WEEKS * _WEEK:
            return _clip(min(_monday(first), this), max(*ends, this), this)
    until = this + RACE_WEEKS * _WEEK
    ahead = races.rows(engine, today, since=today, until=until)
    return this - (PAST_WEEKS - 1) * _WEEK, max([this, *(_monday(r["date"]) for r in ahead)])


def _clip(first: date, last: date, this: date) -> tuple[date, date]:
    if (last - first).days // 7 < MAX_WEEKS:
        return first, last
    first = max(first, this - MAX_WEEKS // 2 * _WEEK)
    return first, min(last, first + (MAX_WEEKS - 1) * _WEEK)


def _span(
    engine: Engine, today: date, around: date | None, before: int, after: int
) -> tuple[date, date]:
    """The season, or ``around``: the week of that day with the weeks before and after it."""
    if around is None:
        return _range(engine, today)
    return _monday(around) - before * _WEEK, _monday(around) + after * _WEEK


def season(
    engine: Engine,
    today: date,
    *,
    around: date | None = None,
    before: int = 4,
    after: int = 4,
    raw: Any = None,
    parquet: Any = None,
    athlete: dict[str, Any] | None = None,
    data_dir: Any = None,
) -> dict[str, Any]:
    """The season's weeks. ``around``: only the week of that day with ``before`` weeks before
    and ``after`` weeks after it (the calendar, the tile on Today)."""
    first, last = _span(engine, today, around, before, after)
    end = last + timedelta(days=6)
    weeks = _weeks(first, last)
    found = plan_q.plan(engine, Window(first, end), today, include_sync_status=False)
    items = [
        i
        for i in found.get("items") or []
        if i["kind"] in plan_q.TRAINING_KINDS and str(first) <= i["date"] <= str(end)
    ]
    own = plan_model.leading_plan(engine)
    steps = plan_model.session_steps(engine, own, first, end) if own else {}
    loads = planning.session_loads(engine, today, athlete=athlete, parquet=parquet)
    keys = key_sessions.ids(engine, data_dir) if items else frozenset()
    pairs = []
    for item in items:
        session = _session(item, steps.get(item.get("session_id")), loads, keys)
        weeks[_monday(date.fromisoformat(item["date"]))]["sessions"].append(session)
        pairs.append((item, session))
    targets = {w["start"]: w.get("targets") or [] for w in found.get("weeks") or []}
    for week in weeks.values():
        _put_planned(week, targets.get(week["start"], []), loads)
    _put_done(engine, weeks, pairs, today, raw=raw, parquet=parquet, athlete=athlete)
    if own:
        for note in plan_model.week_rows(engine, own, first, last)[0]:
            if note["date"] in weeks:
                weeks[note["date"]].update(n=note["number"], phase=note["phase"], kind=note["kind"])
    _put_away(weeks, races.away_weeks(engine, first, last))
    _put_races(weeks, races.rows(engine, today, since=first, until=end))
    _put_end(weeks, plan_blocks.last_day_of(engine, own))
    for week in weeks.values():
        week["sessions"].sort(key=lambda s: (s["date"], s["id"] or "~", s["family"]))
    short = None
    if own and data_dir is not None:
        short = template_season.short_text(engine, today, plan_changes.plan_language(data_dir))
    return {
        "today": today.isoformat(),
        "weeks": list(weeks.values()),
        **({"short": short} if short else {}),
    }


def fitness_line(
    engine: Engine,
    today: date,
    *,
    around: date | None = None,
    before: int = 4,
    after: int = 4,
    raw: Any = None,
    parquet: Any = None,
    athlete: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Only the line over the weeks of ``season``: fitness on each week's Sunday, as Training
    → Form has it, measured or (``projected``) still to come."""
    first, last = _span(engine, today, around, before, after)
    known: dict[str, tuple[float, bool]] = {}
    if first <= today:
        done = training.training_load(
            engine,
            Window(first, today),
            load="vibesynergy",
            athlete=athlete,
            raw=raw,
            parquet=parquet,
        )
        known.update({row[0]: (row[2], False) for row in done["rows"]})
    if last + timedelta(days=6) > today:
        ahead = planning.projection(engine, raw, today, athlete=athlete, parquet=parquet)
        known.update({r["date"]: (r["ctl"], True) for r in ahead["rows"] if r["date"] > str(today)})
    out = []
    for monday in _weeks(first, last):
        value, projected = known.get(str(monday + timedelta(days=6)), (None, False))
        found = None if value is None else {"value": _round(value), "projected": projected}
        out.append({"start": monday.isoformat(), "fitness": found})
    return {"today": today.isoformat(), "weeks": out}


# The plan before and after a change ------------------------------------------------------


def _stored(engine: Engine, plan_id: str | None, first: date) -> tuple[list, list, dict]:
    """The plan's weeks, planned sessions and week targets as stored, from ``first`` on."""
    if not plan_id:
        return [], [], {}
    with engine.connect() as conn:
        weeks = [
            dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id).order_by(plan_week.c.n)
            ).mappings()
        ]
        monday = {w["n"]: w["monday"] for w in weeks}
        targets = {
            (monday[r["week"]].isoformat(), r["sport"]): dict(r)
            for r in conn.execute(
                select(plan_target).where(plan_target.c.plan_id == plan_id)
            ).mappings()
            if r["week"] in monday
        }
        last = conn.execute(
            select(plan_session.c.date)
            .where(plan_session.c.plan_id == plan_id)
            .order_by(plan_session.c.date.desc())
            .limit(1)
        ).scalar()
    sessions = plan_model.sessions_between(engine, plan_id, first, last) if last else []
    return weeks, sessions, targets


def _planned_weeks(
    engine: Engine,
    rows: tuple[list, list, dict],
    first: date,
    last: date,
    loads: planning.SessionLoads | None,
    keys: Iterable[str],
) -> dict[date, dict[str, Any]]:
    week_rows, session_rows, targets = rows
    out = _weeks(first, last)
    for w in week_rows:
        if w["monday"] in out:
            out[w["monday"]].update(n=w["n"], phase=w.get("phase"), kind=w.get("kind"))
    for s in session_rows:
        if first <= s["date"] <= last + timedelta(days=6):
            item = plan_q.session_item(plan_model.layer_row(s))
            if coaching.is_coached_title(item["title"], item["sport"]):
                item["coached"] = True
            steps = (s.get("workout") or {}).get("steps") or []
            out[_monday(s["date"])]["sessions"].append(_session(item, steps, loads, keys))
    by_week: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (monday, sport), t in targets.items():
        by_week[monday].append({**t, "family": plan_q.family(sport)})
    for week in out.values():
        _put_planned(week, by_week.get(week["start"], []), loads)
    return out


def _new_keys(engine: Engine, data_dir: Any, drawn: dict[str, Any]) -> frozenset[str]:
    """The key sessions of the plan as it would be; none when its roles cannot be read."""
    from vibesynergy.query import plan_checks

    try:
        found = plan_checks.stored(
            engine,
            data_dir,
            plan_id=drawn["plan_id"],
            chosen=drawn["settings"],
            overlay=drawn["changes"],
            new_plan=drawn["new_plan"],
        )
        return key_sessions.of_season(found.season)
    except Exception:
        log.warning("reading the key sessions of a preview failed", exc_info=True)
        return frozenset()


_Plan = tuple[list, list, dict]  # the weeks, the sessions and the week targets


def _before_and_after(engine: Engine, changes: dict[str, Any], this: date) -> tuple[_Plan, _Plan]:
    """The plan as it is stored from ``this`` Monday on, and with the changes over it; the
    goals as every total counts them (``week_goals``)."""
    plan_id = plan_model.current_plan_id(engine)
    weeks, sessions, targets = _stored(engine, plan_id, this)
    new_targets = dict(targets)
    for item in changes.get("targets") or []:
        key = (item["monday"], item["sport"])
        if item["after"] is None:
            new_targets.pop(key, None)
        else:
            new_targets[key] = item["after"]
    new_weeks, new_sessions = plan_revision.overlay(weeks, sessions, changes)
    covers = {
        item["monday"]: detail["covers"]
        for kind in ("weeks", "hours")
        for item in changes.get(kind) or []
        if (detail := (item.get("hours_detail") or {}).get("after"))
    }

    def read(rows: _Plan, covers: dict[str, str] | None = None) -> _Plan:
        goals = {(date.fromisoformat(day), sport): t for (day, sport), t in rows[2].items()}
        ahead = [w for w in rows[0] if w["monday"] >= this]
        found = week_goals.read(engine, plan_id, ahead, goals, sessions=rows[1], covers=covers)
        return rows[0], rows[1], {(str(day), sport): t for (day, sport), t in found.items()}

    return read((weeks, sessions, targets)), read((new_weeks, new_sessions, new_targets), covers)


def week_states(
    engine: Engine, changes: dict[str, Any], today: date
) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """Per Monday the phase, the kind and the planned hours of the week before and after a
    change, counted as the bars of ``compare``: the list of a preview says the same."""
    this = _monday(today)
    both = _before_and_after(engine, changes, this)
    days = [w["monday"] for weeks, _, _ in both for w in weeks]
    days += [_monday(s["date"]) for _, sessions, _ in both for s in sessions]
    if not (days := [d for d in days if d >= this]):
        return {}

    def state(week: dict[str, Any]) -> dict[str, Any]:
        seconds = sum(x["s"] or 0 for x in week["planned"].values())
        hours = round(seconds / 3600, 4) if week["planned"] else None
        return {"phase": week["phase"], "kind": week["kind"], "hours": hours}

    old, new = (_planned_weeks(engine, rows, min(days), max(days), None, ()) for rows in both)
    return {day.isoformat(): (state(old[day]), state(new[day])) for day in new}


def compare(
    engine: Engine,
    data_dir: Any,
    today: date,
    drawn: dict[str, Any],
    *,
    parquet: Any = None,
    athlete: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The plan from this week on as it would be, each week with ``was``: the same week in the
    plan as it is now, when it differs. ``drawn``: what ``plan_changes.preview`` found. None
    when the dry run made no plan."""
    if not drawn:
        return None
    this = _monday(today)
    before, after_it = _before_and_after(engine, drawn["changes"], this)
    (weeks, sessions, _), (new_weeks, new_sessions, _) = before, after_it
    days = [w["monday"] for w in (*weeks, *new_weeks)]
    days += [_monday(s["date"]) for s in (*sessions, *new_sessions)]
    days = [d for d in days if d >= this]
    if not days:
        return None
    # A plan that ended before this week is no plan to compare with.
    has_plan = bool(sessions) or any(w["monday"] >= this for w in weeks)
    # A plan that is not there yet starts at its first week, not at a row of empty ones.
    first = min(days)
    last = min(max(days), first + (MAX_WEEKS - 1) * _WEEK)
    loads = planning.session_loads(engine, today, athlete=athlete, parquet=parquet)
    stored_keys, new_keys = key_sessions.ids(engine, data_dir), _new_keys(engine, data_dir, drawn)
    old = _planned_weeks(engine, before, first, last, loads, stored_keys)
    new = _planned_weeks(engine, after_it, first, last, loads, new_keys)
    away = races.away_weeks(engine, first, last)
    _put_away(old, away)
    _put_away(new, away)
    _put_races(old, drawn["races_before"])
    _put_races(new, drawn["races_after"])
    _put_end(old, plan_blocks.last_day_of(engine, plan_model.current_plan_id(engine)))
    after = drawn["settings"]
    if plan_blocks.asked(after):
        _put_end(new, date.fromisoformat(after["goal"][plan_blocks.UNTIL]))
    if has_plan:
        for monday, week in new.items():
            was = {k: v for k, v in old[monday].items() if k not in ("start", "done")}
            if was != {k: v for k, v in week.items() if k not in ("start", "done")}:
                week["was"] = was
    return {"today": today.isoformat(), "has_plan": has_plan, "weeks": list(new.values())}


def of_preview(rt: Any, today: date, drawn: dict[str, Any]) -> dict[str, Any] | None:
    """``compare`` for a runtime: the chart that goes with a preview, beside its token. The
    preview is what the athlete confirms: it goes on without a chart that fails."""
    try:
        return compare(
            rt.engine,
            rt.settings.data_dir,
            today,
            drawn,
            parquet=rt.parquet,
            athlete=rt.settings.athlete,
        )
    except Exception:
        log.exception("drawing the season chart of a preview failed")
        return None
