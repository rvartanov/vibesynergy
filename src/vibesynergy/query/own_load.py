"""VibeSynergy's training load per activity: the only one fitness, fatigue and form use.

Formulas (an hour at threshold is 100):
- power: TSS = s · NP · IF / (FTP · 3600) · 100, IF = NP / FTP (rides with power);
- swim pace: s · IF³ / 3600 · 100, IF = speed / CSS speed (sTSS);
- run pace: s · IF² / 3600 · 100, IF = speed / threshold speed;
- heart rate: Banister TRIMP over the stream, normalised so an hour at LTHR is 100 (HRSS).
Which one per activity: ``method_for``. Checked on the athlete's data on 11-11-2026 against
intervals.icu, which then counted the same sessions: rides with power within 1 %, runs and
strength on the heart-rate stream within 4-7 % (median), pool swims on pace within 1 %.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from vibesynergy.query.stream_spans import valid_spans


def power_load(seconds: float, np_watts: float, ftp: float) -> float:
    intensity = np_watts / ftp
    return seconds * np_watts * intensity / (ftp * 3600) * 100


def pace_load(seconds: float, speed: float, threshold_speed: float, exponent: int) -> float:
    return seconds * (speed / threshold_speed) ** exponent / 3600 * 100


def _finite(*values: Any) -> bool:
    """True when every value is a real, finite number (not None, NaN or infinite)."""
    return all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in values
    )


def valid_relation(lthr: float | None, rest: float, top: float) -> bool:
    """Rest heart rate < threshold <= max heart rate, all finite; else no load is counted."""
    return _finite(lthr, rest, top) and rest < (lthr or 0) <= top


def _trimp(minutes: float, hr: float, rest: float, top: float) -> float:
    # A spike far above a tiny range would overflow the exponent; no real session reaches 10.
    ratio = min((hr - rest) / (top - rest), 10.0)
    return minutes * ratio * 0.64 * math.exp(1.92 * ratio)


def hr_load(seconds: float, avg_hr: float, lthr: float, rest: float, top: float) -> float:
    if not _finite(seconds, avg_hr) or not valid_relation(lthr, rest, top) or avg_hr <= rest:
        return 0.0
    return _trimp(seconds / 60, avg_hr, rest, top) / _trimp(60, lthr, rest, top) * 100


def hr_stream_detail(
    times: list[float], hrs: list[float | None], lthr: float, rest: float, top: float
) -> tuple[float, float] | None:
    """(load, valid seconds) integrated over the heart-rate stream, or None when the stream
    cannot be used (bad thresholds, unequal lengths, or no valid heart-rate second at all).

    Valid seconds are the sample intervals with a finite heart rate above rest and a forward
    time step (a pause counts at most ``stream_spans.MAX_GAP_S``); NaN, missing or non-positive
    values are rejected, never counted as effort.
    """
    if not valid_relation(lthr, rest, top) or len(times) < 2 or len(times) != len(hrs):
        return None
    total = 0.0
    valid = 0.0
    for hr, seconds in valid_spans(times, hrs):
        if hr > rest:
            valid += seconds
            total += _trimp(seconds / 60, hr, rest, top)
    if valid <= 0:
        return None
    return total / _trimp(60, lthr, rest, top) * 100, valid


# Below this share of the session with a valid heart rate, the stream under-counts the
# session and the (whole-session) average stands in when there is one.
MIN_STREAM_COVERAGE = 0.5


# --- the load per activity, as VibeSynergy counts it ---------------------------------------

# A Garmin multisport session is also stored as its parts; the parent would count twice.
PARENT_SPORTS = frozenset({"multi_sport", "multisport", "triathlon"})


@dataclass(frozen=True)
class Inputs:
    """The confirmed thresholds the load is computed from (Zones & thresholds)."""

    ftp: float | None
    css: float | None  # s per 100 m
    threshold_pace: float | None  # s per km
    lthr: dict[str, float]  # per family (ride, run, swim, other)
    max_hr: dict[str, float]
    rest_hr: float

    def effective_lthr(self, fam: str) -> tuple[float | None, str | None]:
        """The LTHR used for a family and where it comes from: the family's own, else the run
        one (strength, Pilates and the like). One place for method choice, load and cache key."""
        own = self.lthr.get(fam)
        if own:
            return own, fam
        run = self.lthr.get("run")
        if run:
            return run, "run"
        return None, None

    def key(self, fam: str) -> str:
        lthr, origin = self.effective_lthr(fam)
        return (
            f"{self.ftp}|{self.css}|{self.threshold_pace}|{lthr}@{origin}|"
            f"{self.top(fam)}|{self.rest_hr}"
        )

    def top(self, fam: str) -> float:
        """Max heart rate for a family; strength, Pilates and walking use the general one."""
        return self.max_hr.get(fam) or self.max_hr.get("other") or 0.0


def method_for(
    fam: str,
    *,
    np_watts: float | None,
    avg_power: float | None,
    avg_hr: float | None,
    speed: float | None,
    has_stream: bool,
    inputs: Inputs,
) -> str | None:
    """Which way the load of an activity is counted, in this order: power for rides with
    power (TSS); pace against CSS for swims (sTSS, wrist heart rate is unreliable in the
    water); heart rate, from the stream when there is one, else the average (TRIMP scaled so
    an hour at LTHR is 100); pace for runs without heart rate. None: nothing to count with."""
    if fam == "ride" and (np_watts or avg_power) and inputs.ftp:
        return "power"
    if fam == "swim" and speed and inputs.css:
        return "pace"
    lthr = inputs.effective_lthr(fam)[0]
    if _finite(avg_hr) and avg_hr and valid_relation(lthr, inputs.rest_hr, inputs.top(fam)):
        return "hr_stream" if has_stream else "hr"
    if fam == "run" and speed and inputs.threshold_pace:
        return "pace"
    return None


def load_with_method(
    method: str,
    fam: str,
    seconds: float,
    *,
    np_watts: float | None,
    avg_power: float | None,
    avg_hr: float | None,
    speed: float | None,
    inputs: Inputs,
    stream: tuple[list[float], list[float | None]] | None = None,
) -> tuple[float, str]:
    """The load and the method actually used. A heart-rate stream without enough valid
    seconds (none, or under ``MIN_STREAM_COVERAGE`` of the session) gives way to the average
    when there is a valid one; without either the load is 0 with method ``hr``."""
    lthr = inputs.effective_lthr(fam)[0] or 0.0
    top = inputs.top(fam)
    if method == "power":
        return power_load(
            seconds, float(np_watts or avg_power or 0), float(inputs.ftp or 1)
        ), method
    if method == "pace" and fam == "swim":
        return pace_load(seconds, float(speed or 0), 100 / float(inputs.css or 1), 3), method
    if method == "pace":
        return (
            pace_load(seconds, float(speed or 0), 1000 / float(inputs.threshold_pace or 1), 2),
            method,
        )
    if method == "hr_stream" and stream is not None:
        found = hr_stream_detail(stream[0], stream[1], lthr, inputs.rest_hr, top)
        average_ok = _finite(avg_hr) and bool(avg_hr)
        if found is not None and (found[1] >= MIN_STREAM_COVERAGE * seconds or not average_ok):
            return found[0], method
    return hr_load(seconds, float(avg_hr or 0), lthr, inputs.rest_hr, top), "hr"


def fingerprint(method: str | None, fam: str, row: dict[str, Any], inputs: Inputs) -> str:
    """What a stored load was computed from; a change in any of it means computing again."""
    import hashlib

    text = "|".join(
        str(row.get(k))
        for k in ("moving_s", "elapsed_s", "norm_power", "avg_power", "avg_hr", "avg_speed")
    )
    text += f"|{row.get('stream_key')}|{method}|{fam}|{inputs.key(fam)}|v4"
    return hashlib.sha256(text.encode()).hexdigest()[:24]


# Methods from most to least telling, to choose between two records of one session.
_QUALITY = {"power": 4, "hr_stream": 3, "pace": 2, "hr": 1, None: 0}


def _in_order(item: dict[str, Any]) -> tuple[bool, Any, str]:
    return item.get("start") is None, item.get("start") or 0, str(item.get("id"))


def _worth(item: dict[str, Any]) -> tuple[bool, int]:
    return not item.get("given"), _QUALITY.get(item["method"], 0)


def without_duplicates(
    items: list[dict[str, Any]], gave_way: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """One session stored twice (e.g. a Zwift ride from Garmin and from Strava that were not
    merged) counts once: two activities of the same family that overlap for more than half of
    the shorter one keep the better-measured record. With ``given`` on the items a record of
    your own wins from one marked as a training you give. ``gave_way`` gets per record that is
    left out the one it gave way to."""
    # Same result as comparing every pair, without the quadratic cost: each kept record
    # carries its start and end in seconds once, and a new one is compared only with the kept
    # records of its own family, in the order they were kept.
    keep: list[dict[str, Any]] = []
    spans: dict[str, list[tuple[float, float, float, int]]] = {}
    for item in sorted(items, key=_in_order):
        start = item.get("start")
        if start is None:
            keep.append(item)
            continue
        b0 = start.timestamp()
        seconds = item["seconds"]
        b1 = b0 + seconds
        family = spans.setdefault(item["family"], [])
        # Records come by start time, so one that ended by this start can overlap no later
        # one: drop it, which keeps the comparison to the records still running.
        family[:] = [span for span in family if span[1] > b0]
        twin = None
        for index, (a0, a1, other_seconds, position) in enumerate(family):
            if min(a1, b1) - max(a0, b0) > 0.5 * min(other_seconds, seconds):
                twin = (index, position)
                break
        if twin is None:
            family.append((b0, b1, seconds, len(keep)))
            keep.append(item)
        elif _worth(item) > _worth(keep[twin[1]]):
            if gave_way is not None:
                lost = keep[twin[1]]["id"]
                gave_way.update({i: item["id"] for i, to in gave_way.items() if to == lost})
                gave_way[lost] = item["id"]
            keep[twin[1]] = item
            family[twin[0]] = (b0, b1, seconds, twin[1])
        elif gave_way is not None:
            gave_way[item["id"]] = keep[twin[1]]["id"]
    return keep
