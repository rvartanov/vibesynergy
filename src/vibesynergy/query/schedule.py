"""The training calendar: per day what was planned and what was done, per week the
totals against the week's targets. Read-only, built on ``plan.plan`` (plan workouts with
their status and matched activity) plus the activities that were not in the plan.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.core.timeutil import Window
from vibesynergy.i18n import Refusal
from vibesynergy.query import key_sessions, week_goals, week_progress
from vibesynergy.query import plan as plan_q
from vibesynergy.store.schema import activity_unified, daily_unified

MAX_DAYS = 62  # a month view with the weeks around it
# The day panel's recovery line: what the day looked like, from the best source.
WELLNESS = {
    "recovery.readiness": "readiness",
    "hrv.night_avg": "hrv_ms",
    "sleep.duration": "sleep_s",
    "hr.resting": "rhr_bpm",
    # The rest of Garmin's day view: heart-rate range, stress, Body Battery and steps.
    "hr.max": "hr_max_bpm",
    "recovery.stress.avg": "stress",
    "recovery.body_battery.charged": "bb_charged",
    "recovery.body_battery.drained": "bb_drained",
    "daily.steps": "steps",
}


def _sum_of(loads: dict[str, float], ids: list[str]) -> float | None:
    """The load of a holder's parts together; None when none of them has one."""
    known = [loads[i] for i in ids if i in loads]
    return sum(known) if known else None


def _utc_iso(value: Any) -> str | None:
    """A start in UTC as ISO text with its offset, so a browser reads it as UTC."""
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()
    return str(value) if value else None


def item_origin(origin: str | None, *, runsynergy: bool = False) -> str:
    """Where a calendar item came from, as the calendar shows it: ``runsynergy``, ``plan``
    (made by the plan, such as a fixed moment), ``coach`` or ``own``; stored on every item
    since #424 phase d1 (``race_events.shown_origin``)."""
    from vibesynergy.query import race_events

    return race_events.shown_origin(
        {"origin": origin, "links": {"runsynergy": {"linked": True}} if runsynergy else {}}
    )


def _block_end(engine: Any, start: date, end: date, data_dir: Any) -> list[dict[str, Any]]:
    """The last day of a plan without a race (#1226), as a note of the plan: it opens nothing,
    and no workout hangs on it."""
    from vibesynergy import i18n
    from vibesynergy.query import plan_blocks, plan_changes, plan_model

    day = plan_blocks.last_day_of(engine, plan_model.leading_plan(engine))
    if day is None or not start <= day <= end:
        return []
    tr = i18n.translator(plan_changes.plan_language(data_dir) if data_dir else "nl")
    note = {"id": None, "kind": "other", "origin": "plan", "date": day.isoformat()}
    return [{**note, "title": str(tr("Your block ends"))}]


def calendar(
    engine: Any,
    start: date,
    end: date,
    today: date,
    horizon_end: date | None = None,
    data_dir: Any = None,
) -> dict[str, Any]:
    """The days from ``start`` to ``end``. Every planned session of the season shows (#229);
    one after ``horizon_end`` (the plan horizon's last day) is ``tentative``: planned, but
    the AI coach can still change it before the horizon reaches it. With ``data_dir``, a key
    session carries ``key`` (#609)."""
    if end < start:
        raise ValueError("end before start")
    if (end - start).days + 1 > MAX_DAYS:
        raise Refusal("Choose at most {n} days.", n=MAX_DAYS)
    view = plan_q.plan(engine, Window(start, end), today, include_sync_status=False)
    # When VibeSynergy leads the plan, its sessions carry their id and can be moved and
    # skipped here.
    from vibesynergy.query import plan_model
    from vibesynergy.query import races as races_q

    editable = plan_model.leading_plan(engine) is not None
    days: dict[str, dict[str, Any]] = {}
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        days[day.isoformat()] = {"date": day.isoformat(), "planned": [], "done": [], "skipped": []}
    # A skipped session shows with Put back (#330), or why it cannot be put back.
    if editable:
        for skipped in plan_model.skipped_sessions(engine, start, end, today):
            days[skipped["date"]]["skipped"].append(skipped)
    matched: set[str] = set()
    keys = key_sessions.ids(engine, data_dir)
    for item in view["items"]:
        if item.get("kind") not in plan_q.TRAINING_KINDS:
            continue
        key = str(item.get("date"))[:10]
        if key not in days:
            continue
        done = item.get("done_by") or []
        matched.update(str(d.get("id")) for d in done if d.get("id"))
        days[key]["planned"].append(
            {
                "session_id": item.get("session_id"),
                "key": str(item.get("session_id")) in keys,
                "tentative": horizon_end is not None
                and date.fromisoformat(key) > horizon_end
                and item.get("status") == "upcoming",
                "title": item.get("title"),
                "sport": item.get("sport"),
                "status": item.get("status"),
                "planned_s": plan_q.planned_duration_s(item),
                "distance_m": plan_q.planned_distance_m(item),
                "description": item.get("description"),
                "brick_part": (item.get("extra") or {}).get("brick_part"),
                "multi_part": (item.get("extra") or {}).get("multi_part"),
                "done": [
                    {"id": d.get("id"), "name": d.get("name"), "moving_s": d.get("moving_s")}
                    for d in done
                ],
            }
        )
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity_unified.c.group_id,
                activity_unified.c.local_date,
                activity_unified.c.sport,
                activity_unified.c.name,
                activity_unified.c.moving_s,
                activity_unified.c.elapsed_s,
                activity_unified.c.distance_m,
                activity_unified.c.avg_hr,
                activity_unified.c.start_utc,
                activity_unified.c.sources,
            )
            .where(activity_unified.c.local_date.between(start, end))
            .order_by(activity_unified.c.start_utc)
        ).all()
        wellness = conn.execute(
            select(daily_unified.c.date, daily_unified.c.metric, daily_unified.c.value).where(
                daily_unified.c.date.between(start, end),
                daily_unified.c.metric.in_(list(WELLNESS)),
            )
        ).all()
    for day, metric, value in wellness:
        entry = days.get(day.isoformat())
        if entry is not None:
            entry.setdefault("wellness", {})[WELLNESS[metric]] = value
    from vibesynergy.query import training

    # VibeSynergy's own load, as everywhere: a watch brand's figure is not needed for it.
    loads = training.own_loads(engine, Window(start, end), [r.group_id for r in rows])
    # The second record of a session stays in its day and says so; the week counts it once.
    second = training.second_records(engine, start, end)
    stats = {
        r.group_id: {
            "moving_s": r.moving_s or r.elapsed_s,
            "distance_m": r.distance_m,
            "load": loads.get(r.group_id),
            "avg_hr": r.avg_hr,
            "start_utc": _utc_iso(r.start_utc),
            "recorded_twice": True if r.group_id in second else None,
        }
        for r in rows
    }
    for entry in days.values():
        for planned in entry["planned"]:
            for done in planned["done"]:
                done.update(
                    {k: v for k, v in stats.get(str(done["id"]), {}).items() if v is not None}
                )
    # Compliance per done planned session (8-11), as in the week progress: the time done
    # against VibeSynergy's planned time, never intervals.icu's own figure (#111).
    from vibesynergy.query.week_progress import compliance_of

    for entry in days.values():
        for planned in entry["planned"]:
            for done in planned["done"]:
                pct, source = compliance_of(planned.get("planned_s"), done.get("moving_s"))
                done["compliance"], done["compliance_source"] = pct, source
    # A planned multisport is one holder too (#74): the sessions linked by their slot in order
    # (a triathlon, a duathlon, a brick), else a brick run and the day's ride with it.
    from vibesynergy.query import multisport

    for entry in days.values():
        plans = entry["planned"]
        groups = multisport.planned_groups(plans)
        linked = {i for group in groups for i in group}
        runs = [
            i
            for i, p in enumerate(plans)
            if i not in linked
            and plan_q.family(p.get("sport")) == "run"
            and (p.get("brick_part") == "loop" or "brick" in (p.get("title") or "").lower())
        ]
        rides = [
            i
            for i, p in enumerate(plans)
            if i not in linked and plan_q.family(p.get("sport")) == "ride"
        ]
        if runs and rides:
            ride = next((i for i in rides if plans[i].get("brick_part") == "fiets"), rides[0])
            groups.append([ride, runs[0]])
        if groups:
            entry["planned_multisport"] = [
                {
                    "title": multisport.combined_title([plans[i].get("title") for i in group]),
                    "parts": group,
                    "sports": [plan_q.family(plans[i].get("sport")) for i in group],
                    "planned_s": sum(plans[i].get("planned_s") or 0 for i in group),
                }
                for group in groups
            ]
    # A multisport is one holder with its parts: the parts count, the holder does not.
    holders = multisport.parts(
        [
            {
                "id": r.group_id,
                "sport": r.sport,
                "start_utc": r.start_utc,
                "elapsed_s": r.elapsed_s,
                "moving_s": r.moving_s,
            }
            for r in rows
        ]
    )
    part_of = {part: holder for holder, ids in holders.items() for part in ids}
    for entry in days.values():
        for planned in entry["planned"]:
            for done in planned["done"]:
                if str(done["id"]) in part_of:
                    done["part_of"] = part_of[str(done["id"])]
    per_week: dict[str, float] = defaultdict(float)
    summary: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.group_id in holders:
            days[r.local_date.isoformat()].setdefault("multisport", []).append(
                {
                    "id": r.group_id,
                    "name": r.name,
                    "sport": r.sport,
                    "moving_s": r.elapsed_s or r.moving_s,
                    "load": _sum_of(loads, holders[r.group_id]),
                    "parts": holders[r.group_id],
                }
            )
            continue
        seconds = r.moving_s or r.elapsed_s or 0
        monday = r.local_date - timedelta(days=r.local_date.weekday())
        counts = r.group_id not in second
        per_week[monday.isoformat()] += seconds if counts else 0
        week = summary.setdefault(
            monday.isoformat(), {"time_s": 0.0, "load": None, "count": 0, "sports": {}}
        )
        if counts:
            week["time_s"] += seconds
            if r.group_id in loads:  # unknown stays unknown: never a zero
                week["load"] = (week["load"] or 0.0) + loads[r.group_id]
            week["count"] += 1
            fam = plan_q.family(r.sport) or "other"
            sport = week["sports"].setdefault(fam, {"time_s": 0.0, "distance_m": 0.0})
            sport["time_s"] += seconds
            sport["distance_m"] += r.distance_m or 0
        if r.group_id in matched:
            continue
        days[r.local_date.isoformat()]["done"].append(
            {
                "id": r.group_id,
                "part_of": part_of.get(r.group_id),
                "name": r.name,
                "sport": r.sport,
                "moving_s": seconds,
                "distance_m": r.distance_m,
                "load": loads.get(r.group_id),
                "avg_hr": r.avg_hr,
                "recorded_twice": r.group_id in second,
                # Its start (#466): the Day view puts it on the time line.
                "start_utc": _utc_iso(r.start_utc),
            }
        )
    # A brick done as a separate ride and run (no Garmin multisport) is one holder too, when
    # both planned parts were done; it adds nothing to the totals.
    for key, entry in days.items():
        for brick in entry.get("planned_multisport") or []:
            done_ids = []
            for i in brick["parts"]:
                found = [str(d["id"]) for d in entry["planned"][i]["done"] if d.get("id")]
                done_ids += found[:1]
            if len(done_ids) < len(brick["parts"]) or any(d in part_of for d in done_ids):
                continue
            entry.setdefault("multisport", []).append(
                {
                    "id": None,
                    "name": brick["title"],
                    "sport": "brick" if brick["sports"] == ["ride", "run"] else "multisport",
                    "moving_s": sum(stats.get(d, {}).get("moving_s") or 0 for d in done_ids),
                    "load": _sum_of(loads, done_ids),
                    "parts": done_ids,
                    "from_plan": True,
                    "date": key,
                }
            )
    weeks = []
    plan_id = plan_model.leading_plan(engine)
    mondays = (start - timedelta(days=start.weekday()), end)
    rows_of = plan_model.week_rows(engine, plan_id, *mondays)[0] if plan_id else []
    plan_weeks = {str(r["date"]): r for r in rows_of}
    away = races_q.away_weeks(engine, *mondays) if plan_weeks else set()
    for week in view.get("weeks") or []:
        note = week.get("note") or {}
        own = plan_weeks.get(str(week.get("start"))) or {}
        weeks.append(
            {
                "start": week.get("start"),
                "end": week.get("end"),
                "title": note.get("title"),
                # The plan's own week in parts: the page says them in the athlete's language.
                **{k: own.get(k) for k in ("number", "phase", "kind", "hours_label")},
                "hours": round(sum(own["hours"].values()), 2) if own.get("hours") else None,
                "away": bool(own) and own["date"] in away,
                "note": note.get("text"),
                "targets": [
                    {
                        "title": t.get("title"),
                        "family": t.get("family"),
                        "time_s": t.get("time_s"),
                        **week_goals.within(t),
                        "done_s": t.get("done_s"),
                    }
                    for t in week.get("targets") or []
                ],
                "done_s": per_week.get(str(week.get("start")), 0.0),
            }
        )
    # Planned per discipline and week, without optional sessions; the week
    # target per discipline when the plan has one.
    from vibesynergy.query import horizon

    planned_by_week: dict[str, dict[str, dict[str, float]]] = defaultdict(
        lambda: defaultdict(lambda: {"time_s": 0.0, "distance_m": 0.0, "optional_s": 0.0})
    )
    for day in days.values():
        d = date.fromisoformat(day["date"])
        week_key = (d - timedelta(days=d.weekday())).isoformat()
        for p in day["planned"]:
            fam = plan_q.family(p.get("sport")) or "other"
            if horizon.optional(p.get("title")):
                planned_by_week[week_key][fam]["optional_s"] += p.get("planned_s") or 0.0
                continue
            planned_by_week[week_key][fam]["time_s"] += p.get("planned_s") or 0.0
            planned_by_week[week_key][fam]["distance_m"] += p.get("distance_m") or 0.0
    week_targets = {
        str(w["start"]): {t["family"]: week_goals.own_s(t) for t in w["targets"] if t.get("time_s")}
        for w in weeks
    }
    week_goal: dict[str, int] = {}
    for k in sorted(set(planned_by_week) | set(week_targets)):
        fams = planned_by_week.get(k, {})
        targets = week_targets.get(k, {})
        zero = {"time_s": 0.0, "optional_s": 0.0}
        week_goal[k] = round(
            sum(
                week_progress.goal_s_of(
                    targets.get(f), fams.get(f, zero)["time_s"], fams.get(f, zero)["optional_s"]
                )
                for f in set(fams) | set(targets)
            )
        )
    races = [
        {
            "date": str(r.get("date"))[:10],
            "title": r.get("title"),
            "priority": r.get("priority"),
            "id": r.get("race_id"),
            # Its own sport (#424 sport addendum): the calendar shows its icon.
            "sport": r.get("item_sport"),
        }
        for r in view.get("races") or []
        if start.isoformat() <= str(r.get("date"))[:10] <= end.isoformat()
    ]
    # The other events of these days (#424), each with the id that opens its item sheet, its
    # kind (a note looks quieter), its sport (an icon), start time and whether it comes from
    # RunSynergy: one date of a repeating event carries its occurrence id (``<series>@<date>``).
    events = [
        {
            "date": e["date"].isoformat(),
            "end": (e.get("extra") or {}).get("end"),
            "title": e.get("title"),
            "id": e.get("source_id"),
            "kind": e.get("event_kind"),
            "sport": e.get("item_sport"),
            "start_time": e.get("event_start"),
            # How long it lasts (#466): its height on the Day view's time line.
            "duration_min": (e.get("extra") or {}).get("duration_min"),
            "runsynergy": e.get("runsynergy", False),
            # His RunSynergy role in it (athlete or trainer) and where it came from (#424
            # phase c; an icon in the calendar). Phase d stores the origin on every item.
            "rs_role": e.get("rs_role"),
            "origin": item_origin(e.get("origin"), runsynergy=e.get("runsynergy", False)),
            # The planned session that is its workout (#424 phase d2), or that the plan made
            # of this fixed moment: the calendar shows that session once, as this item.
            "workout_id": (e.get("session") or {}).get("session_id"),
            # Or what became of that session: skipped, or moved to another day.
            "away": (e.get("extra") or {}).get("away"),
        }
        for e in races_q.event_rows(engine, start, end, today)
    ]
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "today": today.isoformat(),
        "editable": editable,
        "horizon_end": horizon_end.isoformat() if horizon_end else None,
        "days": list(days.values()),
        "weeks": weeks,
        "week_done": {k: round(v) for k, v in per_week.items()},
        "week_summary": {
            k: {
                **v,
                "time_s": round(v["time_s"]),
                "load": None if v["load"] is None else round(v["load"]),
                "sports": {
                    f: {"time_s": round(x["time_s"]), "distance_m": round(x["distance_m"])}
                    for f, x in v["sports"].items()
                },
            }
            for k, v in summary.items()
        },
        "week_planned": {
            k: {
                f: {
                    "time_s": round(x["time_s"]),
                    "distance_m": round(x["distance_m"]),
                    "target_s": week_targets.get(k, {}).get(f),
                }
                for f, x in fams.items()
            }
            for k, fams in planned_by_week.items()
        },
        # The week's planned total, by the one rule in week_progress.goal_s_of (#424 phase c):
        # the same figure as the total row of "plan against done".
        "week_goal_s": week_goal,
        "races": races,
        "events": events + _block_end(engine, start, end, data_dir),
    }
