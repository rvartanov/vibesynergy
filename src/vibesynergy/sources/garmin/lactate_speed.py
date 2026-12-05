"""Garmin's running lactate threshold speed <-> threshold pace in seconds per km.

Garmin keeps the threshold speed (the profile's ``lactateThresholdSpeed`` and the
``speed`` series of its lactate threshold history) as metres per second divided by ten:
its own detected values move in steps of 0.1 km/h, which is 0.0027778 in this unit, and
12.0 km/h is 0.33333. A pace in s/km is therefore ``100 / speed``, and the speed
``100 / pace``. (Until #320 VibeSynergy read the field as seconds per metre.)

Every reader and writer of the field goes through these two functions: the push, its read
back, the profile mapper and the history mapper.
"""

from __future__ import annotations

# Pace (s/km) = PACE_FACTOR / Garmin speed; Garmin speed = PACE_FACTOR / pace.
PACE_FACTOR = 100.0


def to_garmin(pace_s_per_km: float) -> float:
    """The value Garmin's lactate threshold speed field takes for a pace in s/km."""
    pace = float(pace_s_per_km)
    if pace <= 0:
        raise ValueError("threshold pace must be positive")
    return round(PACE_FACTOR / pace, 5)


def to_pace(speed: float | int | None) -> float | None:
    """Pace in s/km (one decimal) for Garmin's lactate threshold speed; None without one."""
    if not isinstance(speed, (int, float)) or isinstance(speed, bool) or speed <= 0:
        return None
    return round(PACE_FACTOR / float(speed), 1)
