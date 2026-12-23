"""What a week's note says about its week (#733): the hours and the race priority.

The AI coach writes a week's note; the builder never does, and a rebuild keeps the note
while the week's sessions and hours may change under it. ``claims`` reads the two things a
note can get plainly wrong (the week's total hours, a race's priority) and ``mismatches``
compares them with the week as stored. Nothing here changes a note: a mismatch is a finding
for the AI coach (``week.note_matches``) and a stale-note flag on the revision that changed
the week (``plan_revision.flags``), which the replan run follows by rewriting the note.
"""

from __future__ import annotations

import re
from typing import Any

# Hours in a note are rounded by the coach; allow half an hour or a tenth of the week.
TOLERANCE_HOURS = 0.5
TOLERANCE_SHARE = 0.1

_NUM = r"\d+(?:[.,]\d+)?"
_UNIT = r"(?:uur|u|hours?|hrs?|h)"
# ``1h30``, ``5h``, ``52'``, ``25 min``, ``1,5 uur``: one duration in a line.
_DURATION = re.compile(
    rf"(?P<h>{_NUM})\s*{_UNIT}(?:\b|(?=\d))(?:\s*(?P<m>\d{{1,2}})\b)?|(?P<min>\d+)\s*(?:'|min\b|minuten\b|minutes\b)",
    re.IGNORECASE,
)
_TOTALS_HEAD = re.compile(r"^#{2}\s*(totalen|totals)\s*$", re.IGNORECASE)
_HEAD = re.compile(r"^#{1,3}\s")
# ``6 uur per week``, ``totaal 6 uur``, ``week van 6u``: an explicit total, never a session.
_TOTAL_AFTER = re.compile(
    rf"(?P<n>{_NUM})\s*{_UNIT}\b(?!\s*\d)\s*(?:per week|in totaal|totaal|deze week|this week"
    r"|in total|a week|a week in total)",
    re.IGNORECASE,
)
_TOTAL_BEFORE = re.compile(
    rf"(?:totaal|total|week van|week of|totalling|goed voor)\s*:?\s*"
    rf"(?P<n>{_NUM})\s*{_UNIT}\b(?!\s*\d)",
    re.IGNORECASE,
)
# ``B-race``, ``C race``, ``B-wedstrijd``, ``race C``, ``priority B``.
_PRIORITY = re.compile(
    r"\b(?P<a>[ABC])[\s-]?(?:race|wedstrijd|doel)\b|\b(?:race|wedstrijd|priority|prioriteit)\s+(?P<b>[ABC])\b",
    re.IGNORECASE,
)
# What stands before the first word of a sentence: nothing, a list or heading mark, or the
# end of the sentence before.
_SENTENCE_START = re.compile(r"(?:^|[.!?:])[\s>#*_-]*$")

# Another race beside the week's own: "than your B-race", "after the C-race", "B-race three
# weeks ago". What such words name is no claim about this week's race.
_LOOKS_BACK = re.compile(
    r"\b(?:than|like|as (?:in|at|for)|after|since|dan|zoals|als (?:in|bij)|na|sinds)"
    r"\s+(?:(?:your|the|a|an|je|jouw|de|een|last|previous|vorige)\s+)*$",
    re.IGNORECASE,
)
_AGO = re.compile(r"^[^.!?]*\b(?:ago|geleden)\b", re.IGNORECASE)


def _hours(text: str) -> float | None:
    """The hours of one duration in ``text``, or None."""
    found = _DURATION.search(text)
    if not found:
        return None
    if found.group("min"):
        return int(found.group("min")) / 60
    hours = float(found.group("h").replace(",", "."))
    return hours + (int(found.group("m")) / 60 if found.group("m") else 0)


def total_hours(note: str) -> float | None:
    """The week total the note states: the sum of the lines under its Totals block, else an
    explicit total in its prose; None when it states none (a note without hours is fine)."""
    lines = (note or "").splitlines()
    summed: list[float] = []
    inside = False
    for line in lines:
        if _TOTALS_HEAD.match(line.strip()):
            inside = True
            continue
        if inside and _HEAD.match(line.strip()):
            break
        if inside and line.strip().startswith("-") and not line.startswith("  "):
            value = _hours(line)
            if value is not None:
                summed.append(value)
    if summed:
        return round(sum(summed), 2)
    for pattern in (_TOTAL_AFTER, _TOTAL_BEFORE):
        found = pattern.search(note or "")
        if found:
            return float(found.group("n").replace(",", "."))
    return None


def priorities(text: str) -> list[str]:
    """The race priorities (A, B, C) the text names, in order. "A" next to "race" can be the
    English article ("enjoy it as a race", "A race is ..."): without a hyphen it is a priority
    only as a capital that does not start a sentence. A race the text only looks back on or
    compares with is left out."""
    out = []
    for line in (text or "").splitlines():
        for m in _PRIORITY.finditer(line):
            letter = m.group("a") or m.group("b")
            if letter in ("a", "A") and "-" not in m.group(0):
                starts = m.group("a") and _SENTENCE_START.search(line[: m.start()])
                english = m.group(0).lower().endswith("race")
                if letter == "a" or (starts and english):
                    continue
            if _LOOKS_BACK.search(line[: m.start()]) or _AGO.search(line[m.end() :]):
                continue
            out.append(letter.upper())
    return out


def mismatches(
    note: str | None,
    *,
    hours: float | None,
    races: list[dict[str, Any]],
    race_week: bool = False,
) -> list[str]:
    """What the note gets wrong about its week, as short ``seen`` texts: ``hours <note> h,
    week <week> h`` and ``<title> is <week's priority> but the note says <claimed>``.
    ``hours`` None or a race week: the hours are not compared (the race is part of the week)."""
    text = (note or "").strip()
    if not text:
        return []
    out: list[str] = []
    said = total_hours(text)
    if said is not None and hours and not race_week:
        slack = max(TOLERANCE_HOURS, TOLERANCE_SHARE * hours)
        if abs(said - hours) > slack:
            out.append(f"hours {said:g} h, week {hours:g} h")
    if races:
        claimed: list[str] = []
        for race in races:
            title = str(race.get("title") or "").strip().lower()
            lines = [ln for ln in text.splitlines() if title and title in ln.lower()]
            for line in lines:
                for letter in priorities(line):
                    claimed.append(letter)
                    if letter != race["priority"]:
                        out.append(
                            f"race {race['title']} is {race['priority']}, note says {letter}"
                        )
        if not claimed:
            named = priorities(text)
            have = {r["priority"] for r in races}
            if named and not set(named) & have and "A" not in named:
                out.append(f"race {sorted(have)[0]} in the week, note says {named[0]}")
    return out
