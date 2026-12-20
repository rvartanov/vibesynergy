"""#738: swims have intensity and endurance, the long swim before an open-water race is
continuous, and a swim's planned time follows its pace zones. Synthetic steps only."""

from __future__ import annotations

import pytest

from vibesynergy.query import (
    plan_builder,
    thresholds,
    workout_library,
    workout_method,
    workout_model,
)


def _steps(text: str) -> list[dict]:
    return workout_model.parse_intervals(text).steps


def test_a_swim_step_takes_its_distance_at_its_zone_pace() -> None:
    easy = _steps("- 400mtr Z1 Pace")
    steady = _steps("- 400mtr Z2 Pace")
    hard = _steps("- 400mtr Z5 Pace")
    seconds = [workout_model.swim_seconds(s) for s in (easy, steady, hard)]
    assert seconds[0] > seconds[1] > seconds[2]
    # Zone 2 of the reference CSS: the middle of its edges, % of CSS speed.
    edges = [1 / p for p in thresholds.SWIM_PACE_PCT]
    expected = 400 / 100 * workout_model.SWIM_CSS_S_PER_100 * (edges[0] + edges[1]) / 2
    assert seconds[1] == pytest.approx(expected, abs=1)


def test_a_step_without_a_zone_counts_as_steady_and_rests_are_added() -> None:
    plain = _steps("- 400mtr")
    zoned = _steps("- 400mtr Z2 Pace")
    assert workout_model.swim_seconds(plain) == workout_model.swim_seconds(zoned)
    with_rest = _steps("- 400mtr Z2 Pace\n- 30s intensity=rest")
    assert workout_model.swim_seconds(with_rest) == workout_model.swim_seconds(zoned) + 30


def test_a_faster_css_makes_the_same_swim_shorter() -> None:
    steps = _steps("- 1000mtr Z3 Pace")
    assert workout_model.swim_seconds(steps, css=100) < workout_model.swim_seconds(steps, css=130)


def test_the_builders_swim_pattern_has_a_css_set_and_a_long_swim() -> None:
    rows = plan_builder.PATTERN["swim"]
    for phase in ("build", "peak"):
        names = {t for _d, t, _s in rows[phase]}
        assert {"swim_css", "swim_long"} <= names
    assert {t for _d, t, _s in rows["base"]} == {"swim_technique", "swim_long"}
    assert "swim_steady" in {t for _d, t, _s in rows["taper"]}
    assert "swim_endurance" not in {t for rs in rows.values() for _d, t, _s in rs}


def test_the_open_water_long_swim_is_continuous_and_sized_to_the_minutes() -> None:
    method = workout_method.load(None)
    assert workout_library.sizable("swim_continuous", method)
    short = workout_library.sized("swim_continuous", 45, method)
    long = workout_library.sized("swim_continuous", 100, method)
    assert short["hundreds"] < long["hundreds"] <= 38
    done = workout_library.render("swim_continuous", "nl", method, **long)
    steps = _steps(done["text"])
    work = [s for s in steps if s["kind"] == "work"]
    assert len(work) == 1 and work[0]["distance_m"] == long["hundreds"] * 100
    assert not any(s["kind"] == "repeat" for s in steps)
    assert 2500 <= work[0]["distance_m"] <= 3800


def _season(runtime, sport: str, distance: str, rhythm: str = "2:1") -> dict:
    from test_plan_methods import TODAY, _settings, _workout_kb

    _workout_kb(runtime)
    _settings(runtime, sport=sport, distance=distance, rhythm=rhythm)
    return plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)


def _swims(season: dict, *phases: str) -> list[dict]:
    return [
        s
        for w in season["weeks"]
        if w["kind"] == "load" and w["phase"] in phases
        for s in w["sessions"]
        if s["sport"] == "swim"
    ]


def test_a_full_triathlon_builds_a_css_set_and_continuous_swims(runtime) -> None:
    season = _season(runtime, "triathlon", "full")
    assert season["method"]["plan_method"] is None  # the builder's own swim pattern
    swims = _swims(season, "build", "peak")
    assert {s["template"] for s in swims} >= {"swim_css", "swim_continuous"}
    assert "swim_long" not in {s["template"] for s in swims}
    longest = max(
        workout_model.parse_intervals(s["description"]).steps[1]["distance_m"]
        for s in swims
        if s["template"] == "swim_continuous"
    )
    assert 1500 <= longest <= 3800  # the hours of this made-up athlete set the length
    # The base has a real long swim, not only technique and endurance repeats of 300 m.
    assert "swim_long" in {s["template"] for s in _swims(season, "base")}
    # Every swim's minutes are its steps at the zone paces (the audit's `swim.zone_pace`).
    for s in swims:
        steps = workout_model.parse_intervals(s["description"]).steps
        assert abs(workout_model.swim_seconds(steps) / 60 - s["minutes"]) <= 1


def test_a_pool_distance_keeps_repeats_in_its_long_swim(runtime) -> None:
    season = _season(runtime, "triathlon", "olympic", "3:1")
    swims = _swims(season, "build", "peak")
    assert "swim_continuous" not in {s["template"] for s in swims}
    assert {"swim_css", "swim_long"} <= {s["template"] for s in swims}


@pytest.fixture
def _reference_css():
    yield
    workout_model.set_athlete_css(None)


def test_swim_times_follow_the_athletes_css_pace(runtime, _reference_css) -> None:
    """#781: a slower swimmer's session is as long as its steps take at their zone paces."""
    steps = _steps("- 500mtr Z1 Pace\n- 400mtr Z2 Pace\n- 20s intensity=rest")
    reference = workout_model.swim_seconds(steps)
    thresholds.set_value(runtime.engine, sport="swim", metric="css", value=147)
    workout_method.load(runtime.engine)
    assert workout_model.swim_css() == 147
    slower = workout_model.swim_seconds(steps)
    assert slower == pytest.approx((reference - 20) * 147 / 120 + 20, abs=2)
    # The library sizes and renders on that pace: the minutes are the steps' own.
    done = workout_library.render("swim_endurance", "nl", workout_method.load(runtime.engine))
    assert done["seconds"] == workout_model.swim_seconds(_steps(done["text"]))
    # Without a confirmed CSS the reference pace is used again.
    workout_method.load(None)
    assert workout_model.swim_css() == workout_model.SWIM_CSS_S_PER_100


def test_a_season_swim_adds_up_at_the_athletes_css(runtime, _reference_css) -> None:
    thresholds.set_value(runtime.engine, sport="swim", metric="css", value=147)
    season = _season(runtime, "triathlon", "full")
    swims = _swims(season, "build", "peak")
    assert swims
    for s in swims:
        steps = workout_model.parse_intervals(s["description"]).steps
        assert abs(workout_model.swim_seconds(steps) / 60 - s["minutes"]) <= 1
