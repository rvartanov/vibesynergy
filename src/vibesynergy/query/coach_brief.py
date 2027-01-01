"""Compact coach reads: one day, and one Monday-to-Sunday week.

The portal and these tools share ``dashboard``, ``plan``, ``daily_coach`` and the diary.
The payload stays small enough that "how should I train today?" is one call.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.mcp.identity import current_connection
from vibesynergy.query import (
    coach,
    coach_workouts,
    dashboard,
    journal,
    plan_match,
    planning,
    training,
    week_progress,
    workouts,
)
from vibesynergy.query import plan as plan_q
from vibesynergy.query.coach_retract import not_retracted
from vibesynergy.query.daily_coach import fixed_safety_summary
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import activity_unified, coach_decision_log

log = logging.getLogger(__name__)

_RECOVERY = (
    ("hrv.night_avg", "hrv"),
    ("hr.resting", "resting_hr"),
    ("sleep.duration", "sleep"),
    ("recovery.readiness", "readiness"),
)


def _tomorrow(found: Any) -> dict[str, Any] | None:
    return found if isinstance(found, dict) and not found.get("error") else None


def _runsynergy(engine: Engine, day: date) -> dict[str, Any]:
    from vibesynergy.query import runsynergy

    try:
        return {
            "group_trainings": runsynergy.group_trainings(engine, day, day + timedelta(days=7)),
            "results": runsynergy.results(engine, day - timedelta(days=365), day)[:5],
        }
    except Exception:  # the brief never fails on RunSynergy
        return {"group_trainings": [], "results": []}


def _readiness_parts(rt: Runtime, day: date) -> dict[str, Any] | None:
    from vibesynergy.query import readiness_parts, sleep_quality

    try:
        mark = sleep_quality.night(rt.engine, rt.raw, day, rt.settings.timezone)
        return readiness_parts.for_day(rt.engine, day, mark)
    except Exception:  # the brief never fails on the parts of one score
        log.exception("the parts of the readiness could not be read")
        return None


def today_brief(rt: Runtime, day: date) -> dict[str, Any]:
    """What a coach needs for one day. Dates in ``date`` stay ISO; ``date_label`` is for people."""
    engine = rt.engine
    board = dashboard.dashboard(
        engine,
        day,
        timezone=rt.settings.timezone,
        athlete=rt.settings.athlete,
        sources=rt.registry.enabled_ids(),
        gear=workouts.gear(engine, rt.raw, day)["gear"],
        rt=rt,
    )
    diary = journal.day_journal(engine, day)
    checkin = diary.get("checkin") or "missing"
    if isinstance(checkin, dict) and checkin.get("note"):
        checkin = {**checkin, "note": str(checkin["note"])[:280]}
    today_items = [_item(row) for row in board["plan"]["today"]]
    tomorrow = day + timedelta(days=1)
    if day.weekday() == 6:
        # The dashboard week stops on Sunday. Monday is still tomorrow.
        nxt = plan_q.plan(engine, Window(tomorrow, tomorrow), day)
        tomorrow_rows = [
            row
            for row in nxt["items"]
            if row["date"] == str(tomorrow) and row["kind"] in plan_q.TRAINING_KINDS
        ]
    else:
        tomorrow_rows = [row for row in board["plan"]["week"] if row["date"] == str(tomorrow)]
    tomorrow_items = [_item(row) for row in tomorrow_rows]
    race = board.get("next_race")
    phase = (board.get("plan_phase") or {}).get("phase")
    if race:
        race = {**race, "phase": phase}
    supporting = board.get("supporting") or []
    level = board["safety"]["level"]
    safety_text = ""
    if level in ("flag", "refuse"):
        safety_text = fixed_safety_summary(rt, "morning", level, board["safety"].get("rules"))
    warnings = [item["message"] for item in board["attention"] if item.get("area") == "system"]
    verdict = board["verdict"]
    advice = board.get("advice")
    if not isinstance(advice, dict) or advice.get("error"):
        advice = None
    return {
        "date": str(day),
        "date_label": format_user_date(day),
        # RunSynergy group trainings waiting for the athlete: adopting is his choice (portal).
        "group_trainings": [
            {k: g[k] for k in ("session_id", "date", "state", "club", "title", "minutes")}
            for g in board.get("group_trainings") or []
            if isinstance(g, dict) and "session_id" in g
        ],
        # RunSynergy (#166): the trainings of the coming week, with his role (coach: he gives
        # it; runner: he joins it), and his own recent results. No messages: they are private.
        "runsynergy": _runsynergy(rt.engine, day),
        # Consistency layer 1 (#60): plan gaps in the coming two weeks, to fix or explain.
        "plan_checks": _plan_checks(rt.engine, day),
        # What the independent plan review found and still holds (#61): to weigh, not to obey.
        "plan_review": _plan_review(rt.engine, day),
        "checkin": checkin,
        "complaints": [
            {
                "title": item["title"],
                "pain": item.get("latest_pain"),
                "status": item["status"],
            }
            for item in board["injuries"]
        ],
        "pain_today": [
            {
                "title": item["title"],
                "pain": (item.get("pain") or {}).get("pain"),
            }
            for item in diary["injuries"]
            if item.get("pain")
        ],
        "recovery": {
            name: _recovery_row(board["recovery"].get(metric)) for metric, name in _RECOVERY
        },
        "load": {
            "form": board["load"].get("form"),
            "tsb": board["load"].get("tsb"),
            # The form bands the label and the safety rules use (the knowledge base's, #281).
            "form_bands": board["load"].get("form_bands"),
            "acwr": board["load"].get("acwr"),
            # Days of training so far; under four weeks form and load are not judged.
            "history": board["load"].get("history"),
            "ctl": board["load"].get("ctl"),
            "ramp": board["load"].get("ctl_ramp_7d"),
        },
        # The night's sleep check (#100): state ok, suspect, incomplete or bad, why, the
        # athlete's own choice (override) and the metrics that do not count. A night that
        # grew after its first reading (#88) is one of its reasons (rule "updated").
        "sleep_check": (board.get("verdict") or {}).get("sleep_check"),
        # The parts of the morning readiness (#125), each with whether it counts after the
        # night's sleep check; null without them.
        "readiness_parts": _readiness_parts(rt, day),
        # Which readiness reading counts and whether the night was updated later (#88).
        "measurement": (board.get("verdict") or {}).get("measurement"),
        "planned_today": today_items[0] if today_items else None,
        "horizon": _horizon(rt, day),
        "today": today_items,
        "plan_source": board["plan"].get("plan_source"),
        "tomorrow": tomorrow_items,
        "done_recent": _recent(engine, day),
        "race": race,
        "b_race": supporting[0] if supporting else None,
        # The advice every view shows (#89, ``daily_advice``): the AI coach's valid advice
        # when the setting is AI, else the rules' with the reason. ``safety`` below stays
        # the rules' own outcome, which a coach's safety is checked against.
        "verdict": _verdict(advice),
        "advice": advice,
        # Tomorrow's advice once the evening run wrote it (#138), as on the start page.
        "advice_tomorrow": _tomorrow(board.get("advice_tomorrow")),
        "attention": [
            {"level": item["level"], "area": item["area"], "message": item["message"]}
            for item in board["attention"][:12]
        ],
        # The rules' safety outcome (the fallback, #88): level, colour, the rules that fired
        # and each one's reason, plus measurement notes that explain a number.
        "safety": {
            "level": level,
            "colour": verdict["level"],
            "rules": board["safety"]["rules"],
            "reasons": verdict.get("signals") or [],
            "notes": verdict.get("notes") or [],
            "text": safety_text,
            # Per sport and per complaint (#328): the sports a complaint rests (stricter
            # than the day), today's sessions in them, and why, what stays fine and what
            # must be true to resume.
            "sports": board["safety"].get("sports") or {},
            "restricted_sessions": _restricted_sessions(board["safety"], today_items),
            "restrictions": board["safety"].get("restrictions") or [],
        },
        "coach_entries": _coach_entries(rt),
        "warnings": warnings,
    }


def _restricted_sessions(floor: dict[str, Any], items: list[dict[str, Any]]) -> list[str]:
    """Titles of today's sessions whose sport a complaint rests (#328)."""
    from vibesynergy.query import safety_floor

    if not floor.get("sports"):
        return []
    return [
        str(item["title"])
        for item in items
        if item.get("title")
        and item.get("status") not in ("done", "changed")
        and safety_floor.sport_level(floor, item.get("sport")) == "refuse"
    ]


def _verdict(advice: dict[str, Any] | None) -> dict[str, Any] | None:
    """The short verdict: the current advice's colour, level, words and source."""
    if advice is None:
        return None
    return {
        "level": advice["level"],
        "safety_level": advice["safety_level"],
        "headline": advice["headline"],
        "advice": advice["advice"],
        "reasons": advice["reasons"],
        "source": advice["source"],
        "mode": advice["mode"],
        "fallback": (advice.get("fallback") or {}).get("reason"),
        "updating": (advice.get("updating") or {}).get("kind"),
    }


def week_brief(rt: Runtime, start: date, end: date, today: date) -> dict[str, Any]:
    """Monday to Sunday, planned against what was done, plus open proposals."""
    calendar = plan_q.plan(rt.engine, Window(start, end), today)
    sessions = [
        _week_session(item) for item in calendar["items"] if item["kind"] in plan_q.TRAINING_KINDS
    ]
    weeks = calendar.get("weeks") or []
    this_week = next((w for w in weeks if w["start"] == str(start)), None)
    counts = planning.session_loads(
        rt.engine, today, athlete=rt.settings.athlete, parquet=rt.parquet
    )
    progress = week_progress.week_progress(
        rt.engine, start, today, plan=calendar, raw=rt.raw, load_of=counts
    )
    # The targets' time done is the dashboard's (8-11): a training you gave that is in the
    # plan counts. The plan layer left all coaching out, so the coach said "running an hour
    # short" while the dashboard said on target.
    by_family = {s["family"]: s for s in (progress or {}).get("sports") or []}
    targets = []
    for target in (this_week or {}).get("targets") or []:
        same = by_family.get(target.get("family"))
        if same is not None:
            target = {
                **target,
                "done_s": same["done_s"],
                "done_distance_m": same.get("done_distance_m"),
                # The goal without optional sessions, as the dashboard measures it.
                "goal_s": same.get("goal_s"),
                "optional_s": same.get("optional_s"),
            }
        targets.append(target)
    return {
        "start": str(start),
        "end": str(end),
        "plan_source": calendar.get("plan_source"),
        "items": sessions,
        "totals": _totals(sessions),
        "note": (this_week or {}).get("note"),
        "targets": targets,
        "race": calendar.get("next_race"),
        # Per sport: target, done, still planned; per workout planned against actual.
        "progress": progress,
    }


def _item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"{row.get('source')}:{row.get('source_id')}",
        "source": row.get("source"),
        "in_plan": row.get("in_plan", True),
        "title": row.get("title"),
        "sport": row.get("sport"),
        "date": row.get("date"),
        "owner": row.get("ownership"),
        "editable": bool(row.get("write_authority")),
        "status": row.get("status"),
        "intensity": plan_q.planned_intensity(row),
        "distance_m": plan_q.planned_distance_m(row),
        "duration_s": plan_q.planned_duration_s(row),
        # Planned against done by content (#116): a changed session is not done as planned.
        **plan_match.for_coach(row),
    }


def _week_session(item: dict[str, Any]) -> dict[str, Any]:
    match = (item.get("done_by") or [None])[0]
    extra = item.get("extra") or {}
    ascent = extra.get("ascent_m")
    if ascent is None:
        ascent = extra.get("elevationGain")
    matched = None
    if match:
        matched = {
            "id": match.get("id"),
            "name": match.get("name"),
            "duration_s": match.get("moving_s") or match.get("elapsed_s"),
            "distance_m": match.get("distance_m"),
            "ascent_m": match.get("ascent_m"),
        }
    return {
        "id": f"{item.get('source')}:{item.get('source_id')}",
        "source": item.get("source"),
        "in_plan": item.get("in_plan", True),
        "date": item.get("date"),
        "title": item.get("title"),
        "sport": item.get("sport"),
        "duration_s": plan_q.planned_duration_s(item),
        "distance_m": plan_q.planned_distance_m(item),
        "ascent_m": ascent,
        "intensity": plan_q.planned_intensity(item),
        "status": item.get("status"),
        "matched": matched,
        **plan_match.for_coach(item),
    }


def _totals(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    def _sum(key: str, actual: bool) -> float | None:
        total = 0.0
        seen = False
        for session in sessions:
            if actual:
                if session["status"] not in ("done", "changed") or not session.get("matched"):
                    continue
                value = (session["matched"] or {}).get(key)
            else:
                value = session.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                total += float(value)
                seen = True
        if not seen:
            return None
        return round(total, 1)

    return {
        "sessions": len(sessions),
        "done": sum(session["status"] == "done" for session in sessions),
        "changed": sum(session["status"] == "changed" for session in sessions),
        "missed": sum(session["status"] == "missed" for session in sessions),
        "distance_m": {
            "planned": _sum("distance_m", False),
            "completed": _sum("distance_m", True),
        },
        "duration_s": {
            "planned": _sum("duration_s", False),
            "completed": _sum("duration_s", True),
        },
        "ascent_m": {"planned": _sum("ascent_m", False), "completed": _sum("ascent_m", True)},
    }


def _recent(engine: Engine, day: date) -> list[dict[str, Any]]:
    start = day - timedelta(days=2)
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity_unified.c.local_date,
                activity_unified.c.name,
                activity_unified.c.sport,
                activity_unified.c.distance_m,
                activity_unified.c.moving_s,
                activity_unified.c.ascent_m,
                activity_unified.c.group_id,
                activity_unified.c.sources,
            )
            .where(
                activity_unified.c.local_date.between(start, day),
                activity_unified.c.kind.is_distinct_from("coaching"),
            )
            .order_by(activity_unified.c.local_date.desc())
            .limit(12)
        ).all()
    second = training.second_records(
        engine, start, day, activity_unified.c.kind.is_distinct_from("coaching")
    )
    laps = plan_match.laps_for(engine, [{"id": r.group_id, "sources": r.sources} for r in rows])
    return [
        {
            "id": row.group_id,
            "date": str(row.local_date),
            "name": row.name,
            "sport": row.sport,
            "distance_m": row.distance_m,
            "duration_s": row.moving_s,
            "ascent_m": row.ascent_m,
            # The second record of a session: it is in no total.
            **({"recorded_twice": True} if row.group_id in second else {}),
            **_step_laps(laps.get(row.group_id) or []),
        }
        for row in rows
    ]


def _step_laps(laps: list[dict[str, Any]]) -> dict[str, Any]:
    """The laps of an activity that followed a structured workout on the watch, each with
    the step it belongs to (#125). Without steps there is nothing extra: auto laps would
    only make the brief longer; ``vibesynergy_activity`` has them."""
    if all(lap["step"] is None for lap in laps):
        return {}
    return {
        "laps": [
            {
                "step": lap["step"],
                "type": lap["type"],
                "duration_s": lap["seconds"],
                "distance_m": lap["distance_m"],
                "avg_hr": lap["hr"],
                "avg_power": lap["power"],
                "avg_speed": lap["speed"],
            }
            for lap in laps
        ]
    }


def _usual_words(block: dict[str, Any] | None) -> str | None:
    if not block or block.get("baseline_std") is None or block.get("value") is None:
        return None
    low = round((block["baseline_mean"] - block["baseline_std"]) * 10) / 10
    high = round((block["baseline_mean"] + block["baseline_std"]) * 10) / 10
    value = round(block["value"] * 10) / 10
    if value < low:
        return "below usual"
    if value > high:
        return "above usual"
    return "usual"


def _recovery_row(block: dict[str, Any] | None) -> dict[str, Any]:
    if not block:
        return {"words": None, "value": None, "usual": None}
    return {
        "words": _usual_words(block),
        "value": block.get("value"),
        "usual": block.get("baseline_mean"),
    }


RUNNER_AUTHOR = "client:coach-runner"  # coach_runner.runner.RUNNER_AUTHOR


def _coach_entries(rt: Runtime) -> list[dict[str, Any]]:
    author = current_connection().author
    with rt.engine.connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                select(coach_decision_log)
                .where(
                    coach_decision_log.c.subject_id == 1,
                    # The coach is one role with two doors: over MCP (the caller) and the API
                    # runner inside VibeSynergy (11-11: an MCP coach missed the runner's reports).
                    coach_decision_log.c.author.in_((author, RUNNER_AUTHOR)),
                    coach_decision_log.c.entry_type.in_(tuple(coach_workouts.COACH_ENTRY_TYPES)),
                    not_retracted(),
                )
                .order_by(coach_decision_log.c.id.desc())
                .limit(3)
            ).mappings()
        ]
    if not rows:
        return []
    snap = coach.snapshot(rt.engine, timezone=rt.settings.timezone)
    out = []
    for row in rows:
        entry = coach_workouts.coach_row(row)
        text = entry.get("text") or ""
        summary, _, caveat = text.partition("\n")
        out.append(
            {
                "entry_type": entry.get("entry_type"),
                "for_date": entry.get("for_date"),
                "summary": summary[:400],
                "caveat": caveat[:200] or None,
                "freshness": coach_workouts.coach_entry_freshness(entry, snap, rt),
                "at": entry.get("at"),
            }
        )
    return out


def _horizon(rt: Runtime, day: date) -> dict[str, Any] | None:
    """The plan horizon guard for the coach: missing or doubled sessions on Garmin."""
    from vibesynergy.query import horizon

    return horizon.for_runtime(rt, day)


def _plan_review(engine, day) -> list[dict]:
    from vibesynergy.query import plan_review

    try:
        return plan_review.for_coach(engine, day)
    except Exception:  # the brief must still answer
        return []


def _plan_checks(engine, day) -> list[dict]:
    from vibesynergy.query import plan_lint

    try:
        found = plan_lint.upcoming(engine, day)
    except Exception:  # the brief must still answer
        return []
    return [
        {k: f[k] for k in ("date", "session_id", "name", "code", "rule", "message")} for f in found
    ]
