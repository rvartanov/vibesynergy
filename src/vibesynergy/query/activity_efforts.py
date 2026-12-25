"""Best efforts inside one activity: its power curve and its fastest splits.

Computed from the stored stream of the activity (no Garmin call): best average power per
duration, and the fastest time over each distance (stretches faster than running, such as a
bike or car mid-activity, are left out, as in the period curves of ``training``).
``best_before`` gives what to compare them with: the best of the same sport in the days before.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import sport_family, training
from vibesynergy.query.views import resolve_activity
from vibesynergy.store.parquet import ParquetStore
from vibesynergy.store.schema import activity_unified

log = logging.getLogger(__name__)


def power_curve(table, durations: tuple[int, ...] = training.CURVE_DURATIONS) -> list[dict]:
    """Best average watts per duration in one stream table (durations longer than the
    activity are left out)."""
    if "power" not in table.column_names:
        return []
    power = training._per_second(table)
    out = []
    for seconds in durations:
        avg = training._best_rolling_mean(power, seconds)
        if avg is not None:
            out.append({"seconds": seconds, "watts": round(avg, 1)})
    return out


def fastest_splits(table, distances: tuple[float, ...] = training.BEST_DISTANCES) -> list[dict]:
    """Fastest time per distance in one stream table; distances not covered are left out."""
    if "dist" not in table.column_names:
        return []
    times = [v.timestamp() for v in table.column("t").to_pylist()]
    dist = table.column("dist").to_pylist()
    pairs = [(s, d) for s, d in zip(times, dist, strict=True) if d is not None]
    if len(pairs) < 2:
        return []
    pieces = training._running_pieces(pairs)
    out = []
    for target in distances:
        found = [f for piece in pieces if (f := training._fastest(piece, target)) is not None]
        if found:
            seconds = min(found)
            out.append(
                {
                    "distance_m": target,
                    "seconds": round(seconds, 1),
                    "s_per_km": round(seconds / target * 1000, 1),
                }
            )
    return out


# How far back an activity is compared with your own earlier ones.
BEFORE_DAYS = 90
# The sports with a comparison; power of a run and of a ride are never compared.
_COMPARED = ("run", "ride")


@lru_cache(maxsize=1024)
def _of_stream(
    parquet: ParquetStore, key: str, stamp: str, running: bool
) -> tuple[tuple[dict, ...], tuple[dict, ...]]:
    """(power curve, fastest splits) of one stream file. Kept per version of the file
    (``stamp``): a comparison reads every stream of the days before."""
    try:
        table = parquet.read_stream(key)
        return tuple(power_curve(table)), tuple(fastest_splits(table) if running else ())
    except (ArithmeticError, IndexError, KeyError, OSError, TypeError, ValueError):
        # An odd stream (times out of order, a broken file) costs the efforts, never the
        # activity's other details.
        log.warning("efforts of stream %s could not be computed", key, exc_info=True)
        return (), ()


def _efforts(parquet: ParquetStore, key: str | None, sport: str | None):
    stamp = parquet.stream_stamp(key) if key else None
    if not key or stamp is None:
        return (), ()
    return _of_stream(parquet, key, stamp, sport_family.classify(sport) == "run")


def for_activity(engine: Engine, parquet: ParquetStore, activity_id: str) -> dict[str, Any]:
    """``{"power_curve": [...], "fastest_splits": [...]}`` of one activity; both empty
    when it has no stream. Fastest splits are for running activities only."""
    group = resolve_activity(engine, activity_id)
    with engine.connect() as conn:
        row = conn.execute(
            select(activity_unified.c.stream_key, activity_unified.c.sport).where(
                activity_unified.c.group_id == group
            )
        ).first()
    curve, splits = _efforts(parquet, row.stream_key, row.sport) if row else ((), ())
    return {
        "activity": group,
        "power_curve": [dict(p) for p in curve],
        "fastest_splits": [dict(p) for p in splits],
    }


def best_before(engine: Engine, parquet: ParquetStore, activity_id: str) -> dict[str, Any]:
    """The best of the same sport in the ``BEFORE_DAYS`` days before one activity, in the
    form of ``for_activity``: ``{"days", "power_curve", "fastest_splits"}``. A duration or
    distance no earlier activity covers is left out; other sports than ``_COMPARED`` have
    none."""
    group = resolve_activity(engine, activity_id)
    t = activity_unified
    out: dict[str, Any] = {"days": BEFORE_DAYS, "power_curve": [], "fastest_splits": []}
    with engine.connect() as conn:
        this = conn.execute(
            select(t.c.start_utc, t.c.local_date, t.c.sport).where(t.c.group_id == group)
        ).first()
        family = sport_family.classify(this.sport) if this else None
        if this is None or family not in _COMPARED:
            return out
        earlier = conn.execute(
            select(t.c.stream_key, t.c.sport).where(
                t.c.group_id != group,
                t.c.start_utc < this.start_utc,
                t.c.local_date >= this.local_date - timedelta(days=BEFORE_DAYS),
                t.c.stream_key.is_not(None),
            )
        ).all()
    watts: dict[int, dict] = {}
    times: dict[float, dict] = {}
    for row in earlier:
        if sport_family.classify(row.sport) != family:
            continue
        curve, splits = _efforts(parquet, row.stream_key, row.sport)
        for p in curve:
            if p["watts"] > watts.get(p["seconds"], {}).get("watts", 0):
                watts[p["seconds"]] = p
        for p in splits:
            if p["seconds"] < times.get(p["distance_m"], {}).get("seconds", float("inf")):
                times[p["distance_m"]] = p
    out["power_curve"] = [dict(watts[k]) for k in sorted(watts)]
    out["fastest_splits"] = [dict(times[k]) for k in sorted(times)]
    return out
