"""The whole training plan for the Training plan page (read-only).

Weeks come from VibeSynergy's own plan (``plan_model.week_rows``) and only from there
(#111). The plan horizon (``prefs.horizon_days``, 9 days by default) lists the plan workouts
in full. Races are VibeSynergy's own race
list (``races``), as in ``plan``.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window
from vibesynergy.query import plan as plan_q
from vibesynergy.store.schema import activity_unified

# The kind of week, from the note title, in the plan's own words (Dutch or English).
_KINDS = (
    ("recovery", ("herstel", "recovery", "rest")),
    ("taper", ("taper",)),
    ("race", ("race",)),
    ("load", ("laad", "load", "build week")),
)
_NUMBER = re.compile(r"\b(?:wk|week)\s*(\d+)\b", re.IGNORECASE)


def week_kind(text: str | None) -> str | None:
    """load / recovery / race / taper from a part such as ``herstelweek``."""
    lowered = (text or "").casefold()
    return next((kind for kind, words in _KINDS if any(w in lowered for w in words)), None)


def parse_title(title: str | None) -> dict[str, Any]:
    """``Wk 7 · Base 1 · raceweek · ~6u`` -> number 7, phase Base 1, kind race, hours ~6u."""
    parts = [part.strip() for part in re.split(r"\s[·|]\s", title or "") if part.strip()]
    number = None
    if parts and (match := _NUMBER.search(parts[0])):
        number = int(match.group(1))
        parts = parts[1:]
    kind = None
    kind_index = None
    # The part that names the week ("herstelweek") wins over a phase called "Herstel".
    ranked = sorted(enumerate(parts), key=lambda pair: "week" not in pair[1].casefold())
    for index, part in ranked:
        if found := week_kind(part):
            kind, kind_index = found, index
            break
    phase = parts[0] if parts and kind_index != 0 and not parts[0].startswith("~") else None
    hours = next((p for p in parts if p.startswith("~")), None)
    return {"number": number, "phase": phase, "kind": kind, "hours_label": hours}


def overview(engine: Engine, today: date, upcoming_days: int | None = None) -> dict[str, Any]:
    """The plan page's plan; ``upcoming_days`` is the plan horizon (the one setting, #229)."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_model, week_goals

    monday = today - timedelta(days=today.weekday())
    # VibeSynergy's plan and races only (#111): never intervals.icu's notes, targets or races.
    own = plan_model.leading_plan(engine)
    week_notes, week_targets = plan_model.week_rows(engine, own) if own else ([], [])
    notes = {row["date"]: row for row in week_notes}
    targets: dict[date, list[dict]] = defaultdict(list)
    for row in week_targets:
        targets[row["date"]].append(row)
    mondays = sorted(set(notes) | set(targets))
    done = _done(engine, mondays, today)
    from vibesynergy.query import races as own_races

    away = own_races.away_weeks(engine, mondays[0], mondays[-1]) if mondays else set()
    weeks = []
    for start in mondays:
        note = notes.get(start)
        # The plan keeps the week's number, phase and kind.
        parsed = (
            {key: note[key] for key in ("number", "phase", "kind", "hours_label")}
            if note
            else parse_title(None)
        )
        goals = []
        for row in targets.get(start, []):
            fam = plan_q.family(row.get("type"))
            goal = row.get("targets") or {}
            time_s = goal.get("time_target")
            goals.append(
                {
                    "sport": plan_q._SPORT.get(fam or "", row.get("type")),
                    "family": fam,
                    "title": row.get("name"),
                    "time_s": float(time_s) if isinstance(time_s, (int, float)) else None,
                    **week_goals.within(row),
                    "done_s": round(done.get((start, fam), 0.0), 1) if start <= today else None,
                }
            )
        planned = week_goals.total_s(goals)
        weeks.append(
            {
                "start": str(start),
                "end": str(start + timedelta(days=6)),
                "title": note.get("name") if note else None,
                "text": note.get("description") if note else None,
                **parsed,
                **({"away": True} if start in away else {}),
                "targets": goals,
                "time_s": round(planned, 1) if planned else None,
                "done_s": round(sum(g["done_s"] or 0 for g in goals), 1)
                if start <= today and goals
                else None,
                "when": "current" if start == monday else "past" if start < monday else "future",
            }
        )
    phases: list[dict[str, Any]] = []
    for week in weeks:
        if phases and phases[-1]["phase"] == week["phase"]:
            phases[-1]["end"] = week["end"]
            phases[-1]["weeks"].append(week["number"])
        else:
            phases.append(
                {
                    "phase": week["phase"],
                    "start": week["start"],
                    "end": week["end"],
                    "weeks": [week["number"]],
                }
            )
    end = today + timedelta(days=(upcoming_days or prefs.HORIZON_DEFAULT) - 1)
    calendar = plan_q.plan(engine, Window(today, end), today, include_sync_status=False)
    return {
        "today": str(today),
        "plan_start": calendar["plan_start"],
        "plan_source": calendar["plan_source"],
        "races": [
            plan_q._event_row(race, today)  # pyright: ignore[reportPrivateUsage]
            for race in own_races.rows(engine, today, since=today)
        ],
        "phases": phases,
        "weeks": weeks,
        "current_week": next((w["start"] for w in weeks if w["when"] == "current"), None),
        "upcoming": {
            "start": str(today),
            "end": str(end),
            "days": (end - today).days + 1,
            "items": [_session(i) for i in calendar["items"] if i["kind"] in plan_q.TRAINING_KINDS],
            # Skipped sessions of these days, with Put back (#330).
            "skipped": plan_model.skipped_sessions(engine, today, end, today),
        },
    }


def _session(item: dict[str, Any]) -> dict[str, Any]:
    extra = item.get("extra") or {}
    return {
        "id": f"{item['source']}:{item['source_id']}",
        # VibeSynergy's own session: Plan → Week moves or skips it by this id (#247).
        "session_id": item.get("session_id"),
        "date": item["date"],
        "title": item.get("title"),
        "sport": item.get("sport"),
        "status": item.get("status"),
        "source": item.get("source"),
        "in_plan": item.get("in_plan", True),
        "duration_s": plan_q.planned_duration_s(item),
        "distance_m": plan_q.planned_distance_m(item),
        "description": extra.get("description"),
        "done_by": (item.get("done_by") or [None])[0],
    }


def _done(engine: Engine, mondays: list[date], today: date) -> dict[tuple[date, str | None], float]:
    if not mondays or mondays[0] > today:
        return {}
    from vibesynergy.query import training  # imports this module

    last = min(mondays[-1] + timedelta(days=6), today)
    second = training.second_records(engine, mondays[0], last)
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity_unified.c.local_date,
                activity_unified.c.sport,
                activity_unified.c.moving_s,
                activity_unified.c.elapsed_s,
            ).where(
                activity_unified.c.local_date.between(mondays[0], last),
                activity_unified.c.kind.is_distinct_from("coaching"),
                activity_unified.c.group_id.not_in(second),
            )
        ).all()
    out: dict[tuple[date, str | None], float] = defaultdict(float)
    for day, sport, moving_s, elapsed_s in rows:
        out[(day - timedelta(days=day.weekday()), plan_q.family(sport))] += float(
            moving_s or elapsed_s or 0
        )
    return out
