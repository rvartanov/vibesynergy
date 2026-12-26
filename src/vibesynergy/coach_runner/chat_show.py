"""What the AI coach shows under an answer in the chat (#1046, #1049): a part of the app, as it
stands on its own page (a week, a month, a day with its workouts, activities, one activity, a
night, the check-in, a form to add a measurement or an activity, exercises with their
drawings), or a button to a page. The AI coach names the part; the portal draws it with the page's
own components from the stored data, so nothing shown is written by the model."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import exercise_library, exercise_pictures, thresholds, views

TOOL = "chat_show"
# Pages shown as they are, by their tab id.
WHOLE = ("zones", "gear", "lab", "form", "bests", "progress", "events")
PARTS = (
    "week",
    "month",
    "day",
    "activities",
    "activity",
    "night",
    "checkin",
    "measurement",
    "add_activity",
    "threshold",
    *WHOLE,
    "setup",
    "exercises",
    "page",
)
MAX_EXERCISES = 15
MAX_DAYS = 31  # of activities in one answer; more is the page's work
# The pages a button can open: the tabs of the app's menu (nav.js, by tab id) and the settings.
_MENU = """dashboard diary schedule events builder progress activities form bests zones workouts
    routes gear recovery body injuries lab coach chats memory log settings"""
PAGES = tuple(_MENU.split())
DEFINITION: dict[str, Any] = {
    "name": TOOL,
    "description": (
        "Show a part under your answer. activities: date to end; activity: id; "
        "page: button; setup: first steps"
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "part": {"enum": list(PARTS)},
            "date": {"type": "string"},
            "end": {"type": "string"},
            "id": {"type": "string"},
            "exercises": {"type": "array", "items": {"type": "string"}},
            "page": {"type": "string"},
        },
        "required": ["part"],
        "additionalProperties": False,
    },
}


def _day(value: Any, default: date) -> date:
    if value in (None, ""):
        return default
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("give a date as YYYY-MM-DD") from None


def show(
    engine: Engine, data_dir: Path | None, args: dict[str, Any], item: dict[str, Any], today: date
) -> str:
    """``item`` gets what to draw, with fixed dates: an old answer keeps showing the days it was
    about. ValueError says what cannot be shown."""
    part = args.get("part")
    if part not in PARTS:
        raise ValueError("part is one of: " + ", ".join(PARTS))
    if part == "exercises":
        return exercises(engine, data_dir, args, item)
    result: dict[str, Any] = {"kind": "part", "part": part}
    if part == "page":
        if args.get("page") not in PAGES:
            raise ValueError("page is one of: " + ", ".join(PAGES))
        result["page"] = args["page"]
    elif part == "activity":
        if not isinstance(args.get("id"), str):
            raise ValueError("give the id of the activity")
        result["id"] = views.resolve_activity(engine, args["id"])
    elif part in (*WHOLE, "setup"):
        pass
    elif part in ("checkin", "measurement", "add_activity"):  # to fill in now
        result["date"] = str(today)
    elif part == "threshold":  # these ones: an old answer keeps showing what became of them
        result["ids"] = thresholds.open_proposals(engine)
        if not result["ids"]:
            raise ValueError("no threshold proposal is open; show the page zones")
    else:
        day = _day(args.get("date"), today)
        result["date"] = str(day)
        if part == "activities":
            end = _day(args.get("end"), day)
            if not day <= end <= day + timedelta(days=MAX_DAYS - 1):
                raise ValueError(f"date to end is at most {MAX_DAYS} days; else show the page")
            result["end"] = str(end)
    item["result"] = result
    return json.dumps({"shown": result, "where": "under your answer"})


def exercises(
    engine: Engine, data_dir: Path | None, args: dict[str, Any], item: dict[str, Any]
) -> str:
    """``item`` gets which exercises to draw; the AI coach reads which it could not show.
    ValueError when there is none to show."""
    given = args.get("exercises")
    asked = (
        [e for e in given if isinstance(e, str) and e.strip()] if isinstance(given, list) else []
    )
    if not 1 <= len(asked) <= MAX_EXERCISES:
        raise ValueError(f"give 1 to {MAX_EXERCISES} exercises")
    library = exercise_library.load(engine)
    sets = exercise_pictures.shown(data_dir)
    shown: list[str] = []
    bare: list[str] = []
    unknown: list[str] = []
    for name in asked:
        found = exercise_library.find(library, name)
        if found is None:
            unknown.append(name)
        elif found not in shown:
            shown.append(found)
            if not exercise_pictures.pictures(sets, found, None):
                bare.append(found)
    if not shown:
        raise ValueError(
            "None of these is in the exercise library. It has: " + ", ".join(library.entries)
        )
    item["result"] = {"kind": "exercises", "ids": shown}
    out: dict[str, Any] = {"shown": shown, "where": "under your answer"}
    if bare:
        out["no_drawing"] = bare
    if unknown:
        out["not_in_library"] = unknown
        out["library"] = list(library.entries)
    return json.dumps(out, ensure_ascii=False)
