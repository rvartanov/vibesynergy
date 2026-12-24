"""Time in zones counted by VibeSynergy from the stream (12-11-2026)."""

from __future__ import annotations

import pytest

from vibesynergy.query import own_load, zone_times
from vibesynergy.query.stream_spans import valid_spans

INPUTS = own_load.Inputs(
    ftp=250.0,
    css=None,
    threshold_pace=300.0,  # 5:00 per km
    lthr={"run": 160.0, "ride": 150.0},
    max_hr={"run": 185.0, "ride": 180.0, "other": 185.0},
    rest_hr=50.0,
)


def test_seconds_by_zone_counts_each_sample_until_the_next_and_skips_pauses() -> None:
    times = [0.0, 1.0, 61.0, 62.0, 63.0]
    values = [100.0, 150.0, 210.0, None, 150.0]
    # Zones start at 0, 121 and 161. The 60-second gap after 150 counts as MAX_GAP_S; a
    # sample without a value counts nowhere, and the last sample has no time after it.
    assert zone_times.seconds_by_zone(times, values, [0, 121, 161]) == {
        1: 1.0,
        2: zone_times.MAX_GAP_S,
        3: 1.0,
    }


def test_heart_rate_zones_are_the_watchs_of_that_day_and_below_zone_1_counts_nowhere() -> None:
    from datetime import date

    history = {
        "running": [(date(2026, 9, 25), [102.0, 138.0, 145.0, 153.0, 161.0])],
        "swimming": [(date(2026, 9, 25), [96.0, 118.0, 132.0, 141.0, 148.0])],
    }
    day = date(2026, 11, 4)
    run = zone_times.bounds("hr", "run", INPUTS, history=history, day=day)
    assert run == [102.0, 138.0, 145.0, 153.0, 161.0]
    swim = zone_times.bounds("hr", "swim", INPUTS, history=history, day=day)
    assert swim[1] == 118.0  # swimming has its own zones on the watch
    times = [float(i) for i in range(6)]
    values = [90.0, 130.0, 140.0, 165.0, 175.0, 175.0]  # 90 is below zone 1
    assert zone_times.seconds_by_zone(times, values, run) == {1: 1.0, 2: 1.0, 5: 2.0}
    # Before any history: the oldest one; without history at all: Friel's from LTHR.
    assert zone_times.bounds("hr", "run", INPUTS, history=history, day=date(2026, 1, 1)) == run
    friel = zone_times.bounds("hr", "run", INPUTS)
    assert friel[0] == 0.0 and round(friel[1]) == 136  # Z2 starts above 85 % of LTHR 160


def test_time_at_or_above_a_low_maximum_counts_in_the_last_zone_that_is_not_empty() -> None:
    # LTHR 170 with a maximum of 160: zone 4 ends at 160 and zone 5 is empty.
    floors = zone_times._hr_floors("run", 170.0, 160.0)
    times = [float(i) for i in range(5)]
    values = [150.0, 155.0, 160.0, 163.0, 163.0]
    assert zone_times.seconds_by_zone(times, values, floors) == {2: 1.0, 3: 1.0, 4: 2.0}
    # Zones 4 and 5 are both empty with a maximum of 150: it all counts in zone 2.
    lower = zone_times._hr_floors("run", 170.0, 150.0)
    assert zone_times.seconds_by_zone([0.0, 1.0], [150.0, 150.0], lower) == {2: 1.0}


def test_power_only_for_rides_and_pace_only_for_runs() -> None:
    power = zone_times.bounds("power", "ride", INPUTS)
    assert [round(f) for f in power] == [0, 138, 188, 225, 262, 300, 375]
    assert zone_times.bounds("power", "run", INPUTS) == []
    pace = zone_times.bounds("pace", "run", INPUTS)
    assert len(pace) == 7 and pace == sorted(pace)  # slow to fast
    assert zone_times.bounds("pace", "swim", INPUTS) == []


# --- the zone-time cache after a missing stream file (#682) -------------------------------


def _row(rt, group_id: str = "g1") -> None:
    from datetime import UTC, date, datetime

    from vibesynergy.store.schema import activity_unified

    with rt.engine.begin() as conn:
        conn.execute(
            activity_unified.insert().values(
                group_id=group_id,
                subject_id=1,
                start_utc=datetime(2026, 11, 4, 8, 0, tzinfo=UTC),
                local_date=date(2026, 11, 4),
                sport="running",
                stream_key="fit-1",
                primary_source="garmin",
                sources=["garmin:1"],
                updated_at=datetime(2026, 11, 4, 9, 0, tzinfo=UTC),
            )
        )


def _stream(parquet, hr: float) -> None:
    from datetime import UTC, datetime, timedelta

    from vibesynergy.model import Stream

    start = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)
    parquet.write_stream(
        Stream("fit-1", {"t": [start + timedelta(seconds=i) for i in range(6)], "hr": [hr] * 6})
    )


def test_a_missing_stream_is_not_cached_and_counts_when_the_file_is_back(
    runtime, tmp_path, monkeypatch
) -> None:
    from datetime import date

    from vibesynergy.core.timeutil import Window
    from vibesynergy.query import training
    from vibesynergy.store.parquet import ParquetStore
    from vibesynergy.store.schema import activity_zone_own

    class Timeline:
        def on(self, day):
            return INPUTS

    monkeypatch.setattr(training, "threshold_timeline", lambda engine, athlete=None: Timeline())
    _row(runtime)
    parquet = ParquetStore(tmp_path / "parquet")
    window = Window(date(2026, 11, 4), date(2026, 11, 4))

    def stored() -> int:
        with runtime.engine.connect() as conn:
            return len(conn.execute(activity_zone_own.select()).all())

    assert zone_times.for_window(runtime.engine, parquet, window, "hr") == {}
    assert stored() == 0  # nothing final was written for a file that is not there
    _stream(parquet, 150.0)
    first = zone_times.for_window(runtime.engine, parquet, window, "hr")
    assert first == {"g1": {3: 5.0}}  # run LTHR 160: 150 bpm is zone 3
    assert stored() == 1
    # A cache hit does not read the stream again.
    with monkeypatch.context() as local:
        local.setattr(parquet, "read_stream", lambda key: pytest.fail("read again"))
        assert zone_times.for_window(runtime.engine, parquet, window, "hr") == first
    # A new file at the same path is counted again.
    _stream(parquet, 170.0)
    assert zone_times.for_window(runtime.engine, parquet, window, "hr") == {"g1": {5: 5.0}}
    # The file goes missing for a while: the earlier count stays, and nothing is overwritten.
    parquet.stream_path("fit-1").unlink()
    assert zone_times.for_window(runtime.engine, parquet, window, "hr") == {"g1": {5: 5.0}}


def _stream_load(*args):
    found = own_load.hr_stream_detail(*args)
    return None if found is None else found[0]


def test_zone_time_and_load_use_the_same_time_spans() -> None:
    """A step 100 -> 160 bpm in 10 s: both count the 10 s at the value that was held (100)."""
    times = [0.0, 10.0, 20.0]
    hrs = [100.0, 160.0, 160.0]
    assert zone_times.seconds_by_zone(times, hrs, [0, 121]) == {1: 10.0, 2: 10.0}
    up = _stream_load(times, hrs, 160, 50, 185)
    assert up == _stream_load([0.0, 10.0, 20.0], [100.0, 160.0, 160.0], 160, 50, 185)
    spans = list(valid_spans(times, hrs))
    assert spans == [(100.0, 10.0), (160.0, 10.0)]
    # The reverse step is the mirror: 160 held first, then 100.
    step_up = _stream_load([0.0, 10.0], [100.0, 160.0], 160, 50, 185)
    step_down = _stream_load([0.0, 10.0], [160.0, 100.0], 160, 50, 185)
    assert step_up is not None and step_down is not None and step_down > step_up


def test_spans_skip_repeated_times_and_a_backward_clock_and_cap_long_gaps() -> None:
    times = [0.0, 5.0, 5.0, 3.0, 4.0, 100.0]
    values = [150.0, 150.0, 150.0, 150.0, 150.0, 150.0]
    # 0->5 counts 5 s; 5->5 and 5->3 are skipped; 3->4 counts 1 s; 4->100 is capped at 10 s.
    assert list(valid_spans(times, values)) == [(150.0, 5.0), (150.0, 1.0), (150.0, 10.0)]
    assert list(valid_spans([0.0, 1.0, 2.0], [None, 0.0, 150.0])) == []
    # Unequal intervals weigh by their length.
    assert zone_times.seconds_by_zone([0.0, 2.0, 5.0, 6.0], [100, 130, 100, 100], [0, 121]) == {
        1: 3.0,
        2: 3.0,
    }


def test_nan_and_infinite_values_count_in_no_zone() -> None:
    nan, inf = float("nan"), float("inf")
    times = [0.0, 5.0, 10.0, 15.0, 20.0]
    assert zone_times.seconds_by_zone(times, [nan, inf, -inf, None, 150.0], [0, 121, 161]) == {}
    # A non-finite time or unequal lengths give no zone time either.
    assert zone_times.seconds_by_zone([0.0, nan, 10.0], [150.0, 150.0, 150.0], [0, 121]) == {}
    assert zone_times.seconds_by_zone([0.0, 5.0], [150.0], [0, 121]) == {}


def test_zone_time_never_exceeds_valid_measured_time() -> None:
    from hypothesis import given
    from hypothesis import strategies as st

    @given(
        values=st.lists(
            st.one_of(st.none(), st.floats(allow_nan=True, allow_infinity=True)), max_size=30
        )
    )
    def check(values) -> None:
        times = [float(i * 5) for i in range(len(values))]
        zones = zone_times.seconds_by_zone(times, values, [0, 121, 161])
        valid = sum(5.0 for v in values[:-1] if v is not None and v == v and 0 < v < float("inf"))
        assert sum(zones.values()) <= valid
        assert all(s >= 0 for s in zones.values())

    check()
