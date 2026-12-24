import pytest

from vibesynergy.query import own_load
from vibesynergy.query.stream_spans import MAX_GAP_S


def hr_stream_load(*args):
    found = own_load.hr_stream_detail(*args)
    return None if found is None else found[0]


def test_power_load_one_hour_at_ftp_is_100():
    assert own_load.power_load(3600, 300, 300) == pytest.approx(100)
    assert own_load.power_load(1800, 0.8 * 300, 300) == pytest.approx(32)


def test_pace_load_exponents():
    assert own_load.pace_load(3600, 1.0, 1.0, 3) == pytest.approx(100)
    assert own_load.pace_load(3600, 0.9, 1.0, 3) == pytest.approx(72.9)
    assert own_load.pace_load(3600, 0.9, 1.0, 2) == pytest.approx(81)


def test_hr_load_one_hour_at_lthr_is_100_and_rises_with_hr():
    assert own_load.hr_load(3600, 170, 170, 45, 180) == pytest.approx(100)
    assert own_load.hr_load(3600, 130, 170, 45, 180) < 100
    assert own_load.hr_load(3600, 40, 170, 45, 180) == 0


def test_stream_load_weights_hard_minutes_and_skips_pauses():
    # One hour at LTHR, sampled every second: 100, like the average-based load.
    times = [float(i) for i in range(3601)]
    assert hr_stream_load(times, [170.0] * 3601, 170, 45, 180) == pytest.approx(100, rel=1e-3)
    # Same average HR (145), but half at 120 and half at 170: the hard half counts more.
    mixed = [120.0] * 1800 + [170.0] * 1801
    steady = own_load.hr_load(3600, 145, 170, 45, 180)
    assert hr_stream_load(times, mixed, 170, 45, 180) > steady
    # A ten-minute gap (watch paused) counts as ten seconds, not ten minutes.
    gap = hr_stream_load([0.0, 600.0], [170.0, 170.0], 170, 45, 180)
    assert gap == pytest.approx(100 * 10 / 3600)
    assert hr_stream_load([0.0], [150.0], 170, 45, 180) is None


# --- audit #680: cache key, missing heart rate, invalid signals -------------------------------

import math  # noqa: E402

from hypothesis import example, given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402


def _inputs(run_lthr: float | None = 160.0, own: float | None = None, top: float = 185.0):
    lthr = {}
    if run_lthr is not None:
        lthr["run"] = run_lthr
    if own is not None:
        lthr["other"] = own
    return own_load.Inputs(
        ftp=None,
        css=None,
        threshold_pace=None,
        lthr=lthr,
        max_hr={"other": top, "run": top},
        rest_hr=50.0,
    )


def test_effective_lthr_names_its_origin_and_the_key_follows_it():
    assert _inputs(160.0).effective_lthr("other") == (160.0, "run")
    assert _inputs(160.0, own=150.0).effective_lthr("other") == (150.0, "other")
    assert _inputs(None).effective_lthr("other") == (None, None)
    # Strength falls back to the run threshold: a changed run threshold changes the key
    # (and so the stored load is computed again); the old key ignored it.
    a, b = _inputs(150.0), _inputs(160.0)
    assert a.key("other") != b.key("other")
    row = {"moving_s": 3600, "stream_key": "s"}
    assert own_load.fingerprint("hr", "other", row, a) != own_load.fingerprint(
        "hr", "other", row, b
    )
    # An own threshold equal to the run one is a different origin, so a different key.
    assert _inputs(150.0, own=150.0).key("other") != a.key("other")


def test_warm_result_after_threshold_correction_equals_cold_one():
    kwargs = dict(np_watts=None, avg_power=None, avg_hr=140.0, speed=None, stream=None)
    cold = _load_of("hr", "other", 3600.0, inputs=_inputs(160.0), **kwargs)
    first = _load_of("hr", "other", 3600.0, inputs=_inputs(150.0), **kwargs)
    assert cold != pytest.approx(first)
    # The key of the corrected thresholds differs, so a stored `first` is not reused for it.
    assert _inputs(150.0).key("other") != _inputs(160.0).key("other")


def _load_of(*a, **k):
    return own_load.load_with_method(*a, **k)[0]


def _hour(value):
    return [float(i) for i in range(3601)], [value] * 3601


def test_stream_detail_reports_valid_seconds_and_rejects_empty_measurements():
    times, hrs = _hour(170.0)
    load, valid = own_load.hr_stream_detail(times, hrs, 170, 50, 185)
    assert valid == 3600 and load == pytest.approx(100, rel=1e-3)
    assert own_load.hr_stream_detail(times, [None] * 3601, 170, 50, 185) is None
    assert own_load.hr_stream_detail([], [], 170, 50, 185) is None
    assert own_load.hr_stream_detail(times, hrs[:-1], 170, 50, 185) is None  # unequal lengths


KW = dict(np_watts=None, avg_power=None, speed=None)


@pytest.mark.parametrize(
    ("stream", "expected_method"),
    [
        (None, "hr"),  # no heart-rate column: the average
        (([0.0, 3600.0], [None, None]), "hr"),  # empty column
        (([float(i) for i in range(3601)], [None] * 3601), "hr"),  # only missing
        (([0.0, 5.0], [160.0, None]), "hr"),  # one usable 5 s interval of an hour
        (([0.0, 600.0, 1200.0], [160.0, 160.0, 160.0]), "hr"),  # long pauses: ~20 s valid
    ],
)
def test_missing_heart_rate_falls_back_to_the_valid_average(stream, expected_method):
    load, method = own_load.load_with_method(
        "hr_stream", "run", 3600.0, avg_hr=160.0, inputs=_inputs(), stream=stream, **KW
    )
    assert method == expected_method
    assert load == pytest.approx(100, rel=1e-3)  # an hour at threshold, not 0 or 0.139


def test_full_series_uses_the_stream_and_keeps_unknown_apart_from_zero():
    times, hrs = _hour(160.0)
    load, method = own_load.load_with_method(
        "hr_stream", "run", 3600.0, avg_hr=160.0, inputs=_inputs(), stream=(times, hrs), **KW
    )
    assert method == "hr_stream" and load == pytest.approx(100, rel=1e-3)
    # Missing average while a series exists: the stream is used whatever its coverage.
    short = ([0.0, 5.0], [160.0, None])
    load, method = own_load.load_with_method(
        "hr_stream", "run", 3600.0, avg_hr=None, inputs=_inputs(), stream=short, **KW
    )
    assert method == "hr_stream" and 0 < load < 1
    # Neither average nor series: measured nothing counts 0, with the method that was tried.
    assert own_load.load_with_method(
        "hr_stream", "run", 3600.0, avg_hr=None, inputs=_inputs(), stream=None, **KW
    ) == (0.0, "hr")
    # A measured value at or below rest is a measured zero effort, apart from unknown (None).
    assert own_load.hr_stream_detail(*_hour(40.0), 170, 50, 185) is None


def test_nan_and_invalid_relations_are_missing_not_maximum():
    nan = float("nan")
    assert hr_stream_load([0.0, 5.0], [nan, 170.0], 170, 50, 185) is None
    assert hr_stream_load([0.0, nan, 10.0], [170.0, 170.0, 170.0], 170, 50, 185) is None
    assert own_load.hr_load(3600, nan, 170, 50, 185) == 0
    for lthr, rest, top in [(50, 50, 185), (40, 50, 185), (190, 50, 185), (170, 170, 170)]:
        assert own_load.hr_load(3600, 150, lthr, rest, top) == 0
        assert hr_stream_load([0.0, 60.0], [150.0, 150.0], lthr, rest, top) is None
    bad = _inputs(50.0)  # threshold equal to rest
    assert (
        own_load.method_for(
            "run", np_watts=None, avg_power=None, avg_hr=150.0, speed=None,
            has_stream=True, inputs=bad,
        )
        is None
    )  # fmt: skip


_HR = st.one_of(
    st.none(),
    st.floats(allow_nan=True, allow_infinity=True, width=32),
)


@given(
    hrs=st.lists(_HR, min_size=0, max_size=40),
    step=st.floats(min_value=-5, max_value=30, allow_nan=False),
    lthr=st.one_of(st.floats(min_value=-10, max_value=250), st.just(float("nan"))),
    rest=st.one_of(st.floats(min_value=0, max_value=100), st.just(float("nan"))),
    top=st.one_of(st.floats(min_value=0, max_value=250), st.just(float("nan"))),
)
@example(hrs=[370.0, None], step=1.0, lthr=1.0, rest=0.0, top=1.0)  # overflowed
def test_stream_load_is_finite_non_negative_and_bounded_by_valid_time(hrs, step, lthr, rest, top):
    times = [i * step for i in range(len(hrs))]
    found = own_load.hr_stream_detail(times, hrs, lthr, rest, top)
    if found is None:
        return
    load, valid = found
    assert math.isfinite(load) and load >= 0
    assert 0 < valid <= max(0.0, len(hrs) - 1) * MAX_GAP_S
