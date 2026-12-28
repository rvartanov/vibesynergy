"""A goal time against what the athlete can do (docs/design/plan-templates.md).

What they can do now comes from the race predictions (races, tests and best efforts, always
with a band); what training may add is a scenario from the knowledge base, never a promise.
:func:`assess` names the difference and gives race pace for the sessions: that of the goal,
but never faster than what is feasible. The hours of a plan do not follow from a goal time.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from vibesynergy.query import race_predictions

UNKNOWN = "unknown"
WITHIN_REACH = "within_reach"
REALISTIC = "realistic"
AMBITIOUS = "ambitious"
TOO_FAR = "too_far"


def _speed_share(threshold_pace: float, seconds: float, metres: float) -> float:
    """The speed of a time over a distance, as % of the speed at threshold."""
    return 100 * threshold_pace / (seconds / metres * 1000)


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
    day) and ``shift``: how many points race pace moves from the template's own."""
    rules = kb["goal_time"]
    found = race_predictions.predict(efforts, today)["predictions"]
    row = next(r for r in found if r["key"] == race)
    band = rules["band"].get(row.get("certainty"))
    if row["seconds"] is None or band is None:
        return {"state": UNKNOWN, "now": None, "feasible": None, "shift": 0.0}
    now = float(row["seconds"])
    weeks = min(max((race_day - today).days / 7, 0), rules["gain_weeks_max"])
    feasible = {
        name: now * (1 - gain * weeks / rules["gain_weeks"]) for name, gain in rules["gain"].items()
    }
    if goal_s is None:
        state = None
    elif goal_s >= now:
        state = WITHIN_REACH
    elif goal_s >= feasible["normal"]:
        state = REALISTIC
    elif goal_s >= feasible["favourable"] * (1 - band):
        state = AMBITIOUS
    else:
        state = TOO_FAR
    shift = 0.0
    if goal_s and threshold_pace:
        own = kb["measures"]["run"]["race"][race]["pace"]
        train = max(goal_s, feasible["normal"])
        share = _speed_share(threshold_pace, train, row["distance_m"])
        most = rules["shift_max"]
        shift = min(max(share - sum(own) / 2, -most), most)
    return {
        "state": state,
        "now": {"fast": now * (1 - band), "likely": now, "slow": now * (1 + band)},
        "feasible": feasible,
        "from": row["from"],
        "certainty": row["certainty"],
        "shift": round(shift, 1),
    }
