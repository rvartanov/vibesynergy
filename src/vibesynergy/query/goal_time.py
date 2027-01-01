"""A goal time against what the athlete can do (docs/design/plan-templates.md).

What they can do now comes from the race predictions (races, tests and best efforts, always
with a band); what training may add is a scenario from the knowledge base, never a promise.
:func:`assess` names the difference and gives race pace for the sessions: that of the goal,
but never faster than what is feasible. The hours of a plan do not follow from a goal time.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from vibesynergy.query import race_predictions

UNKNOWN = "unknown"
WITHIN_REACH = "within_reach"
REALISTIC = "realistic"
AMBITIOUS = "ambitious"
TOO_FAR = "too_far"
_NO_PACE = {"shift": 0.0, "pace_from": None}


def _speed_share(threshold_pace: float, seconds: float, metres: float) -> float:
    """The speed of a time over a distance, as % of the speed at threshold."""
    return 100 * threshold_pace / (seconds / metres * 1000)


def _usable(effort: dict[str, Any], metres: float, today: date, band: dict[str, float]) -> bool:
    """Whether an effort says enough about ``metres`` now: an old or far one must not take
    the place of one that does, however fast it was."""
    if not effort.get("seconds") or not effort.get("distance_m"):
        return False
    age = (today - date.fromisoformat(str(effort["date"])[:10])).days
    known = race_predictions.certainty(metres / effort["distance_m"], age)
    return age >= 0 and known in band


def _state(goal_s: float, now: float, feasible: dict[str, float], band: float) -> str:
    if goal_s >= now:
        return WITHIN_REACH
    if goal_s >= feasible["normal"]:
        return REALISTIC
    return AMBITIOUS if goal_s >= feasible["favourable"] * (1 - band) else TOO_FAR


def _feasible(rules: dict[str, Any], now: float, today: date, race_day: date) -> dict[str, float]:
    """Per scenario the time on the race day, with good training until then."""
    weeks = min(max((race_day - today).days / 7, 0), rules["gain_weeks_max"])
    return {
        name: now * (1 - gain * weeks / rules["gain_weeks"]) for name, gain in rules["gain"].items()
    }


def assess_swim(
    kb: dict[str, Any],
    css: float,
    race: str,
    metres: float,
    today: date,
    race_day: date,
    goal_s: float,
) -> dict[str, Any] | None:
    """The judgement on a swim's goal time from CSS (seconds per 100 m): what the swimmer can
    do now lies between the edges of the zone their race is swum in (``measures.swim.race``).
    The pace of the sessions follows CSS, so it does not move. None without such a zone."""
    from vibesynergy.query.thresholds import SWIM_PACE_PCT

    zone = (kb["measures"]["swim"]["race"].get(race) or {}).get("pace_zone")
    if not zone or not 2 <= zone[0] <= len(SWIM_PACE_PCT):
        return None
    slow, fast = (css / SWIM_PACE_PCT[zone[0] - n] * metres / 100 for n in (2, 1))
    now = (fast + slow) / 2
    feasible = _feasible(kb["goal_time"], now, today, race_day)
    return {
        "state": _state(goal_s, now, feasible, (slow - fast) / (slow + fast)),
        "now": {"fast": fast, "likely": now, "slow": slow},
        "feasible": feasible,
        **_NO_PACE,
    }


def assess(
    kb: dict[str, Any],
    efforts: list[dict[str, Any]],
    race: str,
    today: date,
    race_day: date,
    goal_s: float | None = None,
    threshold_pace: float | None = None,
) -> dict[str, Any]:
    """The judgement on ``goal_s`` for the race distance ``race`` (a key of the race
    predictions), with ``now`` (fast, likely, slow), ``feasible`` (per scenario, on the race
    day) and ``shift``: how many points race pace moves from the template's own.
    ``pace_from`` says what set it: the ``goal``; what is ``feasible``, when the goal or the
    template asks more; or the ``method``, when the goal is too far from its race pace (then
    the sessions are not at goal pace) or there is none. Without race pace for this distance,
    or without a threshold, it is None."""
    rules = kb["goal_time"]
    metres = next(m for key, m, _ in race_predictions.TARGETS if key == race)
    usable = [e for e in efforts if _usable(e, metres, today, rules["band"])]
    found = race_predictions.predict(usable, today)["predictions"]
    row = next(r for r in found if r["key"] == race)
    band = rules["band"].get(row.get("certainty"))
    if row["seconds"] is None or band is None:
        return {"state": UNKNOWN, "now": None, "feasible": None, **_NO_PACE}
    now = float(row["seconds"])
    feasible = _feasible(rules, now, today, race_day)
    state = None if goal_s is None else _state(goal_s, now, feasible, band)
    own = kb["measures"]["run"]["race"].get(race, {}).get("pace")
    pace = _NO_PACE
    if own and threshold_pace:
        top = _speed_share(threshold_pace, feasible["normal"], metres) - own[1]
        wanted, source = 0.0, "method"
        if goal_s:
            wanted, source = _speed_share(threshold_pace, goal_s, metres) - sum(own) / 2, "goal"
            if abs(wanted) > rules["shift_max"]:
                wanted, source = math.copysign(rules["shift_max"], wanted), "method"
        if wanted > top:
            wanted, source = top, "feasible"
        pace = {"shift": math.floor(wanted * 10) / 10, "pace_from": source}
    return {
        "state": state,
        "now": {"fast": now * (1 - band), "likely": now, "slow": now * (1 + band)},
        "feasible": feasible,
        "from": row["from"],
        "certainty": row["certainty"],
        **pace,
    }
