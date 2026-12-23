"""Best efforts inside one activity: its power curve and its fastest splits.

Computed from the stored stream of the activity (no Garmin call): best average power per
duration, and the fastest time over each distance (stretches faster than running, such as a
bike or car mid-activity, are left out, as in the period curves of ``training``).
"""

from __future__ import annotations

import logging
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
    out: dict[str, Any] = {"activity": group, "power_curve": [], "fastest_splits": []}
    if row is None or not row.stream_key or not parquet.stream_path(row.stream_key).exists():
        return out
    try:
        table = parquet.read_stream(row.stream_key)
        curve = power_curve(table)
        splits = fastest_splits(table) if sport_family.classify(row.sport) == "run" else []
    except (ArithmeticError, IndexError, KeyError, OSError, TypeError, ValueError):
        # An odd stream (times out of order, a broken file) costs the efforts, never the
        # activity's other details.
        log.warning("efforts of %s could not be computed", group, exc_info=True)
        return out
    out["power_curve"], out["fastest_splits"] = curve, splits
    return out
