"""Ranges for colouring charts by value (#218): per kind of data, which way is worse and the
limits where a value crosses into the warning or danger range.

No limit is invented here. They come from the rules VibeSynergy already judges a day by:

- the safety floor (``safety_floor.THRESHOLDS``, the one rule set of the dashboard, the daily
  coach and the plan checks), applied to the athlete's own 60-day norm where the rule is
  relative to it (resting heart rate);
- the blood-pressure classification of the Body page (``views.BP_CATEGORIES``).

A kind of data without such a rule is left out, so its chart keeps one colour. HRV is not
here: its chart colours each night against the device's own normal band (Recovery), and
form against the form zones of the knowledge base (Training → Form).

A range is ``{"worse": "higher" | "lower", "limits": [...]}`` with the limits from mild to
strict, each ``{"at", "op", "tone", "rule"}``: a value ``op`` ``at`` has crossed it. The
strictest limit of a kind is ``danger``, a milder one before it ``warning``; a value takes
the strictest limit it crossed. ``rule`` names the limit for the key and the tooltip.
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine

from vibesynergy.core.timeutil import Window
from vibesynergy.query import journal, safety_floor, sleep_quality
from vibesynergy.query import series as qs
from vibesynergy.query.views import BP_CATEGORIES

NORM_DAYS = 60  # the same window as the floor's personal baselines (series.baseline)
NORM_MIN = 7  # fewer days than this is no norm (series.baseline)


def _range(worse: str, limits: list[tuple[float, str, str]]) -> dict[str, Any]:
    """Limits from mild to strict as (at, op, rule); the last is danger, the rest warning."""
    last = len(limits) - 1
    return {
        "worse": worse,
        "limits": [
            {"at": at, "op": op, "tone": "danger" if i == last else "warning", "rule": rule}
            for i, (at, op, rule) in enumerate(limits)
        ],
    }


def norm(engine: Engine, metric: str, day: date) -> float | None:
    """The athlete's own norm of ``metric`` before ``day``: the mean of the 60 days before,
    leaving out days tagged sick and nights the sleep check does not count, as the safety
    floor's baselines do. None with fewer than seven days."""
    before = Window(day - timedelta(days=NORM_DAYS), day - timedelta(days=1))
    values = qs.daily_values(engine, [metric], before, exclude_tags=journal.BASELINE_EXCLUDE_TAGS)[
        metric
    ]
    marked = sleep_quality.not_counted_days(engine, metric, before)
    history = [v for d, v in values.items() if d not in marked]
    if len(history) < NORM_MIN:
        return None
    return statistics.fmean(history)


def daily(engine: Engine, day: date) -> dict[str, dict[str, Any]]:
    """Ranges of the daily recovery numbers, for charts that end on ``day``."""
    floor = safety_floor.THRESHOLDS
    out: dict[str, dict[str, Any]] = {
        # Short sleep: the floor's "no hard training" night.
        "sleep.duration": _range("lower", [(floor["short_sleep_s"], "<", "short_sleep")]),
        # A readiness score at or under the floor's low score.
        "recovery.readiness": _range("lower", [(floor["readiness_low"], "<=", "low_readiness")]),
    }
    resting = norm(engine, "hr.resting", day)
    if resting is not None:
        # Resting heart rate this many beats above your own norm.
        limit = round(resting + floor["rhr_up_bpm"], 1)
        out["hr.resting"] = {
            **_range("higher", [(limit, ">=", "rhr_up")]),
            "norm": round(resting, 1),
        }
    return out


def pain() -> dict[str, Any]:
    """Pain 0-10 of a complaint: from the floor's flag (keep hard work easy) to its refuse
    level (rest or very easy)."""
    floor = safety_floor.THRESHOLDS
    return _range(
        "higher",
        [(floor["pain_flag"], ">=", "pain_flag"), (floor["pain_refuse"], ">=", "pain_refuse")],
    )


def blood_pressure() -> dict[str, dict[str, Any]]:
    """Systolic and diastolic from hypertension stage 1 (warning) to stage 2 (danger); the
    "elevated" step has no diastolic side and stays uncoloured."""
    stages = [c for c in BP_CATEGORIES if c[2] is not None]
    return {
        "bp.systolic": _range(
            "higher", [(s, ">=", "bp_" + name.replace(" ", "")) for name, s, _ in stages]
        ),
        "bp.diastolic": _range(
            "higher", [(d, ">=", "bp_" + name.replace(" ", "")) for name, _, d in stages if d]
        ),
    }
