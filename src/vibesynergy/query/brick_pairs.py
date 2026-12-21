"""The long brick of a full-distance triathlon as a pair (BRICK-2, #786): a long ride with
race-pace blocks and, the same day, a run of 30 to 45 minutes straight after it.

The rule is data in the season method, ``[brick_pair.<distance>]``: ``last_weeks`` (the
window before the A race), ``count_min`` and ``count_max``, ``ride_min`` and ``ride_max``
(minutes), ``run_min`` and ``run_max``, ``days_before_race`` (the last pair is at least that
many days before the race) and ``ride_templates`` (the ride templates with race-pace blocks
and no cool-down, BRICK-4). :func:`count` counts only pairs that meet every part and names
the constraint that most often blocks a missing one.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any

from vibesynergy.query import season_method

NUMBERS = ("last_weeks", "count_min", "count_max", "ride_min", "ride_max", "run_min", "run_max")


def rule(kb: Any, distance: str) -> dict[str, Any] | None:
    """The distance's pair rule, or None when the method has no complete one."""
    if not isinstance(kb, dict):
        return None
    table = (kb.get("brick_pair") or {}).get(distance)
    if not isinstance(table, dict):
        return None
    found: dict[str, Any] = {}
    for key in (*NUMBERS, "days_before_race"):
        value = season_method.number(kb, "brick_pair", distance, key)
        if value is None:
            return None
        found[key] = value
    templates = table.get("ride_templates")
    if not isinstance(templates, list) or not templates:
        return None
    found["ride_templates"] = [str(t) for t in templates]
    return found


def _problem(
    day: date, rides: list[dict[str, Any]], run: dict[str, Any] | None, r: Any, race: date
):
    """The first constraint a candidate day does not meet, or None for a valid pair."""
    if day < race - timedelta(weeks=int(r["last_weeks"])):
        return "too_early"
    if day > race - timedelta(days=int(r["days_before_race"])):
        return "too_late"
    if not rides:
        return "no_ride"
    if run is None:
        return "no_run"
    best = max(rides, key=lambda s: s["minutes"])
    if best["minutes"] < r["ride_min"]:
        return "ride_short"
    if best["minutes"] > r["ride_max"]:
        return "ride_long"
    if best.get("template") not in r["ride_templates"]:
        return "ride_template"
    if run["minutes"] < r["run_min"]:
        return "run_short"
    if run["minutes"] > r["run_max"]:
        return "run_long"
    return None


def count(season: dict[str, Any], r: dict[str, Any]) -> tuple[int, str | None]:
    """(valid pairs, the constraint that blocks most candidate days or None). A candidate
    day has a brick run or a ride of at least ``ride_min`` minutes."""
    if not season.get("race_date"):
        return 0, None
    race = date.fromisoformat(season["race_date"])
    days: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for w in season["weeks"]:
        for s in w["sessions"]:
            if s.get("fixed"):
                continue
            slot = days.setdefault(s["date"], {"ride": [], "run": []})
            if s.get("sport") == "ride":
                slot["ride"].append(s)
            elif s.get("sport") == "run" and (
                s.get("role") == "brick" or s.get("template") == "run_brick"
            ):
                slot["run"].append(s)
    valid = 0
    blocked: Counter[str] = Counter()
    for iso, found in sorted(days.items()):
        long_rides = [s for s in found["ride"] if s["minutes"] >= r["ride_min"]]
        if not found["run"] and not long_rides:
            continue
        run = found["run"][0] if found["run"] else None
        why = _problem(date.fromisoformat(iso), found["ride"], run, r, race)
        if why is None:
            valid += 1
        else:
            blocked[why] += 1
    if not blocked:
        return valid, None if valid else "no_run"
    return valid, blocked.most_common(1)[0][0]
