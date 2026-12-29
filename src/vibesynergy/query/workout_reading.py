"""What turns a workout's steps into words an athlete can follow (js/workout_read.js).

How a zone feels, in effort from 1 to 10 and in how well you can talk, comes from the
``[feel]`` table of the ``workout-method`` article. The athlete's own heart rate, pace and
power come from their confirmed thresholds; a shared view never gets those.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import thresholds, workout_method


def _percent(values: tuple[float, ...] | list[float]) -> list[float]:
    return [round(v * 100, 1) for v in values]


def upper_pct() -> dict[str, dict[str, list[float]]]:
    """Per kind of target and sport the top of each zone, in % of the threshold: which zone a
    percentage lies in. Pace is a share of the threshold speed, so its edges turn around.
    Running power has a zone model with its own count of zones; how hard a share of the
    threshold feels follows the seven power zones."""
    power = _percent(thresholds.POWER_PCT)
    return {
        "pct_lthr": {sport: _percent(pct) for sport, pct in thresholds.FRIEL_HR.items()},
        "pct_ftp": {"bike": power, "run": power},
        "pct_pace": {
            "run": _percent([1 / p for p in thresholds.RUN_PACE_PCT]),
            "swim": _percent(thresholds.SWIM_PACE_PCT),
        },
    }


def reading(engine: Engine, *, shared: bool) -> dict[str, Any]:
    """The feel of each zone, the zone edges and, for the athlete alone, their own values."""
    settings = workout_method.load(engine).settings
    run_power = settings.get(workout_method.RUN_POWER)
    out: dict[str, Any] = {
        "feel": settings.get(workout_method.FEEL),
        "upper_pct": upper_pct(),
        # A ride's power as heart rate: the points the method converts with.
        "ride_power": settings.get(workout_method.RIDE_POWER),
        "own": {},
    }
    if shared:
        return out
    current = thresholds.current_values(engine)
    for sport in thresholds.SPORTS:
        values = {
            metric: float(row["value"])
            for metric, row in (current.get(sport) or {}).items()
            if row["value"] is not None
        }
        zones = thresholds.derived_zones(sport, values, run_power)
        if zones:
            out["own"][sport] = {
                "lthr": values.get("lthr"),
                "power": values.get("ftp" if sport == "bike" else "threshold_power"),
                "pace": values.get("css" if sport == "swim" else "threshold_pace"),
                "zones": {kind: found["zones"] for kind, found in zones.items()},
            }
    return out
