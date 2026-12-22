"""One workout model for the plan and Garmin delivery.

A workout is a list of steps as data, always with relative targets (ICU-6): % of FTP,
% of LTHR, % of threshold pace (``pct_pace``, intervals.icu "% Pace", #253), a heart-rate or
pace zone, or none. ``parse_intervals`` reads the intervals.icu
step syntax that the plan uses today; ``to_intervals`` writes it back. Text outside the
steps (the cue for the athlete) and a ``[garmin]`` strength block stay as they are and are
returned separately.

Step kinds: warmup, work, rest, recovery, cooldown, repeat. A step ends on ``duration_s``,
``distance_m`` or ``until_lap`` (``Press lap``; the duration then only counts for the
estimate). The semantic round trip ``parse(to_intervals(parse(x))) == parse(x)`` holds for
every workout in the live plan (tests use anonymised copies).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from vibesynergy.core import localisation

_SECTIONS = {
    "warmup": "warmup",
    "warm up": "warmup",
    "main set": "work",
    "main": "work",
    "cooldown": "cooldown",
    "cool down": "cooldown",
}
# Swim steps are distances; their planned time follows the step's pace zone (#738): the zone's
# pace is its share of the critical swim speed (CSS) pace, ``thresholds.SWIM_PACE_PCT``. The
# reference CSS pace is 2:05 per 100 m, so a steady (zone 2) step takes about 2:30 per 100 m,
# the pace the plan used for every swim step before. A step without a zone counts as zone 2.
SWIM_CSS_S_PER_100 = 120.0
SWIM_DEFAULT_ZONE = 2
# The athlete's own CSS pace (s/100 m), when one is confirmed (#781): swim times follow it, so
# a slower swimmer's session is as long as its steps take. It is set when the method loads
# with a database, held per context (a request, a thread or a task), so two requests never
# read each other's pace (#800), and read without a database it changes nothing.
_athlete_css: ContextVar[float | None] = ContextVar("athlete_css", default=None)


def set_athlete_css(value: float | None) -> None:
    """Use the athlete's CSS pace (seconds per 100 m) for swim times; None: the reference."""
    _athlete_css.set(float(value) if value and value > 0 else None)


@contextmanager
def athlete_css(value: float | None) -> Iterator[None]:
    """Swim times follow ``value`` (seconds per 100 m; None: the reference) inside the block."""
    token = _athlete_css.set(float(value) if value and value > 0 else None)
    try:
        yield
    finally:
        _athlete_css.reset(token)


def swim_css() -> float:
    """The CSS pace swim times are worked out from: the athlete's, else the reference."""
    return _athlete_css.get() or SWIM_CSS_S_PER_100


SWIM_HUNDRED_M = 100  # the unit of a continuous swim's length (`hundreds`, #738)
_REPEAT = re.compile(r"^(?P<head>[A-Za-z][A-Za-z ]*?)?\s*(?P<n>\d+)x\s*$")
_DURATION = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")
_DISTANCE = re.compile(r"^(\d+(?:[.,]\d+)?)(mtr|km)$")
_PCT = re.compile(r"^(\d+)(?:-(\d+))?%$")
_ZONE = re.compile(r"^Z(\d)(?:-Z(\d))?$")
_RPM = re.compile(r"^(\d+)(?:-(\d+))?rpm$")
_INTENSITY = {
    "warmup": "warmup",
    "cooldown": "cooldown",
    "rest": "rest",
    "recovery": "recovery",
    "interval": "work",
    "active": "work",
}


@dataclass
class Workout:
    steps: list[dict[str, Any]] = field(default_factory=list)
    intro: str = ""  # cue text before the first step
    garmin_block: str = ""  # the [garmin] lines, kept verbatim (garmin_strength parses them)
    unparsed: list[str] = field(default_factory=list)


def _duration(token: str) -> int | None:
    match = _DURATION.match(token)
    if not match or not any(match.groups()):
        return None
    h, m, s = (int(g) if g else 0 for g in match.groups())
    return h * 3600 + m * 60 + s


def _distance(token: str) -> float | None:
    match = _DISTANCE.match(token)
    if not match:
        return None
    value = float(match.group(1).replace(",", "."))
    return value * 1000 if match.group(2) == "km" else value


def parse_step(line: str, section: str | None) -> dict[str, Any] | None:
    """One ``- …`` line. None when it is not a step this model knows."""
    body = line.strip()[1:].strip()
    until_lap = False
    if body.lower().startswith("press lap"):
        until_lap, body = True, body[len("press lap") :].strip()
    tokens = body.split()
    if "press" in [t.lower() for t in tokens]:
        i = [t.lower() for t in tokens].index("press")
        if i + 1 < len(tokens) and tokens[i + 1].lower() == "lap":
            until_lap = True
            del tokens[i : i + 2]
    cue: list[str] = []
    step: dict[str, Any] = {"kind": section or "work"}
    i = 0
    while i < len(tokens):
        token = tokens[i]
        seconds, metres = _duration(token), _distance(token)
        if seconds is not None or metres is not None:
            if seconds is not None:
                step["duration_s"] = seconds
            else:
                step["distance_m"] = metres
            i += 1
            break
        cue.append(token)
        i += 1
    else:
        return None  # no duration or distance: not a step
    rest = tokens[i:]
    target: dict[str, Any] | None = None
    j = 0
    while j < len(rest):
        token = rest[j]
        nxt = rest[j + 1] if j + 1 < len(rest) else ""
        if token.startswith("intensity="):
            kind = _INTENSITY.get(token.split("=", 1)[1].lower())
            if kind is None:
                return None
            step["kind"] = kind
        elif token == "free":
            target = {"type": "none"}
        elif token == "rest":
            step["kind"] = "rest"  # intervals.icu drops it as text; the step is rest anyway
        elif (m := _PCT.match(token)) is not None:
            low = int(m.group(1))
            high = int(m.group(2) or m.group(1))
            if nxt.upper() == "LTHR":
                target, j = {"type": "pct_lthr", "low": low, "high": high}, j + 1
            elif nxt == "Pace":
                target, j = {"type": "pct_pace", "low": low, "high": high}, j + 1
            else:
                target = {"type": "pct_ftp", "low": low, "high": high}
        elif (m := _ZONE.match(token)) is not None and nxt in ("HR", "Pace"):
            low = int(m.group(1))
            high = int(m.group(2) or m.group(1))
            kind = "hr_zone" if nxt == "HR" else "pace_zone"
            target, j = {"type": kind, "low": low, "high": high}, j + 1
        elif (m := _RPM.match(token)) is not None:
            low = int(m.group(1))
            step["cadence"] = [low, int(m.group(2) or low)]
        else:
            return None
        j += 1
    if target:
        step["target"] = target
    if cue:
        step["cue"] = " ".join(cue)
    if until_lap:
        step["until_lap"] = True
    return step


def parse_intervals(description: str | None) -> Workout:
    out = Workout()
    lines = (description or "").splitlines()
    section: str | None = None
    repeat: dict[str, Any] | None = None
    intro: list[str] = []
    in_block = False
    garmin: list[str] = []
    started = False
    for raw in lines:
        line = raw.rstrip()
        text = line.strip()
        if text == "[garmin]":
            in_block = True
            garmin.append(text)
            continue
        if in_block:
            if text:
                garmin.append(text)
                continue
            in_block = False
        if not text:
            repeat = None
            continue
        if text.startswith("- "):
            started = True
            step = parse_step(text, section)
            if step is None:
                out.unparsed.append(text)
                continue
            (repeat["steps"] if repeat is not None else out.steps).append(step)
            continue
        head = text.lower()
        if head in _SECTIONS:
            started, section, repeat = True, _SECTIONS[head], None
            continue
        if (m := _REPEAT.match(text)) is not None:
            started = True
            if m.group("head") and m.group("head").strip().lower() in _SECTIONS:
                section = _SECTIONS[m.group("head").strip().lower()]
            repeat = {"kind": "repeat", "times": int(m.group("n")), "steps": []}
            out.steps.append(repeat)
            continue
        if not started:
            intro.append(line)
        else:
            out.unparsed.append(text)
    out.intro = "\n".join(intro).strip()
    out.garmin_block = "\n".join(garmin)
    return out


_SECTION_HEAD = {"warmup": "Warmup", "work": "Main set", "cooldown": "Cooldown"}


def _step_text(step: dict[str, Any], loc: localisation.Localisation | None) -> str:
    parts: list[str] = ["-"]
    if step.get("until_lap"):
        parts.append("Press lap")
    if step.get("cue"):
        parts.append(step["cue"])
    if "distance_m" in step:
        d = step["distance_m"]
        if loc is not None:
            parts.append(localisation.distance(d, loc, digits=2))
        else:
            parts.append(f"{d / 1000:g}km" if d >= 1000 and d % 1000 else f"{int(d)}mtr")
    else:
        s = int(step.get("duration_s") or 0)
        h, m, sec = s // 3600, s % 3600 // 60, s % 60
        parts.append(f"{h}h" * bool(h) + f"{m}m" * bool(m) + f"{sec}s" * bool(sec) or "0s")
    target = step.get("target") or {}
    kind = target.get("type")
    rng = (
        f"{target.get('low')}"
        if target.get("low") == target.get("high")
        else f"{target.get('low')}-{target.get('high')}"
    )
    if kind == "pct_ftp":
        parts.append(f"{rng}%")
    elif kind == "pct_lthr":
        parts.append(f"{rng}% LTHR")
    elif kind == "pct_pace":
        parts.append(f"{rng}% Pace")
    elif kind in ("hr_zone", "pace_zone"):
        zone = (
            f"Z{target['low']}"
            if target["low"] == target["high"]
            else f"Z{target['low']}-Z{target['high']}"
        )
        parts.append(f"{zone} {'HR' if kind == 'hr_zone' else 'Pace'}")
    elif kind == "none":
        parts.append("free")
    if step.get("cadence"):
        low, high = step["cadence"]
        parts.append(f"{low}rpm" if low == high else f"{low}-{high}rpm")
    if step["kind"] in ("rest", "recovery"):
        parts.append(f"intensity={step['kind']}")
    return " ".join(parts)


def total_seconds(steps: list[dict[str, Any]]) -> int:
    """Planned time of the steps (repeats counted); distance-only steps count as 0."""
    total = 0
    for step in steps:
        if step.get("kind") == "repeat":
            total += int(step.get("times") or 1) * total_seconds(step.get("steps") or [])
        else:
            total += int(step.get("duration_s") or 0)
    return total


def total_minutes(steps: list[dict[str, Any]]) -> int:
    """``total_seconds`` in whole minutes, as a session name states it."""
    return round(total_seconds(steps) / 60)


def total_metres(steps: list[dict[str, Any]]) -> float:
    """Planned distance of the steps (repeats counted); time-only steps count as 0."""
    total = 0.0
    for step in steps:
        if step.get("kind") == "repeat":
            total += int(step.get("times") or 1) * total_metres(step.get("steps") or [])
        else:
            total += float(step.get("distance_m") or 0)
    return total


def swim_zone_factor(zone: float) -> float:
    """The pace of swim ``zone`` (1 to 7) as a multiple of the CSS pace: the middle of the
    zone's two edges (``thresholds.SWIM_PACE_PCT``); the open first and last zone get half a
    zone width beyond their one edge."""
    from vibesynergy.query import thresholds

    edges = [1 / p for p in thresholds.SWIM_PACE_PCT]  # slow to fast, the upper edge of each
    zone = min(max(round(zone), 1), len(edges) + 1)
    if zone == 1:
        return edges[0] + (edges[0] - edges[1]) / 2
    if zone == len(edges) + 1:
        return edges[-1] - (edges[-2] - edges[-1]) / 2
    return (edges[zone - 2] + edges[zone - 1]) / 2


def swim_step_seconds(step: dict[str, Any], css: float | None = None) -> float:
    """Planned seconds of one swim step: its distance at its pace zone's pace, else its
    own duration. ``css``: the CSS pace in seconds per 100 m (the athlete's, else the reference)."""
    if step.get("duration_s") or not step.get("distance_m"):
        return float(step.get("duration_s") or 0)
    target = step.get("target") or {}
    if target.get("type") == "pace_zone":
        zone = (float(target["low"]) + float(target["high"])) / 2
    else:
        zone = SWIM_DEFAULT_ZONE
    pace = (css or swim_css()) * swim_zone_factor(zone)
    return float(step["distance_m"]) * pace / 100


def swim_seconds(steps: list[dict[str, Any]], css: float | None = None) -> int:
    """Planned time of a swim's steps (repeats counted): every distance at its zone's pace,
    plus the rests and other timed steps."""
    total = 0.0
    for step in steps:
        if step.get("kind") == "repeat":
            total += int(step.get("times") or 1) * swim_seconds(step.get("steps") or [], css)
        else:
            total += swim_step_seconds(step, css)
    return round(total)


def _all_have(steps: list[dict[str, Any]], key: str) -> bool:
    return all(
        _all_have(step.get("steps") or [], key) if step.get("kind") == "repeat" else step.get(key)
        for step in steps
    )


def planned_totals(
    steps: list[dict[str, Any]], *, swim: bool = False
) -> tuple[int | None, float | None]:
    """Planned ``(seconds, metres)`` of a session, None where its steps do not say.

    A swim is distances with rests in time: all its metres count, and its time is the
    rests plus each distance at its pace zone's pace (``swim_seconds``). In other sports a
    total counts only when every step has it: half a total would read as a shorter session
    than the one planned.
    """
    if swim:
        metres = total_metres(steps)
        return swim_seconds(steps) or None, metres or None
    seconds = total_seconds(steps) if _all_have(steps, "duration_s") else 0
    metres = total_metres(steps) if _all_have(steps, "distance_m") else 0.0
    return seconds or None, metres or None


def to_intervals(workout: Workout) -> str:
    """intervals.icu text for the workout: intro, sections, repeats, then the [garmin] block."""
    return render_text(workout)


def render_text(workout: Workout, loc: localisation.Localisation | None = None) -> str:
    """Render the steps with display distances when requested by an offline export."""
    out: list[str] = []
    if workout.intro:
        out += [workout.intro, ""]
    section = None
    for step in workout.steps:
        first = step["steps"][0] if step["kind"] == "repeat" and step["steps"] else step
        kind = first["kind"]
        if kind in _SECTION_HEAD and kind != section:
            if out and out[-1] != "":
                out.append("")
            out.append(_SECTION_HEAD[kind])
            section = kind
        if step["kind"] == "repeat":
            if out and out[-1] not in ("", _SECTION_HEAD.get(section or "", "")):
                out.append("")
            out.append(f"{step['times']}x")
            out += [_step_text(s, loc) for s in step["steps"]]
            out.append("")
        else:
            out.append(_step_text(step, loc))
    text = "\n".join(out).strip()
    if workout.garmin_block:
        text = f"{text}\n\n{workout.garmin_block}" if text else workout.garmin_block
    return text
