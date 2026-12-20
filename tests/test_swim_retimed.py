"""#793: a kept swim keeps its content, and its planned minutes follow the athlete's CSS
pace (on a replan and in the re-render list). Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from test_fixed_honoured_events import _plan

from vibesynergy.query import (
    plan_builder,
    plan_model,
    thresholds,
    workout_method,
    workout_model,
    workout_rerender,
)
from vibesynergy.store.schema import plan_session

TODAY = date(2031, 1, 1)
MONDAY = date(2031, 1, 6)
DAY = MONDAY + timedelta(days=3)
STEPS = "Own swim.\n\nMain set\n- 500mtr Z1 Pace\n- 400mtr Z2 Pace\n- 20s intensity=rest"


@pytest.fixture
def _reference_css():
    yield
    workout_model.set_athlete_css(None)


def _season() -> dict[str, Any]:
    return {
        "weeks": [
            {
                "start": MONDAY.isoformat(),
                "phase": "base",
                "kind": "build",
                "sports": {"swim": 2.0},
                "sessions": [],
            }
        ]
    }


def _write(rt) -> str:
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=DAY,
        name="Own swim",
        sport="Swim",
        description=STEPS,
        reason="made-up",
        author="athlete",
    )["session_id"]


def _stored(rt, ident: str) -> dict[str, Any]:
    with rt.engine.connect() as conn:
        return dict(
            conn.execute(plan_session.select().where(plan_session.c.id == ident)).mappings().one()
        )


def _slow(rt) -> None:
    thresholds.set_value(rt.engine, sport="swim", metric="css", value=147)
    workout_method.load(rt.engine)


def test_a_kept_swim_gets_its_minutes_at_the_athletes_css(runtime, _reference_css) -> None:
    plan_id = _plan(runtime)
    ident = _write(runtime)  # written at the reference pace
    before = _stored(runtime, ident)
    _slow(runtime)
    done = plan_builder.merge(runtime.engine, plan_id, _season(), first=TODAY, today=TODAY)
    assert {"session": ident, "date": DAY.isoformat(), "why": "hand_edit"} in done["kept"]
    again = [s for s in done["sessions"] if s.get("id") == ident]
    assert len(again) == 1 and "remove" not in again[0]
    assert again[0]["name"] == "Own swim" and "500mtr" in again[0]["description"]
    # Applying it stores the minutes of the steps at that pace; the content is the same.
    ident_row = plan_model.session_row(
        runtime.engine,
        plan_id=plan_id,
        session_id=ident,
        day=DAY,
        name=again[0]["name"],
        sport=again[0]["sport"],
        description=again[0]["description"],
        slot=again[0]["slot"],
        template=again[0]["template"],
        layer=again[0]["layer"],
        origin=again[0]["origin"],
    )[1]
    assert ident_row["duration_s"] > before["duration_s"]
    assert ident_row["duration_s"] == pytest.approx(
        workout_model.swim_seconds(workout_model.parse_intervals(STEPS).steps), abs=1
    )
    assert ident_row["workout"]["steps"] == before["workout"]["steps"]


def test_a_swim_already_at_the_athletes_pace_and_other_sports_are_left_alone(
    runtime, _reference_css
) -> None:
    plan_id = _plan(runtime)
    _slow(runtime)
    ident = _write(runtime)  # written at that pace already
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=DAY,
        name="Own run",
        sport="Run",
        description="Run.\n\nMain set\n- 45m Z2 HR",
        reason="made-up",
        author="athlete",
    )
    done = plan_builder.merge(runtime.engine, plan_id, _season(), first=TODAY, today=TODAY)
    assert not [s for s in done["sessions"] if s.get("id") == ident]
    assert workout_rerender.retimed(_stored(runtime, ident)) is None


def test_the_rerender_list_names_a_swim_whose_minutes_follow_the_pace(
    runtime, _reference_css
) -> None:
    _plan(runtime)
    ident = _write(runtime)
    _slow(runtime)
    found = workout_rerender.changes(runtime.engine, DAY, TODAY)
    listed = [c for c in found["changes"] if c["session_id"] == ident]
    assert len(listed) == 1
    entry = listed[0]
    assert entry["description"] == entry["before"]["text"]  # the content stays
    assert entry["retimed"]["minutes_after"] > entry["retimed"]["minutes_before"]
    assert found["not_from_a_template"] == 1
