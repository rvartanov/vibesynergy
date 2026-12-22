"""What the athlete cannot use (#256): items switched off, or away for a period.

Stored in the plan builder settings (``equipment``): ``{"off": [item], "away": [{"item",
"from", "to"}]}``. An item never touched is available. The items are the knowledge base's
(``[swim_drills] equipment``, the workout method); a drill that needs one the athlete cannot
use on the session's date takes the method's ``plain`` cue (``swim_drills``).
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from typing import Any

# The same form as a knowledge-base id; an input limit for the two lists.
_ITEM = re.compile(r"^[a-z0-9_]{2,40}$")
MAX_ENTRIES = 40


def _item(value: Any) -> str:
    if not isinstance(value, str) or not _ITEM.match(value):
        raise ValueError("plan_builder.equipment: an item id such as fins")
    return value


def validate(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) - {"off", "away"}:
        raise ValueError("plan_builder.equipment: {off: [item], away: [{item, from, to}]}")
    out: dict[str, Any] = {}
    for key, entries in value.items():
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
            raise ValueError(f"plan_builder.equipment.{key}: at most {MAX_ENTRIES}")
        if key == "off":
            out[key] = list(dict.fromkeys(_item(x) for x in entries))
            continue
        periods = []
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"item", "from", "to"}:
                raise ValueError("plan_builder.equipment.away: item, from and to")
            start = date.fromisoformat(str(entry["from"]))
            end = date.fromisoformat(str(entry["to"]))
            if end < start:
                raise ValueError("plan_builder.equipment.away: to is before from")
            periods.append(
                {"item": _item(entry["item"]), "from": start.isoformat(), "to": end.isoformat()}
            )
        out[key] = periods
    return out


def unavailable(choice: dict[str, Any], day: date) -> set[str]:
    """The items the athlete cannot use on ``day``."""
    iso = day.isoformat()
    away = {p["item"] for p in choice.get("away") or [] if p["from"] <= iso <= p["to"]}
    return away | set(choice.get("off") or [])


def athlete(method: Any, data_dir: Any) -> Any:
    """``method`` as this athlete can carry it out (``workout_library.render``)."""
    from vibesynergy.query import plan_builder

    if data_dir is None:
        return method
    return replace(method, equipment=plan_builder.chosen_settings(data_dir).get("equipment") or {})
