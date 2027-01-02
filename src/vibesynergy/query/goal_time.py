"""A goal time against what the athlete can do (docs/design/plan-templates.md).

What they can do now comes from the race predictions (races, tests and best efforts, always
with a band); what training may add is a scenario from the knowledge base, never a promise.
:func:`assess` names the difference and gives race pace for the sessions: that of the goal,
or what is feasible when the goal asks more; :func:`words` says which in the workouts. The hours
of a plan do not follow from a goal time.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from vibesynergy.core import localisation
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
    own_metres: float | None = None,
) -> dict[str, Any]:
    """The judgement on ``goal_s`` for the race distance ``race`` (a key of the race
    predictions), with ``now`` (fast, likely, slow), ``feasible`` (per scenario, on the race
    day) and ``shift``: how many points race pace moves from the template's own.
    The middle of race pace lies on what set it, and ``pace_from`` says what that is: the
    ``goal``; what is ``feasible``, when the goal or the template asks more; or the ``method``,
    when the goal is too far above its race pace (then the sessions are not at goal pace) or
    there is none. Without race pace for this distance,
    or without a threshold, it is None. ``own_metres``: those of a race a little shorter or
    longer than its distance, over which its time is judged."""
    rules = kb["goal_time"]
    target = next(m for key, m, _ in race_predictions.TARGETS if key == race)
    metres = own_metres or target
    usable = [e for e in efforts if _usable(e, metres, today, rules["band"])]
    found = race_predictions.predict(usable, today)["predictions"]
    row = next(r for r in found if r["key"] == race)
    band = rules["band"].get(row.get("certainty"))
    if row["seconds"] is None or band is None:
        return {"state": UNKNOWN, "now": None, "feasible": None, **_NO_PACE}
    now = float(row["seconds"])
    if metres != target:
        now = race_predictions.riegel_split(now, target, metres)
    feasible = _feasible(rules, now, today, race_day)
    state = None if goal_s is None else _state(goal_s, now, feasible, band)
    own = kb["measures"]["run"]["race"].get(race, {}).get("pace")
    pace = _NO_PACE
    if own and threshold_pace:
        top = _speed_share(threshold_pace, feasible["normal"], metres) - sum(own) / 2
        wanted, source = 0.0, "method"
        if goal_s:
            wanted, source = _speed_share(threshold_pace, goal_s, metres) - sum(own) / 2, "goal"
            if wanted > rules["shift_max"]:
                wanted, source = float(rules["shift_max"]), "method"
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


def paced(
    found: dict[str, Any] | None,
    goal_s: float | None,
    race: str,
    own_metres: float | None = None,
) -> dict[str, Any] | None:
    """What race pace in the sessions is, next to the goal time: that of the ``goal``, what is
    ``feasible``, or that of the ``method``; with the seconds per km of the first two. None
    without a goal time."""
    if found is None or not goal_s:
        return None
    metres = own_metres or next(m for key, m, _ in race_predictions.TARGETS if key == race)
    source = found["pace_from"]
    if source is None:
        # Without a threshold pace the sessions go by heart rate or feel as the method has them:
        # only a pace near what the athlete can do fits that, and not one of an easy goal.
        source = {UNKNOWN: "method", AMBITIOUS: "feasible", TOO_FAR: "feasible"}.get(
            found["state"], "goal"
        )
        if source == "goal" and goal_s > found["now"]["slow"]:
            source = "method"
    seconds = {"goal": goal_s, "feasible": (found["feasible"] or {}).get("normal")}.get(source)
    out: dict[str, Any] = {
        "from": source,
        "goal_s": round(goal_s),
        "asked": round(goal_s / metres * 1000, 1),
    }
    return {**out, "pace": round(seconds / metres * 1000, 1)} if seconds else out


def words(
    kb: dict[str, Any], pace: dict[str, Any] | None, by_pace: bool = False
) -> dict[str, dict[str, str]]:
    """That as a line for the workout (``line``) and, when race pace has a number, as the cue
    of its step (``step``), each per language. A pace is in the athlete's own unit.
    ``by_pace``: steered by pace, the target itself is the pace, and it follows the threshold."""
    table = kb["goal_time"].get("words") or {}
    if by_pace:
        table = {**table, **(kb["goal_time"].get("words_by_pace") or {})}
    if not pace or pace["from"] not in table:
        return {}
    hours, rest = divmod(pace["goal_s"], 3600)
    values = {
        "goal": f"{hours}:{rest // 60:02d}:{rest % 60:02d}"
        if hours
        else f"{rest // 60}:{rest % 60:02d}"
    }
    values |= {k: localisation.pace(1000 / pace[k]) for k in ("pace", "asked") if k in pace}
    found = {"line": table[pace["from"]], **({"step": table["step"]} if "pace" in pace else {})}
    return {k: {at: str(x).format(**values) for at, x in per.items()} for k, per in found.items()}
