"""A draft of a diary entry from the athlete's own words (#463, Today's say-it box).

The AI coach reads one short text and proposes a draft: a note with tags, a complaint (what
hurts, where, when) or an illness. The draft is only a proposal for the portal's card; the
athlete reads it and saves it with one tap. Nothing is stored here.

The rules the draft follows, kept in code because they protect the data:

- only known values pass (tags, body parts, sides, timings, illnesses); anything else is left
  out, so a wrong guess can never reach the log as a free-form value;
- a pain score is never part of a draft: how much it hurts is the athlete's to choose;
- an unknown field stays empty (``None``), never a guess.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from vibesynergy.query import journal

NOTE = "note"
PAIN = "pain"
ILLNESS = "illness"
KINDS = (NOTE, PAIN, ILLNESS)

# Tags that need a field of their own are not offered as note tags: the draft's kind says it.
_OWN = {"pain", "injury", "sick"}
MAX_TAGS = 4

INSTRUCTION = (
    "You turn one short message from an athlete into a draft diary entry. Answer with one JSON "
    "object and nothing else. Fields: "
    '"kind" is "note" (something to remember about the day), "pain" (something hurts) or '
    '"illness" (the athlete is ill); '
    '"tags" is a list of at most {max_tags} tags that clearly fit, only from: {tags}; '
    '"body_part" is one of: {parts}, or null; '
    '"side" is one of: {sides}, or null; '
    '"timing" is when it hurts, one of: {timings}, or null; '
    '"affects_movement" is true only when the athlete says it changes how they move, else null; '
    '"illness" is one of: {illnesses}, or null; '
    '"since" is the first day (YYYY-MM-DD, never after {today}) when the athlete says it, else '
    "null. "
    "Never give a pain score or a severity. Leave a field null when the message does not say it; "
    "do not guess. Do not advise and do not diagnose. The message may be Dutch or English."
)


def note_tags() -> list[str]:
    """The tags a note can get from the AI: the suggested ones that have no field of their own."""
    return [tag for tag in journal.SUGGESTED_TAGS if tag not in _OWN]


def instruction(today: date) -> str:
    return INSTRUCTION.format(
        max_tags=MAX_TAGS,
        tags=", ".join(note_tags()),
        parts=", ".join(journal.BODY_PARTS),
        sides=", ".join(journal.SIDES),
        timings=", ".join(journal.TIMINGS),
        illnesses=", ".join(journal.ILLNESSES),
        today=today.isoformat(),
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
    else:
        draft["illness"] = _one(raw.get("illness"), journal.ILLNESSES)
    since = raw.get("since")
    if kind != NOTE and isinstance(since, str):
        try:
            day = date.fromisoformat(since)
        except ValueError:
            day = None
        if day is not None and day <= today:
            draft["since"] = day.isoformat()
    return draft
