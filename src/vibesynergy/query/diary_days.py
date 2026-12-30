"""The day's own numbers for Today → Diary (13-12-2026): overnight HRV, resting heart rate,
the night's sleep, and fitness and form (the same CTL and TSB as Training → Form), per day
of the period. The diary shows them as one compact line above each day's entries, each
number linking to where it is explained."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Engine

from vibesynergy.core.timeutil import Window
from vibesynergy.query import series as qs

# Fitness follows from all training before it. Counted from this many days back it is the same
# to the decimal as from the start of a longer period.
SETTLED_DAYS = 420
WARMUP_DAYS = 126

METRICS = ("hrv.night_avg", "hr.resting", "sleep.score", "sleep.duration")


def _rounded(value: Any) -> float | None:
    return round(float(value), 1) if isinstance(value, int | float) else None


def day_numbers(
    engine: Engine,
    window: Window,
    *,
    period_start: date | None = None,
    athlete: dict[str, Any] | None = None,
    raw=None,
    parquet=None,
) -> dict[str, dict[str, Any]]:
    """``{"2026-12-13": {"hrv": 52.0, "rhr": 48.0, "sleep_score": 82.0, "sleep_s": 25920.0,
    "ctl": 61.2, "tsb": -5.1}}``: only the days with at least one number, only the numbers
    the day has. ``period_start``: where the whole period starts, when ``window`` is a part of
    it; fitness and form are then those of the whole period."""
    earlier = (window.start - period_start).days if period_start else 0
    found = qs.series(engine, list(METRICS), window, granularity="day", max_points=10_000)
    names = dict(zip(METRICS, ("hrv", "rhr", "sleep_score", "sleep_s"), strict=True))
    columns = found.get("columns") or []
    days: dict[str, dict[str, Any]] = {}
    for row in found.get("rows") or []:
        values = dict(zip(columns, row, strict=False))
        day = str(values.get("period"))[:10]
        numbers = {names[m]: _rounded(values.get(m)) for m in METRICS}
        numbers = {k: v for k, v in numbers.items() if v is not None}
        if numbers:
            days[day] = numbers
    try:
        from vibesynergy.query import training

        load = training.training_load(
            engine,
            window,
            athlete=athlete,
            load="vibesynergy",
            warmup_days=min(earlier + WARMUP_DAYS, SETTLED_DAYS),
            raw=raw,
            parquet=parquet,
        )
    except Exception:  # no load model yet (no thresholds): the other numbers still show
        load = {"rows": []}
    at = {name: i for i, name in enumerate(load.get("columns") or [])}
    for row in load.get("rows") or [] if {"date", "ctl", "tsb"} <= set(at) else []:
        day, ctl, tsb = row[at["date"]], row[at["ctl"]], row[at["tsb"]]
        if not (ctl or tsb):
            continue  # no training in the warm-up: fitness 0 says nothing
        entry = days.setdefault(str(day), {})
        entry["ctl"], entry["tsb"] = _rounded(ctl), _rounded(tsb)
    return days
