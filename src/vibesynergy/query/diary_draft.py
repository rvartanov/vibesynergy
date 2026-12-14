"""A draft of a diary entry or a calendar item from the athlete's own words (#463, the
say-it box on Today and in Quick add).

The AI coach reads one short text and proposes a draft: a diary note with tags, a complaint
(what hurts, where, when), an illness, or a calendar item (a training to plan, an activity
already done, a race or event, a calendar note). The draft is only a proposal for the
portal's card; the athlete reads it and saves it with one tap. Nothing is stored here.

The rules the draft follows, kept in code because they protect the data:

- only known values pass (tags, body parts, sides, timings, illnesses); anything else is left
  out, so a wrong guess can never reach the log as a free-form value;
- a pain score is never part of a draft: how much it hurts is the athlete's to choose;
- an unknown field stays empty (``None``), never a guess;
- done or planned follows the date when the date says it: a day before today is an activity
  that was done, a day after today a training that is planned; only today is the model's
  reading.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from vibesynergy.query import item_sports, journal

NOTE = "note"
PAIN = "pain"
ILLNESS = "illness"
# Calendar kinds: a training to do (``workout``), an activity that was done, a race or event
# and a note on a day of the calendar (``calendar_note``, the calendar's "other").
WORKOUT = "workout"
ACTIVITY = "activity"
RACE = "race"
CALENDAR_NOTE = "calendar_note"
CALENDAR_KINDS = (WORKOUT, ACTIVITY, RACE, CALENDAR_NOTE)
KINDS = (NOTE, PAIN, ILLNESS, *CALENDAR_KINDS)
MAX_MINUTES = 24 * 60
MAX_KM = 1000
_CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

# Tags that need a field of their own are not offered as note tags: the draft's kind says it.
_OWN = {"pain", "injury", "sick"}
MAX_TAGS = 4

INSTRUCTION = (
    "You turn one short message from an athlete into a draft entry. Answer with one JSON "
    "object and nothing else. Fields: "
    '"kind" is "note" (something to remember about how a day went, for the diary), "pain" '
    '(something hurts), "illness" (the athlete is ill), "workout" (a training the athlete '
    'plans to do), "activity" (a session the athlete already did), "race" (a race or an event '
    'such as a camp) or "calendar_note" (a reminder or appointment on a day of the calendar); '
    '"tags" is a list of at most {max_tags} tags that clearly fit a note, only from: {tags}; '
    '"body_part" is one of: {parts}, or null; '
    '"side" is one of: {sides}, or null; '
    '"timing" is when it hurts, one of: {timings}, or null; '
    '"affects_movement" is true only when the athlete says it changes how they move, else null; '
    '"illness" is one of: {illnesses}, or null; '
    '"since" is the first day (YYYY-MM-DD, never after {today}) when the athlete says it, else '
    "null; "
    '"title" is a short title for a training, activity, race or calendar note, else null; '
    '"day" is the day (YYYY-MM-DD) of a training, activity, race or calendar note: work it out '
    "from the message and the days below, and use null when the message names no day; "
    '"time" is the start time (HH:MM, 24-hour) when the message says it, else null; '
    '"sport" is one of: {sports}, or null; '
    '"minutes" is the length in minutes when the message says it, else null; '
    '"distance_km" is the distance in kilometres when the message says it, else null. '
    "Never give a pain score or a severity. Leave a field null when the message does not say it; "
    "do not guess. Do not advise and do not diagnose. The message may be Dutch or English. "
    "{days}"
)


def note_tags() -> list[str]:
    """The tags a note can get from the AI: the suggested ones that have no field of their own."""
    return [tag for tag in journal.SUGGESTED_TAGS if tag not in _OWN]


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _named(day: date) -> str:
    """``Monday 2030-03-04``: the weekday in English for the model, whatever the locale."""
    return f"{_WEEKDAYS[day.weekday()]} {day.isoformat()}"


def _days(today: date, context: date | None) -> str:
    text = f"Today is {_named(today)}."
    if context is not None and context != today:
        text += (
            f" The athlete is looking at {_named(context)}: use it "
            "for a day the message does not name."
        )
    return text


def sports() -> list[str]:
    """The sports an activity or training can have."""
    return [s for s in item_sports.SPORTS if s != "multisport"]


def instruction(today: date, context: date | None = None) -> str:
    return INSTRUCTION.format(
        max_tags=MAX_TAGS,
        tags=", ".join(note_tags()),
        parts=", ".join(journal.BODY_PARTS),
        sides=", ".join(journal.SIDES),
        timings=", ".join(journal.TIMINGS),
        illnesses=", ".join(journal.ILLNESSES),
        today=today.isoformat(),
        sports=", ".join(sports()),
        days=_days(today, context),
    )


def _object(text: str) -> dict[str, Any] | None:
    """The first JSON object in the model's answer (it may sit in a code fence)."""
    found = re.search(r"\{.*\}", text or "", re.S)
    if not found:
        return None
    try:
        value = json.loads(found.group(0))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _one(value: Any, allowed: list[str]) -> str | None:
    return value if isinstance(value, str) and value in allowed else None


def clean(answer: str, today: date, hint: str | None = None) -> dict[str, Any] | None:
    """The draft from the model's answer, with only the values the log accepts; None when the
    answer holds no usable draft. ``hint`` is the kind the athlete already chose ("pain" or
    "illness"): it wins over the model's reading."""
    raw = _object(answer)
    if raw is None:
        return None
    kind = _one(hint, [PAIN, ILLNESS]) or _one(raw.get("kind"), list(KINDS))
    if kind is None:
        return None
    draft: dict[str, Any] = {"kind": kind, "tags": [], "body_part": None, "side": None}
    draft.update(timing=None, affects_movement=None, illness=None, since=None)
    draft.update(title=None, day=None, time=None, sport=None, minutes=None, distance_km=None)
    if kind == NOTE:
        tags = raw.get("tags")
        allowed = note_tags()
        seen: list[str] = []
        for tag in tags if isinstance(tags, list) else []:
            if isinstance(tag, str) and tag in allowed and tag not in seen:
                seen.append(tag)
        draft["tags"] = seen[:MAX_TAGS]
    elif kind == PAIN:
        draft["body_part"] = _one(raw.get("body_part"), journal.BODY_PARTS)
        draft["side"] = _one(raw.get("side"), journal.SIDES)
        draft["timing"] = _one(raw.get("timing"), journal.TIMINGS)
        draft["affects_movement"] = True if raw.get("affects_movement") is True else None
    elif kind == ILLNESS:
        draft["illness"] = _one(raw.get("illness"), journal.ILLNESSES)
    else:
        _calendar(draft, raw, today)
    since = raw.get("since")
    if kind in (PAIN, ILLNESS) and isinstance(since, str):
        try:
            day = date.fromisoformat(since)
        except ValueError:
            day = None
        if day is not None and day <= today:
            draft["since"] = day.isoformat()
    return draft


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _number(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float | str)):
        return None
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        return None
    return number if low < number <= high else None


def _calendar(draft: dict[str, Any], raw: dict[str, Any], today: date) -> None:
    """The calendar fields of a draft, on ``draft``. Done or planned follows the date when the
    date says it (a past day is an activity that was done, a later day a training that is
    planned); on today or without a day the model's kind stands."""
    title = raw.get("title")
    draft["title"] = title.strip()[:200] or None if isinstance(title, str) else None
    day = _day(raw.get("day"))
    draft["day"] = day.isoformat() if day else None
    clock = raw.get("time")
    found = _CLOCK.match(clock.strip()) if isinstance(clock, str) else None
    draft["time"] = f"{int(found.group(1)):02d}:{found.group(2)}" if found else None
    if draft["kind"] in (WORKOUT, ACTIVITY, RACE):
        sport = _one(raw.get("sport"), sports())
        draft["sport"] = sport
    if draft["kind"] in (WORKOUT, ACTIVITY):
        if day is not None and day != today:
            draft["kind"] = ACTIVITY if day < today else WORKOUT
        minutes = _number(raw.get("minutes"), 0, MAX_MINUTES)
        draft["minutes"] = round(minutes) if minutes and round(minutes) >= 1 else None
    if draft["kind"] in (WORKOUT, ACTIVITY, RACE):
        km = _number(raw.get("distance_km"), 0, MAX_KM)
        draft["distance_km"] = round(km, 3) if km else None
