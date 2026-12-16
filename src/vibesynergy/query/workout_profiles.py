"""Sport profiles of the workout library (#443): which fields a workout step can have.

The profiles are a table in the knowledge-base article ``workout-method`` (``[profiles.<sport>]``,
read by ``workout_method``): per sport the fields a step may carry (how it ends, which kind of
target, cadence, exercise, reps, weight). The code here only reads that table. It names the
fields a workout's steps use that the sport's profile does not have, so a screen can grey them
with the reason and an AI coach can see them. It is a check, never a gate: nothing is refused.
"""

from __future__ import annotations

from typing import Any

from vibesynergy.query import workout_method

# The profile field a step's target type is (workout_model: pct_ftp, pct_lthr, pct_pace,
# hr_zone, pace_zone).
_TARGET_FIELD = {
    "pct_ftp": "power",
    "pct_lthr": "heart_rate",
    "hr_zone": "heart_rate",
    "pct_pace": "pace",
    "pace_zone": "pace",
}


def profiles(method: workout_method.Method) -> dict[str, list[str]]:
    """Per sport its fields, from the method in use (the article over the seed)."""
    found = method.settings.get(workout_method.PROFILES) or {}
    return {sport: list(entry["fields"]) for sport, entry in found.items()}


def step_fields(step: dict[str, Any]) -> list[str]:
    """The profile fields one step of the workout model uses."""
    used: list[str] = []
    if step.get("until_lap"):
        used.append("lap")
    elif "distance_m" in step:
        used.append("distance")
    elif step.get("duration_s"):
        used.append("time")
    field = _TARGET_FIELD.get((step.get("target") or {}).get("type") or "")
    if field:
        used.append(field)
    if step.get("cadence"):
        used.append("cadence")
    if step.get("kind") == "rest":
        used.append("rest")
    return used


def annotate(steps: list[dict[str, Any]], allowed: list[str] | None) -> list[dict[str, Any]]:
    """The steps as a tree for a screen: each step with ``fields`` (what it uses) and ``off``
    (the fields its sport's profile does not have). Without a profile nothing is off."""
    out: list[dict[str, Any]] = []
    for step in steps:
        if step.get("kind") == "repeat":
            out.append(
                {
                    "kind": "repeat",
                    "times": int(step.get("times") or 1),
                    "steps": annotate(step.get("steps") or [], allowed),
                }
            )
            continue
        used = step_fields(step)
        out.append(
            {
                **{k: v for k, v in step.items() if k != "steps"},
                "fields": used,
                "off": [f for f in used if allowed is not None and f not in allowed],
            }
        )
    return out


def mismatches(tree: list[dict[str, Any]]) -> list[str]:
    """The distinct fields of an annotated tree that do not fit the profile."""
    found: list[str] = []
    for step in tree:
        if step["kind"] == "repeat":
            found += mismatches(step["steps"])
        else:
            found += step["off"]
    return list(dict.fromkeys(found))
