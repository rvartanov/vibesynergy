"""The drawings of exercises under an answer in the chat (#1046). The AI coach names the
exercises; the portal draws them from the exercise library, so a drawing always belongs to
the exercise it stands next to."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import exercise_library, exercise_pictures

TOOL = "chat_exercises_show"
MAX_EXERCISES = 15
DEFINITION: dict[str, Any] = {
    "name": TOOL,
    "description": (
        "Show drawings under your answer when you explain or list exercises. exercises: "
        "names or library ids."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"exercises": {"type": "array", "items": {"type": "string"}}},
        "required": ["exercises"],
        "additionalProperties": False,
    },
}


def show(engine: Engine, data_dir: Path | None, args: dict[str, Any], item: dict[str, Any]) -> str:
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
