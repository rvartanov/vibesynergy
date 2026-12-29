"""The long brick of a full-distance triathlon as a pair (BRICK-2, #786): a long ride with
race-pace blocks and, the same day, a run of 30 to 45 minutes straight after it.

The rule is data in the season method, ``[brick_pair.<distance>]``: ``last_weeks`` (the
window before the A race), ``count_min`` and ``count_max``, ``ride_min`` and ``ride_max``
(minutes), ``run_min`` and ``run_max``, ``days_before_race`` (the last pair is at least that
many days before the race) and ``ride_templates`` (the ride templates with race-pace blocks
and no cool-down, BRICK-4). A rule of a plan template (``template_season``) may name its
brick runs too (``run_templates``). :func:`count` counts only pairs that meet every part and names
the constraint that most often blocks a missing one. A ride and a run the athlete or the AI
coach wrote as parts of one multisport (a race simulation) have no template: together they are
a pair on their minutes and day.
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


def _follows(run: dict[str, Any], ride: dict[str, Any]) -> bool:
    """Whether the run comes straight after the ride, as far as the plan says: parts of a
    planned multisport are in one group with the run later; other sessions have the same time
    of day, or one of them names none. A part of a multisport and a session outside it are two
    workouts."""
    from vibesynergy.query import multisport

    a, b = multisport.slot_part(ride.get("slot")), multisport.slot_part(run.get("slot"))
    if a is not None or b is not None:
        return a is not None and b is not None and a[0] == b[0] and b[1] > a[1]
    return same_time(ride.get("time"), run.get("time"))


def same_time(a: Any, b: Any) -> bool:
    """Whether two sessions of one day can be one brick by their times of day: the same time,
    or one of them names none."""
    return len({a, b} - {None, ""}) < 2


def _own_part(session: dict[str, Any]) -> bool:
    """A part of a planned multisport in someone's own words: no template says what it is."""
    from vibesynergy.query import multisport

    return not session.get("template") and multisport.slot_part(session.get("slot")) is not None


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
    if best.get("template") not in r["ride_templates"] and not _own_part(best):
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
                s.get("role") == "brick"
                or s.get("template") in ("run_brick", *(r.get("run_templates") or ()))
                or _own_part(s)
            ):
                slot["run"].append(s)
    valid = 0
    blocked: Counter[str] = Counter()
    for iso, found in sorted(days.items()):
        long_rides = [s for s in found["ride"] if s["minutes"] >= r["ride_min"]]
        if not found["run"] and not long_rides:
            continue
        day = date.fromisoformat(iso)
        # Each brick run with the rides it follows; a run that follows none is no pair.
        tries = []
        for run in found["run"]:
            rides = [s for s in found["ride"] if _follows(run, s)]
            why = _problem(day, rides, run, r, race)
            tries.append("run_apart" if why == "no_ride" and found["ride"] else why)
        if not tries:
            tries.append(_problem(day, found["ride"], None, r, race))
        why = None if None in tries else tries[0]
        if why is None:
            valid += 1
        else:
            blocked[why] += 1
    if not blocked:
        return valid, None if valid else "no_run"
    return valid, blocked.most_common(1)[0][0]


class Planner:
    """Which weeks of a season get a long brick pair (BRICK-2, #829). The candidate weeks are
    the load weeks without a race that reach into the rule's window; ``count_min`` of them,
    the last one and the ones a few weeks before it, get a pair. A week that cannot hold one
    (no long ride on a free day, a fixed or hard moment that day) passes its turn to the next
    candidate."""

    def __init__(self, r: dict[str, Any], race: date, weeks: list[dict[str, Any]], busy: set[date]):
        self.rule = r
        first = race - timedelta(weeks=int(r["last_weeks"]))
        last = race - timedelta(days=int(r["days_before_race"]))
        self.first, self.last = first, last
        self.candidates = [
            w["monday"]
            for w in weeks
            if w["kind"] == "load"
            and w["monday"] + timedelta(days=6) >= first
            and w["monday"] <= last
            and not any(w["monday"] <= d <= w["monday"] + timedelta(days=6) for d in busy)
        ]
        n = int(r["count_min"])
        spots = len(self.candidates)
        # The last candidate and the ones before it, a few weeks apart: the long ride has the
        # build-up weeks before the first pair (``LongSessions``).
        gap = max(2, (spots - 1) // max(n, 1))
        self.targets = {self.candidates[spots - 1 - i * gap] for i in range(n) if i * gap < spots}
        self.need = len(self.targets)
        self.made_n = 0
        self.short: list[str] = []  # weeks whose long ride could not grow to the pair's ride

    def wants(self, monday: date) -> bool:
        """Whether this week should hold a pair: it is a target, or too few candidates are
        left for the pairs still needed."""
        if self.need <= 0 or monday not in self.candidates:
            return False
        left = len(self.candidates) - self.candidates.index(monday)
        return monday in self.targets or left <= self.need

    def made(self) -> None:
        self.need -= 1
        self.made_n += 1

    def in_window(self, day: date) -> bool:
        return self.first <= day <= self.last

    def note(self) -> dict[str, Any]:
        """The season's line when fewer pairs than the rule asks are planned (#829)."""
        r = self.rule
        why = (
            "de lange rit kan in de stappen van de kennisbank niet op tijd groeien naar "
            f"{r['ride_min'] / 60:g} uur"
            if self.short
            else "er is geen vrije dag met een lange rit in het venster"
        )
        return {
            "kind": "brick_pair",
            "rule": "brick_pair",
            "weeks": list(self.short),
            "text": f"Minder dan {r['count_min']:.0f} lange bricks (rit plus loop) gepland: {why}.",
        }
