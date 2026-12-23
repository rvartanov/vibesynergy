"""Power curve and fastest splits of one activity, from its stored stream (synthetic)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from vibesynergy.derive import unify
from vibesynergy.model import Activity, Stream
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import activity_efforts

DAY = date(2026, 9, 1)
T0 = datetime(2026, 9, 1, 8, tzinfo=UTC)


def _put(rt, records, key):
    stored = rt.raw.put(
        source="files", dataset="test", item_key=key, payload=key.encode(), content_type="x/y"
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="files", raw_item_id=stored.id)


def _run(rt, key, sport, **channels):
    n = len(next(iter(channels.values())))
    times = [T0 + timedelta(seconds=i + 1) for i in range(n)]
    rt.parquet.write_stream(Stream(key, {"t": times, **channels}))
    _put(rt, [Activity(key, T0, DAY, sport, elapsed_s=float(n), fit_id=key)], key)
    unify.rebuild(rt.engine)


def test_power_curve_best_rolling_mean(runtime) -> None:
    power = [100.0] * 60 + [300.0] * 30 + [100.0] * 60
    _run(runtime, "ride-1", "cycling", power=power)
    out = activity_efforts.for_activity(runtime.engine, runtime.parquet, "files:ride-1")
    curve = {c["seconds"]: c["watts"] for c in out["power_curve"]}
    assert curve[15] == pytest.approx(300)
    assert curve[30] == pytest.approx(300)
    assert curve[60] == pytest.approx(200)
    assert 300 not in curve  # longer than the ride is left out
    assert out["fastest_splits"] == []  # a ride has no run splits


def test_fastest_splits_of_a_run(runtime) -> None:
    # 1 km at 4:00/km, then 1 km at 6:00/km.
    dist, d = [], 0.0
    for speed, seconds in ((1000 / 240, 240), (1000 / 360, 360)):
        for _ in range(seconds):
            d += speed
            dist.append(d)
    _run(runtime, "run-1", "running", dist=dist)
    out = activity_efforts.for_activity(runtime.engine, runtime.parquet, "files:run-1")
    best = {s["distance_m"]: s for s in out["fastest_splits"]}
    assert best[1000]["seconds"] == pytest.approx(240, abs=1)
    assert best[1000]["s_per_km"] == pytest.approx(240, abs=1)
    assert 5000 not in best
    assert out["power_curve"] == []


def test_a_swimrun_has_no_running_splits(runtime) -> None:
    dist = [i * 3.0 for i in range(1201)]
    _run(runtime, "sr-1", "swimrun", dist=dist)
    got = activity_efforts.for_activity(runtime.engine, runtime.parquet, "files:sr-1")
    assert got["fastest_splits"] == []


def test_no_stream_gives_empty(runtime) -> None:
    _put(runtime, [Activity("x1", T0, DAY, "running", elapsed_s=600.0, fit_id="x1")], "x1")
    unify.rebuild(runtime.engine)
    out = activity_efforts.for_activity(runtime.engine, runtime.parquet, "files:x1")
    assert out["power_curve"] == [] and out["fastest_splits"] == []


def test_an_odd_stream_costs_only_the_efforts(runtime) -> None:
    # Times out of order: the 1 Hz resample cannot place them.
    times = [T0 + timedelta(seconds=s) for s in (1, 500, 2)]
    runtime.parquet.write_stream(Stream("odd-1", {"t": times, "power": [100.0, 200.0, 150.0]}))
    _put(runtime, [Activity("odd-1", T0, DAY, "cycling", elapsed_s=3.0, fit_id="odd-1")], "odd-1")
    unify.rebuild(runtime.engine)
    out = activity_efforts.for_activity(runtime.engine, runtime.parquet, "files:odd-1")
    assert out["power_curve"] == [] and out["fastest_splits"] == []
