"""#800: every path that sizes or renders a swim uses the athlete's confirmed CSS pace, and
reading the library's metadata without a database never resets it. Synthetic data only."""

from __future__ import annotations

import contextvars
from datetime import date, timedelta

import pytest
from test_fixed_honoured_events import _plan
from test_swim_plan import _season, _swims

from vibesynergy.query import (
    plan_model,
    thresholds,
    workout_method,
    workout_model,
    workout_rerender,
)

TODAY = date(2031, 1, 1)
DAY = date(2031, 1, 9)
STEPS = "Own swim.\n\nMain set\n- 500mtr Z1 Pace\n- 400mtr Z2 Pace\n- 20s intensity=rest"


@pytest.fixture(autouse=True)
def _reference_css():
    yield
    workout_model.set_athlete_css(None)


def _css(rt, value: float) -> None:
    thresholds.set_value(rt.engine, sport="swim", metric="css", value=value)


def _minutes_off(season: dict, css: float) -> int:
    swims = _swims(season, "build", "peak")
    assert swims
    return sum(
        abs(
            workout_model.swim_seconds(workout_model.parse_intervals(s["description"]).steps, css)
            / 60
            - s["minutes"]
        )
        > 2
        for s in swims
    )


def test_reading_the_library_without_a_database_keeps_the_pace(runtime) -> None:
    _css(runtime, 150)
    workout_method.load(runtime.engine)
    workout_method.load(None)
    assert workout_model.swim_css() == 150


def test_a_draft_after_load_none_sizes_every_swim_at_the_athletes_css(runtime) -> None:
    _css(runtime, 155)
    assert _minutes_off(_season(runtime, "triathlon", "full"), 155) == 0


def test_an_unknown_css_is_the_marked_reference_pace(runtime) -> None:
    season = _season(runtime, "triathlon", "full")
    assert workout_model.swim_css() == workout_model.SWIM_CSS_S_PER_100
    assert _minutes_off(season, workout_model.SWIM_CSS_S_PER_100) == 0


def test_two_athletes_paces_in_turn_do_not_bleed() -> None:
    import sqlalchemy as sa

    from vibesynergy.store import schema

    engines = []
    for value in (100, 155):
        engine = sa.create_engine("sqlite://")
        schema.metadata.create_all(engine)
        thresholds.set_value(engine, sport="swim", metric="css", value=value)
        engines.append(engine)
    first, second = engines
    for engine, value in ((first, 100), (second, 155), (first, 100)):
        workout_method.load(engine)
        assert workout_model.swim_css() == value


def test_a_context_never_reads_the_pace_of_another() -> None:
    """A request's pace is held in its own context (#800): a new context starts at the
    reference and what it sets does not reach the one that started it."""
    workout_model.set_athlete_css(150)

    def inside() -> tuple[float, float]:
        first = workout_model.swim_css()
        workout_model.set_athlete_css(90)
        return first, workout_model.swim_css()

    first, second = contextvars.Context().run(inside)
    assert (first, second) == (workout_model.SWIM_CSS_S_PER_100, 90)
    assert workout_model.swim_css() == 150
    with workout_model.athlete_css(110):
        assert workout_model.swim_css() == 110
    assert workout_model.swim_css() == 150


def test_applying_a_swim_stores_its_minutes_at_the_athletes_css(runtime) -> None:
    _plan(runtime)
    _css(runtime, 147)
    workout_model.set_athlete_css(None)  # a request that loaded nothing yet
    ident = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=DAY,
        name="Own swim",
        sport="Swim",
        description=STEPS,
        reason="made-up",
        author="athlete",
    )["session_id"]
    stored = plan_model.skipped_sessions(runtime.engine, DAY, DAY, TODAY)  # loads the pace
    assert stored == [] and workout_model.swim_css() == 147
    with runtime.engine.connect() as conn:
        from vibesynergy.store.schema import plan_session

        row = dict(
            conn.execute(plan_session.select().where(plan_session.c.id == ident)).mappings().one()
        )
    expected = workout_model.swim_seconds(workout_model.parse_intervals(STEPS).steps, 147)
    assert row["duration_s"] == pytest.approx(expected, abs=1)


def test_the_rerender_list_retimes_at_the_athletes_css(runtime) -> None:
    _plan(runtime)
    ident = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=DAY,
        name="Own swim",
        sport="Swim",
        description=STEPS,
        reason="made-up",
        author="athlete",
    )["session_id"]
    _css(runtime, 147)
    workout_model.set_athlete_css(None)
    found = workout_rerender.changes(runtime.engine, DAY - timedelta(days=1), TODAY)
    listed = [c for c in found["changes"] if c["session_id"] == ident]
    assert len(listed) == 1
    after = workout_model.swim_seconds(workout_model.parse_intervals(STEPS).steps, 147) / 60
    assert listed[0]["retimed"]["minutes_after"] == pytest.approx(after, abs=1)


def test_reading_week_patterns_keeps_the_pace_of_a_build(runtime) -> None:
    """#800: ``_pattern_rows`` reads the library without a database while a draft is built."""
    from vibesynergy.query import plan_builder

    _css(runtime, 155)
    workout_method.load(runtime.engine)
    assert plan_builder._pattern_rows([[1, "swim_long", 0.5]]) is not None
    assert workout_model.swim_css() == 155
