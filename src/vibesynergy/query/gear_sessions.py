"""One gear per session (#1227): a session that two devices or services recorded is on one
bike or one pair of shoes, once.

Which records are one session is the rule of every other total (``training.counting_records``).
Its gear is your own choice on either record (the latest one when they differ), else the gear a
service gave, else the sport's default. Its distance is the longest of its records, so wear
loses no kilometres; the other totals take the record that counts. ``adjustments`` is what
that adds to, or takes off, the totals a service reports itself; those stay as the service
gives them, also when it counted both records."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from vibesynergy.query import gear_cache

Row = dict[str, Any]
Totals = dict[str, dict[str, Any]]


def counting_record(engine: Any, days: list[date]) -> dict[str, str]:
    """Per second record of a session the record that counts. ``days``: of every activity.
    Kept until the activities change; a gear choice does not change it."""
    from vibesynergy.query import training

    if not days:
        return {}
    return gear_cache.cached(
        engine,
        "counting_record",
        lambda: training.counting_records(engine, min(days), max(days), read_streams=False),
        activities_only=True,
    )


def latest(own: list[tuple[str | None, datetime]]) -> str | None:
    """The gear of your latest choice; None when that was "no gear"."""
    return max(own, key=lambda choice: choice[1])[0]


def sessions(rows: Iterable[Row]) -> list[list[Row]]:
    """The records per session, the one that counts first."""
    found: dict[str, list[Row]] = {}
    for row in rows:
        records = found.setdefault(row["session"], [])
        records.insert(0 if row["group_id"] == row["session"] else len(records), row)
    return list(found.values())


def _add(out: Totals, ref: str, sign: int, metres: float, day: str) -> None:
    entry = out.setdefault(ref, {"count": 0, "m": 0.0, "last": None})
    entry["count"] += sign
    entry["m"] += sign * metres
    if sign > 0:
        entry["last"] = max(filter(None, (entry["last"], day)))


def _choice(records: list[Row]) -> tuple[str | None, str | None]:
    """The gear a session counts on and how it got it: your own choice on any of its records,
    else the gear a service gave, else a default."""
    own = [choice for r in records for choice in r["own"]]
    if own:
        return latest(own), "own"
    for how, key in (("source", "base"), ("default", "default")):
        if ref := next((r[key] for r in records if r[key]), None):
            return ref, how
    return None, None


def counted(rows: Iterable[Row]) -> dict[str, tuple[str | None, str | None]]:
    """Per record of a session that was recorded twice the gear the session counts on, for the
    page of that record. Gear a service gave a record itself stays in that service's total."""
    out = {}
    for records in sessions(rows):
        if len(records) < 2:
            continue
        ref, how = _choice(records)
        for r in records:
            out[r["group_id"]] = (r["base"], how) if how == "source" and r["base"] else (ref, how)
    return out


def adjustments(rows: Iterable[Row]) -> Totals:
    """What your choices and the defaults add to (or take off) each item's own totals, a
    session once. ``rows``: ``workouts._group_gear``."""
    out: Totals = {}
    for records in sessions(rows):
        ref, how = _choice(records)
        if how == "source":
            continue  # the service has it in its total
        given = [r for r in records if r["base"]]
        for r in given:
            if r["base"] != ref:
                _add(out, r["base"], -1, r["m"], r["date"])
        if ref and all(r["base"] != ref for r in given):
            # The longest: the record that counts can be the short one, and wear is real.
            _add(out, ref, 1, max(r["m"] for r in records), records[0]["date"])
    return out
