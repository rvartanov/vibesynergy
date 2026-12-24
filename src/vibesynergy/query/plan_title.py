"""Length and distance written in a plan workout's title (#686 U02).

A title is read as quantities, not as the first number that matches a unit:

- ``1 uur 30 min`` and ``2 hours 15 minutes`` are one quantity (90 and 135 minutes);
- ``6 x 3 min`` and ``4 x 1 km`` are a repeat: the core is known (18 minutes, 4 km), the
  total is not, because warm-up, recovery and cool-down are unknown;
- a plain ``90 min`` or ``13,5 km`` is the total.

Every answer carries its source (``title``) and a confidence, so a caller can tell a plain
total from a guess. Structured fields on the workout always win over the title; that rule
lives in ``query.plan``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUM = r"\d+(?:[.,]\d+)?"
_HOUR = r"(?:hours|hour|hrs|hr|uren|uur|h|u)"
_MIN = r"(?:minutes|minute|minuten|minuut|mins|min)"
_SEC = r"(?:seconds|second|seconden|seconde|secs|sec|s)"
_END = r"(?![A-Za-z0-9])"
_START = r"(?<![\w.,])"
# ``1 uur 30 min``, ``2 hours 15 minutes``, ``1 uur en 30 min``; or glued: ``1h30``, ``1u30``.
_COMPOSITE = re.compile(
    rf"{_START}({_NUM})\s*{_HOUR}(?:\s*(?:and\s+|en\s+|,\s*)?(\d+)\s*{_MIN}|(\d{{2}})){_END}",
    re.IGNORECASE,
)
_REPEAT = re.compile(
    rf"{_START}(\d+)\s*[x\u00d7]\s*({_NUM})\s*(km|{_MIN}|{_SEC}|m){_END}", re.IGNORECASE
)
_KM = re.compile(rf"{_START}({_NUM})\s*km{_END}", re.IGNORECASE)
_MINUTES = re.compile(rf"{_START}({_NUM})\s*{_MIN}{_END}", re.IGNORECASE)
_HOURS = re.compile(rf"{_START}({_NUM})\s*{_HOUR}{_END}", re.IGNORECASE)
_MINUTE_WORDS = ("minutes", "minute", "minuten", "minuut", "mins", "min")
_SECOND_WORDS = ("seconds", "second", "seconden", "seconde", "secs", "sec", "s")


@dataclass(frozen=True)
class Quantity:
    """One value read from a title: ``None`` when the title does not give it."""

    value: float | None = None
    source: str | None = None  # "title" when the title gave it
    confidence: str | None = None  # "high" (one clear total) or "low" (several candidates)


@dataclass(frozen=True)
class TitleQuantities:
    """What a title says. ``duration_s`` and ``distance_m`` are totals; the ``core_`` values
    are the repeated part of an interval title (6 x 3 min), never a total."""

    duration: Quantity = Quantity()
    distance: Quantity = Quantity()
    core_duration: Quantity = Quantity()
    core_distance: Quantity = Quantity()


def _amount(text: str) -> float:
    return float(text.replace(",", "."))


def _repeat_core(match: re.Match[str]) -> tuple[str, float]:
    """``("duration", seconds)`` or ``("distance", metres)`` for one repeat match."""
    count, each, unit = int(match.group(1)), _amount(match.group(2)), match.group(3).lower()
    if unit == "km":
        return "distance", count * each * 1000
    if unit in _MINUTE_WORDS:
        return "duration", count * each * 60
    if unit in _SECOND_WORDS:
        return "duration", count * each
    return "distance", count * each  # a bare ``m``: metres, as in 10 x 400 m


def parse_title(title: str | None) -> TitleQuantities:
    text = title or ""
    cores = {"duration": 0.0, "distance": 0.0}
    for match in _REPEAT.finditer(text):
        kind, value = _repeat_core(match)
        cores[kind] += value
    rest = _REPEAT.sub(" ", text)  # a plain quantity is read outside the repeats
    repeated = {kind: bool(value) for kind, value in cores.items()}
    return TitleQuantities(
        duration=Quantity() if repeated["duration"] else _plain_duration(rest),
        distance=Quantity() if repeated["distance"] else _plain_distance(rest),
        core_duration=_quantity(cores["duration"]),
        core_distance=_quantity(cores["distance"]),
    )


def _quantity(value: float | None, confidence: str = "high") -> Quantity:
    return Quantity(value, "title", confidence) if value else Quantity()


def _plain_distance(text: str) -> Quantity:
    found = [_amount(m.group(1)) * 1000 for m in _KM.finditer(text)]
    return _quantity(found[0] if found else None, "high" if len(found) == 1 else "low")


def _plain_duration(text: str) -> Quantity:
    found = [
        _amount(m.group(1)) * 3600 + int(m.group(2) or m.group(3)) * 60
        for m in _COMPOSITE.finditer(text)
    ]
    rest = _COMPOSITE.sub(" ", text)  # its hours and minutes are one quantity, not two more
    found += [_amount(m.group(1)) * 60 for m in _MINUTES.finditer(rest)]
    found += [_amount(m.group(1)) * 3600 for m in _HOURS.finditer(rest)]
    if not found:
        return Quantity()
    if len(found) > 1:
        # Several lengths and no repeat: the whole session is the longest one; say it is a guess.
        return _quantity(max(found), "low")
    return _quantity(found[0])
