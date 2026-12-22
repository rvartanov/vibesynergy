"""What the athlete cannot use (#256): items switched off, or away for a period.

Stored in the plan builder settings (``equipment``): ``{"off": [item], "away": [{"item",
"from", "to"}]}``. An item never touched is available. The items are the knowledge base's
(``[swim_drills] equipment`` and ``[strength_kit] equipment``, the workout method); a drill
that needs one the athlete cannot use on the session's date takes the method's ``plain`` cue
(``swim_drills``), a strength exercise the method's substitute (``fit_exercises``).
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


def _fitting(
    exercise: dict[str, Any], needs: dict[str, Any], off: set[str]
) -> dict[str, Any] | None:
    """``exercise`` when the athlete can do it, else the first substitute down the method's
    line that they can, with its own repetitions and rest and the exercise's sets."""
    seen: set[str] = set()
    now = exercise
    while (need := needs.get(now["code"])) and set(need["any"]) <= off:
        seen.add(now["code"])
        swap = need.get("instead")
        if swap is None or swap["code"] in seen:
            return None
        now = {k: exercise[k] for k in ("sets", "rest_s") if k in exercise} | swap
    return now


def fit_exercises(
    exercises: list[dict[str, Any]], kit: dict[str, Any], off: set[str]
) -> tuple[list[dict[str, Any]], list[tuple[Any, Any]]]:
    """A strength workout's exercises with what the athlete can use (``[strength_kit]``), and
    per change the label before and after (after None: left out, because the method names no
    substitute or it is in the workout already)."""
    fitted = [_fitting(x, kit["needs"], off) for x in exercises]
    codes = {x["code"] for x, new in zip(exercises, fitted, strict=True) if new is x}
    kept: list[dict[str, Any]] = []
    changed: list[tuple[Any, Any]] = []
    for old, new in zip(exercises, fitted, strict=True):
        if new is old:
            kept.append(old)
        elif new is None or new["code"] in codes:
            changed.append((old.get("label"), None))
        else:
            codes.add(new["code"])
            kept.append(new)
            changed.append((old.get("label"), new["label"]))
    return kept, changed


def touched(text: str) -> bool:
    """Whether a workout's text says it was fitted to the equipment (``workout_line``)."""
    from vibesynergy.i18n import LANGUAGES, Translator

    return any(
        Translator(lang)("Fits what you can use: {what}.", what="\n").split("\n")[0] in text
        for lang in LANGUAGES
    )


def refit(sessions: list[dict[str, Any]], method: Any) -> list[dict[str, Any]]:
    """A built week with every strength session and technique swim written again for the day
    it ended up on: the builder moves and eases sessions after it wrote them, and an item can
    be away on the one day and not on the other."""
    from vibesynergy.query import workout_library

    if method is None or not method.equipment.get("away"):
        return sessions
    out = []
    for s in sessions:
        found = workout_library.template(str(s.get("template") or ""), method)
        if s.get("fixed") or found is None:
            out.append(s)
            continue
        if found.sport == "strength" or found.id == "swim_technique":
            done = workout_library.render(
                found.id,
                method.lang,
                method,
                on=date.fromisoformat(s["date"]),
                **(s.get("params") or {}),
            )
            s = {**s, "description": done["text"]}
        out.append(s)
    return out


def workout_line(changed: list[tuple[Any, Any]], lang: str) -> str:
    """The workout's own words about what the equipment changed, in its language."""
    from vibesynergy.i18n import Translator
    from vibesynergy.query.workout_method import word

    tr = Translator(lang)
    parts = [
        tr("{new} instead of {old}", new=word(new, lang), old=word(old, lang))
        for old, new in changed
        if new is not None
    ]
    if left_out := [word(old, lang) for old, new in changed if new is None]:
        parts.append(tr("without {what}", what=", ".join(left_out)))
    return tr("Fits what you can use: {what}.", what="; ".join(parts))


def athlete(method: Any, data_dir: Any) -> Any:
    """``method`` as this athlete can carry it out (``workout_library.render``)."""
    from vibesynergy.query import plan_builder

    if data_dir is None:
        return method
    return replace(method, equipment=plan_builder.chosen_settings(data_dir).get("equipment") or {})
