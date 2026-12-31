"""One Monday-to-Sunday week against the plan, per sport (first part).

For each sport: the plan's weekly target time (or, without one, the planned workouts), what
was done so far, and what is still planned. For each planned workout: planned against
actual (the time done against the time planned) and RPE/Feel. Activities that were not in
the plan are listed as extra. Plus the season (the plan itself) and the week's note, and
next week's note and targets. All of it from VibeSynergy's own plan (#111).

The start page shows this week; the planning page can ask for any Monday. Matching starts
from ``plan.plan`` (same day and sport). When intervals.icu paired the activity with its copy
of a session, that pairing names the activity; what the copy says is never read.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window
from vibesynergy.query import activity_effort, horizon, training
from vibesynergy.query import plan as plan_q
from vibesynergy.store.schema import activity_unified

if TYPE_CHECKING:
    from vibesynergy.query.planning import SessionLoads

# Triathlon order first, then the rest.
SPORT_ORDER = ("swim", "ride", "run", "strength", "mobility", "core", "walk", None)


def compliance_of(planned_s, actual_s) -> tuple[float | None, str | None]:
    """How much of the planned workout was done, in percent (every planned workout needs
    it): the time done against VibeSynergy's planned time. intervals.icu's own compliance is
    not used: it measures against intervals.icu's copy of the session (#111)."""
    if planned_s and actual_s:
        return round(float(actual_s) / float(planned_s) * 100, 1), "time"
    return None, None


# Shorter activities without a sport (a transition, a quick test) are not listed as extra.
MIN_EXTRA_S = 300.0
_MULTI = ("multi", "triathlon", "duathlon", "brick")


def week_progress(
    engine: Engine,
    monday: date,
    today: date,
    *,
    plan: dict[str, Any] | None = None,
    raw=None,
    include_calendar: bool = True,
    load_of: SessionLoads | Callable[[], SessionLoads] | None = None,
) -> dict[str, Any]:
    """The week starting ``monday`` against the plan. ``plan`` is a ``plan.plan`` result
    that covers this week (and, for the next-week line, the week after). ``load_of``
    (``planning.session_loads``): the planned load is what the projection and the season
    chart count, also of a workout without steps; without it such a load stays unknown. A
    function that makes it is only called for a workout whose steps have no load."""
    from vibesynergy.query import plan_model

    monday = monday - timedelta(days=monday.weekday())
    sunday = monday + timedelta(days=6)
    if plan is None:
        plan = plan_q.plan(
            engine,
            Window(monday, sunday + timedelta(days=7)),
            today,
            include_calendar=include_calendar,
            include_sync_status=False,
        )
    lo, hi = monday.isoformat(), sunday.isoformat()
    planned = [
        item
        for item in plan.get("items") or []
        if item["kind"] in plan_q.TRAINING_KINDS and lo <= item["date"] <= hi
    ]
    activities = activities_between(engine, monday, min(sunday, today))
    ids = [a["group_id"] for a in activities]
    own = training.own_loads(engine, Window(monday, min(sunday, today)), ids) if ids else {}
    for act in activities:
        act["own_load"] = own.get(act["group_id"])
    icu = activity_effort.icu_for_groups(engine, raw, activities) if raw is not None else {}
    effort = activity_effort.for_groups(engine, raw, activities) if activities else {}
    by_id = {a["group_id"]: a for a in activities}
    paired = paired_with(icu, activities)

    used: set[str] = set()
    sessions: list[dict[str, Any]] = []
    loads = _planned_loads(engine, planned, today, load_of)
    for item in planned:
        session = _planned_session(item, today, by_id, paired, effort)
        if item.get("session_id") in loads:
            session["planned"]["load"] = loads[item["session_id"]]
        if session["activity_id"]:
            used.add(session["activity_id"])
        sessions.append(session)
    containers = multisport_wholes(activities)
    for act in activities:
        gid = act["group_id"]
        if gid in used or gid in containers:
            continue
        if act["family"] is None and seconds_of(act) < MIN_EXTRA_S:
            continue
        sessions.append(_extra_session(act, effort.get(gid)))

    weeks = {w["start"]: w for w in plan.get("weeks") or []}
    this_week = weeks.get(lo)
    targets = {t["family"]: t for t in (this_week or {}).get("targets") or []}
    sports = _sports(sessions, activities, used, containers, targets, today > sunday)
    model = plan_model.summary(engine, counts=False)  # read once for the season and the judge
    overall = _judge(engine, sports, model)
    counts = {
        status: sum(1 for s in sessions if s["status"] == status and not _second(s))
        for status in (
            "done",
            "changed",
            "missed",
            "optional",
            "uncertain",
            "today",
            "upcoming",
            "extra",
        )
    }
    nxt = weeks.get((monday + timedelta(days=7)).isoformat())
    season = _season(model, sunday)
    return {
        "start": lo,
        "end": hi,
        "today": str(today),
        "days_left": max(0, min(7, (sunday - today).days)) if today >= monday else 7,
        "season": season,
        "note": _note(this_week),
        "phase": plan.get("plan_phase"),
        "has_plan": bool(planned or targets),
        "sports": sports,
        "sessions": sorted(sessions, key=lambda s: (s["date"], s["family"] or "~")),
        "counts": counts,
        "totals": {
            "target_s": _sum(s["target_s"] for s in sports),
            "goal_s": _sum(s["goal_s"] for s in sports),
            "planned_s": _sum(s["planned_s"] for s in sports),
            "done_s": _sum(s["done_s"] for s in sports),
            "remaining_s": _sum(s["remaining_s"] for s in sports),
            "expected_s": _sum(s["expected_s"] for s in sports),
            **overall,
        },
        "next_week": _next_week(nxt),
    }


def _season(found: dict[str, Any] | None, day: date) -> dict[str, Any] | None:
    """The season: VibeSynergy's plan (``found``, its row) that runs on ``day`` (not
    intervals.icu's SEASON_START)."""
    if not found or not found.get("start") or found["start"] > day.isoformat():
        return None
    if found.get("end") and found["end"] < (day - timedelta(days=6)).isoformat():
        return None
    return {"id": found["id"], "start": found["start"], "name": found["name"], "text": None}


def _planned_loads(
    engine: Engine,
    sessions: list[dict],
    today: date,
    load_of: SessionLoads | Callable[[], SessionLoads] | None,
) -> dict[str, float]:
    """Planned load per session id, from the session's own steps (``planned_load``), in the
    units of the own load. Not intervals.icu's estimate: that is its copy's figure."""
    from vibesynergy.query import plan_model, planned_load

    wanted = [s for s in sessions if s.get("session_id")]
    own = plan_model.leading_plan(engine)
    if not wanted or not own:
        return {}
    days = [date.fromisoformat(str(s["date"])[:10]) for s in wanted]
    try:
        inputs = training.threshold_timeline(engine).on(today)
        steps_of = plan_model.session_steps(engine, own, min(days), max(days))
    except Exception:  # the week still answers without loads
        return {}
    out: dict[str, float] = {}
    for item in wanted:
        steps = steps_of.get(item["session_id"]) or []
        found = None
        if load_of is None or callable(load_of):
            found = planned_load.planned_load(
                steps, plan_q.family(item.get("sport")) or "other", inputs
            )
        if found is None and load_of is not None:
            # Its steps have no load of their own (strength): the athlete's load per hour.
            load_of = load_of() if callable(load_of) else load_of
            found = load_of.of_item(item, steps)
        if found is not None:
            out[item["session_id"]] = round(float(found[0]), 1)
    return out


# Activities ----------------------------------------------------------------------------


def activities_between(engine: Engine, start: date, end: date) -> list[dict[str, Any]]:
    if end < start:
        return []
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity_unified.c.group_id,
                activity_unified.c.sources,
                activity_unified.c.start_utc,
                activity_unified.c.local_date,
                activity_unified.c.sport,
                activity_unified.c.name,
                activity_unified.c.moving_s,
                activity_unified.c.elapsed_s,
                activity_unified.c.distance_m,
                activity_unified.c.training_load,
                activity_unified.c.kind,
            )
            .where(activity_unified.c.local_date.between(start, end))
            .order_by(activity_unified.c.start_utc)
        ).mappings()
        out = [dict(row) for row in rows]
    second = training.second_records(engine, start, end)
    for row in out:
        row["twin"] = row["group_id"] in second  # a second record: in the lists, in no total
        row["family"] = plan_q.report_family(plan_q.family(row["sport"]))
        row["sources"] = row.get("sources") or []
    return out


def seconds_of(act: dict[str, Any]) -> float:
    return float(act.get("moving_s") or act.get("elapsed_s") or 0)


def _start(act: dict[str, Any]) -> datetime | None:
    value = act.get("start_utc")
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def paired_with(icu: dict[str, dict[str, Any]], activities: list[dict[str, Any]]) -> dict[str, str]:
    """Activity id per plan workout's intervals.icu copy, where intervals.icu paired them. When
    it paired the second record of a session, the workout belongs to the record that counts."""
    second = {a["group_id"]: a for a in activities if a["twin"]}
    return {
        str(row["paired_event_id"]): _counted(second[gid], activities) if gid in second else gid
        for gid, row in icu.items()
        if row["paired_event_id"]
    }


def _counted(twin: dict[str, Any], activities: list[dict[str, Any]]) -> str:
    """The record that counts for a second record: the one it overlaps most."""
    begin = _start(twin)

    def shared(act: dict[str, Any]) -> float:
        when = _start(act)
        if begin is None or when is None or act["twin"] or act["family"] != twin["family"]:
            return 0.0
        first, last = (
            x + timedelta(seconds=seconds_of(a)) for x, a in ((begin, twin), (when, act))
        )
        return (min(first, last) - max(begin, when)).total_seconds()

    best = max(activities, key=shared)
    return best["group_id"] if shared(best) > 0 else twin["group_id"]


def multisport_wholes(activities: list[dict[str, Any]]) -> set[str]:
    """Multisport activities whose parts are also there (the parts count, not the whole)."""
    out = set()
    for act in activities:
        if not any(word in (act.get("sport") or "").lower() for word in _MULTI):
            continue
        begin = _start(act)
        if begin is None:
            continue
        end = begin + timedelta(seconds=float(act.get("elapsed_s") or seconds_of(act)))
        for other in activities:
            when = _start(other)
            if (
                other is not act
                and other["family"] is not None
                and when is not None
                and begin - timedelta(minutes=2) <= when <= end
            ):
                out.add(act["group_id"])
                break
    return out


# Sessions ------------------------------------------------------------------------------


def _effort(found: dict[str, Any] | None) -> dict[str, Any]:
    if not found:
        return {"rpe": None, "feel": None}
    return {
        "rpe": found["rpe"]["value"],
        "rpe_label": found["rpe"]["label"],
        "feel": found["feel"]["value"],
        "feel_label": found["feel"]["label"],
    }


def _actual(act: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": act["group_id"],
        "name": act.get("name"),
        "sport": act.get("sport"),
        "duration_s": round(seconds_of(act), 1) or None,
        "distance_m": act.get("distance_m") or None,
        "load": act.get("own_load"),
        "coaching": act.get("kind") == "coaching",
        "recorded_twice": bool(act.get("twin")),
    }


def _planned_session(item, today, by_id, paired, effort) -> dict[str, Any]:
    extra = item.get("extra") or {}
    status = item.get("status") or "upcoming"
    match = (item.get("done_by") or [None])[0]
    gid = match.get("id") if match else None
    method = "day_sport" if gid else None
    icu_id = str(extra.get("icu_id") or "") or None
    if icu_id and icu_id in paired and paired[icu_id] in by_id:
        gid, method = paired[icu_id], "paired"
    act = by_id.get(gid) if gid else None
    if method == "paired" and status not in ("done", "changed"):
        status = "changed" if plan_q.departs_from_plan(item, act or {}) else "done"
    # An optional session ("optie", "(optioneel)") is no debt and does not count towards
    # the week's goal. Not done, it is just "option": not "skipped", since rest
    # is often one of its choices ("rust, pilates of zwemmen").
    optional = horizon.optional(item.get("title"))
    if optional and status == "missed":
        status = "optional"
    comparison = item.get("comparison")
    if comparison and match and gid != match.get("id"):
        # intervals.icu paired another activity: the check was on the day's first match.
        comparison = {"check": None, "planned": comparison.get("planned"), "done": None}
    compliance, compliance_source = compliance_of(
        plan_q.planned_duration_s(item), seconds_of(act) if act else None
    )
    session = {
        "date": item["date"],
        "family": plan_q.report_family(plan_q.item_family(item)),
        "sport": item.get("sport"),
        "title": item.get("title"),
        "in_plan": True,
        "description": item.get("description"),
        "optional": optional,
        "status": status,
        # Planned against done by content (#116): the main sets, the check, and why changed.
        "comparison": comparison,
        "deviation": item.get("deviation") if status == "changed" else None,
        "match": method,
        "compliance": compliance,
        "compliance_source": compliance_source,
        "planned": {
            "duration_s": plan_q.planned_duration_s(item),
            "distance_m": plan_q.planned_distance_m(item),
            "load": extra.get("load"),
            "intensity": plan_q.planned_intensity(item),
        },
        "actual": _actual(act) if act else None,
        "activity_id": gid if act else None,
        "remaining": item["date"] > str(today) or status == "today",
    }
    session.update(_effort(effort.get(gid)) if act else {"rpe": None, "feel": None})
    return session


def _extra_session(act, found) -> dict[str, Any]:
    return {
        "date": str(act["local_date"]),
        "family": act["family"],
        "sport": act.get("sport"),
        "title": act.get("name"),
        "in_plan": False,
        "status": "extra",
        "match": None,
        "compliance": None,
        "planned": None,
        "actual": _actual(act),
        "activity_id": act["group_id"],
        "remaining": False,
        **_effort(found),
    }


# Per sport -----------------------------------------------------------------------------


def _second(session: dict[str, Any]) -> bool:
    """An extra session that is the second record of another one: listed, not counted."""
    return session["status"] == "extra" and session["actual"]["recorded_twice"]


def _sum(values) -> float:
    return round(sum(v or 0 for v in values), 1)


def goal_s_of(target_s, required_s, optional_s) -> float:
    """What the week is planned at, per sport: the week target without the optional
    sessions (the target counts them in; the athlete may skip them), or else the required
    sessions. The one rule behind the total row of "plan against done" and the week bar."""
    return max(0.0, target_s - optional_s) if target_s else required_s


def counts_as_done(act: dict[str, Any], used: set[str], containers: set[str]) -> bool:
    """Whether an activity counts as done training of its week: everything, except a training
    you gave that matched no plan workout, a multisport whole whose parts are counted, the
    second record of a session (``training.second_records``) and a short record without a sport.
    The one rule of the week bar and the season chart (#1191)."""
    return (
        act["group_id"] not in containers
        and not act.get("twin")
        and (act["kind"] != "coaching" or act["group_id"] in used)
        and (act["family"] is not None or seconds_of(act) >= MIN_EXTRA_S)
    )


def _sports(
    sessions, activities, used, containers, targets, week_over: bool = False
) -> list[dict[str, Any]]:
    families = {s["family"] for s in sessions} | set(targets)
    out = []
    for fam in sorted(families, key=lambda f: SPORT_ORDER.index(f) if f in SPORT_ORDER else 9):
        mine = [s for s in sessions if s["family"] == fam]
        planned = [s for s in mine if s["in_plan"]]
        done = [a for a in activities if a["family"] == fam and counts_as_done(a, used, containers)]
        target = targets.get(fam) or {}
        remaining = [s for s in planned if s["remaining"] and not s.get("optional")]
        target_s = target.get("time_s")
        # The goal leaves optional sessions out: the target counts them in, the athlete may
        # skip them, so skipping must not show as a shortfall (8-11: "fietsuren tekort").
        optional_s = _sum(
            (s["planned"] or {}).get("duration_s") for s in planned if s.get("optional")
        )
        required = [s for s in planned if not s.get("optional")]
        planned_s = _sum((s["planned"] or {}).get("duration_s") for s in required)
        goal_s = goal_s_of(target_s, planned_s, optional_s)
        # The same three figures in metres (SI): the plan's distance goal of the sport (the
        # week target, else the required sessions that carry a distance), and where the
        # plan says you should be by now. None where the plan sets no distance for the sport.
        optional_m = _sum(
            (s["planned"] or {}).get("distance_m") for s in planned if s.get("optional")
        )
        planned_m = _sum((s["planned"] or {}).get("distance_m") for s in required)
        goal_m = goal_s_of(target.get("distance_m"), planned_m, optional_m)
        # Mid-week, sessions without a distance give no intermediate expectation (None, not a
        # real zero). Once the week is over the whole goal is what should have been done.
        expected_m: float | None
        if not goal_m:
            expected_m = None
        elif week_over:
            expected_m = goal_m
        elif planned_m:
            expected_m = _sum(
                (s["planned"] or {}).get("distance_m") for s in required if not s["remaining"]
            )
        else:
            expected_m = None
        out.append(
            {
                "family": fam,
                "sport": target.get("sport")
                or next((s["sport"] for s in planned), None)
                or plan_q._SPORT.get(fam or "")
                or (mine[0]["sport"] if mine else None),
                "target_title": target.get("title"),
                "target_s": target_s,
                "target_distance_m": target.get("distance_m"),
                "target_load": target.get("load"),
                "planned_s": planned_s or None,
                "planned_count": len(required),
                "optional_s": optional_s or None,
                "planned_load": _sum((s["planned"] or {}).get("load") for s in required) or None,
                "goal_s": goal_s or None,
                "planned_distance_m": planned_m or None,
                "goal_distance_m": goal_m or None,
                "expected_distance_m": expected_m,
                "basis": "target" if target_s else "planned" if planned_s else None,
                "done_s": _sum(seconds_of(a) for a in done),
                "done_distance_m": _sum(a.get("distance_m") for a in done) or None,
                "done_load": _sum(a.get("own_load") for a in done) or None,
                "done_count": len(done),
                "remaining_s": _sum((s["planned"] or {}).get("duration_s") for s in remaining),
                # Where the plan says you should be by now (#424 phase c): the required
                # workouts of the days before today, and today's that are done already.
                "expected_s": _sum(
                    (s["planned"] or {}).get("duration_s") for s in required if not s["remaining"]
                ),
                "remaining": [
                    {
                        "date": s["date"],
                        "title": s["title"],
                        "duration_s": (s["planned"] or {}).get("duration_s"),
                        "status": s["status"],
                    }
                    for s in remaining
                ],
                "counts": {
                    status: sum(1 for s in mine if s["status"] == status)
                    for status in ("done", "changed", "missed", "optional", "uncertain", "extra")
                },
            }
        )
    return out


def _judge(
    engine: Engine, sports: list[dict[str, Any]], model: dict[str, Any] | None
) -> dict[str, Any]:
    """Each sport's ``state`` against the plan so far, with the KB's threshold for that
    sport and the plan's method (``week_on_track``); returns the whole week's."""
    from vibesynergy.query import week_on_track

    kb = week_on_track.load(engine)
    method = (model or {}).get("method")
    for sport in sports:
        rule = week_on_track.threshold(kb, sport["family"], method)
        sport.update(week_on_track.judge(sport["done_s"], sport["expected_s"], rule))
        if sport["goal_distance_m"]:
            sport.update(
                week_on_track.judge_distance(
                    sport["done_distance_m"], sport["expected_distance_m"], rule
                )
            )
    total_rule = week_on_track.threshold(kb, None, method)
    out = week_on_track.judge(
        _sum(s["done_s"] for s in sports), _sum(s["expected_s"] for s in sports), total_rule
    )
    # The total in metres counts the sports the plan sets a distance for; a sport without
    # one stays in the time total only.
    by_distance = [s for s in sports if s["goal_distance_m"]]
    if by_distance:
        done_m = _sum(s["done_distance_m"] for s in by_distance)
        known = [
            s["expected_distance_m"] for s in by_distance if s["expected_distance_m"] is not None
        ]
        expected_m = _sum(known) if known else None
        out.update(
            goal_distance_m=_sum(s["goal_distance_m"] for s in by_distance),
            expected_distance_m=expected_m,
            done_distance_m=done_m,
            **week_on_track.judge_distance(done_m, expected_m, total_rule),
        )
    return out


# Context -------------------------------------------------------------------------------


def _note(week: dict[str, Any] | None) -> dict[str, Any] | None:
    note = (week or {}).get("note")
    if not note:
        return None
    text = (note.get("text") or "").strip()
    return {
        "title": note.get("title"),
        "focus": text.split("\n\n", 1)[0].strip() if text else None,
        "text": text or None,
    }


def _next_week(week: dict[str, Any] | None) -> dict[str, Any] | None:
    if not week:
        return None
    return {
        "start": week["start"],
        "title": ((week.get("note") or {}).get("title")),
        "time_s": week.get("time_s"),
        "targets": [
            {"sport": t["sport"], "family": t["family"], "time_s": t["time_s"]}
            for t in week.get("targets") or []
            if t.get("time_s")
        ],
    }
