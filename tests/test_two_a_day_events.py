"""Two trainings of one kind on one day (P1): two events with the same name and sport at other
start times, each with its own workout, also through the MCP tool's path. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from vibesynergy.core.timeutil import today_in
from vibesynergy.query import plan_model, plan_proposals, race_events
from vibesynergy.store.schema import plan_session

RUN = "Warmup\n- 10m 50-60%\n\nMain set\n- 15m 65-75%\n\nCooldown\n- 5m 50-60%"
TOOL = "vibesynergy_event_workout"


def _plan(runtime) -> date:
    today = today_in(runtime.settings.timezone)
    start = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=55),
        reason="new",
        author="athlete",
    )
    return start + timedelta(days=14)


def _add(runtime, day: date, start_time: str | None, name: str = "Coaching") -> str:
    values = {
        "name": name,
        "date": day.isoformat(),
        "kind": "coaching_session",
        "session": {"sport": "run", "duration_min": 60},
    }
    if start_time:
        values["start_time"] = start_time
    return race_events.add(runtime.engine, values, reason="r", author="user")["race"]["id"]


def test_same_name_and_sport_at_other_times_are_two_events(runtime) -> None:
    day = _plan(runtime)
    first = _add(runtime, day, "09:00")
    second = _add(runtime, day, "19:00")
    assert first != second
    with pytest.raises(race_events.RaceError):
        _add(runtime, day, "09:00")  # the same time again is the same event
    _add(runtime, day + timedelta(days=1), None, name="Solo")
    with pytest.raises(race_events.RaceError):  # without times: the same event
        _add(runtime, day + timedelta(days=1), None, name="Solo")


def test_the_tool_gives_each_event_its_own_workout(runtime) -> None:
    day = _plan(runtime)
    morning, evening = _add(runtime, day, "09:00"), _add(runtime, day, "19:00")
    a = plan_proposals.execute(
        runtime.engine, TOOL, {"race_id": morning, "description": RUN}, author="athlete", reason="r"
    )
    b = plan_proposals.execute(
        runtime.engine,
        TOOL,
        {"race_id": evening, "description": "Easy run", "minutes": 45},
        author="athlete",
        reason="r",
    )
    assert a["session_id"] != b["session_id"]
    with runtime.engine.connect() as conn:
        ids = {r for (r,) in conn.execute(select(plan_session.c.id))}
    assert ids == {a["session_id"], b["session_id"]}
    assert race_events.get(runtime.engine, morning)["workout_id"] == a["session_id"]
    assert race_events.get(runtime.engine, evening)["workout_id"] == b["session_id"]


def test_the_tool_attaches_a_planned_session_of_that_day(runtime) -> None:
    day = _plan(runtime)
    ident = _add(runtime, day, "09:00")
    done = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name="Coaching run",
        sport="Run",
        description=RUN,
        reason="r",
        author="athlete",
        slot="am",
    )
    out = plan_proposals.execute(
        runtime.engine,
        TOOL,
        {"race_id": ident, "session_id": done["session_id"]},
        author="athlete",
        reason="r",
    )
    assert out["session_id"] == done["session_id"]
    assert race_events.get(runtime.engine, ident)["workout_id"] == done["session_id"]
    other = _add(runtime, day, "19:00")
    with pytest.raises(race_events.RaceError):  # already the workout of the first
        race_events.attach_workout(runtime.engine, other, done["session_id"])
    with pytest.raises(race_events.RaceError):  # another day
        race_events.attach_workout(
            runtime.engine, _add(runtime, day + timedelta(days=1), None), done["session_id"]
        )


def test_a_direct_call_fits_the_workout_to_the_equipment(runtime) -> None:
    """The MCP tool hands on the athlete's settings, as an approved proposal does."""
    from test_coach_roles import _call, _data
    from test_proposals_hold import AGENT, agent

    from vibesynergy.mcp import roles
    from vibesynergy.mcp.scopes import SCOPES
    from vibesynergy.portal import prefs

    values = {
        "name": "Gym",
        "date": _plan(runtime).isoformat(),
        "kind": "coaching_session",
        "session": {"sport": "strength", "duration_min": 60},
    }
    ident = race_events.add(runtime.engine, values, reason="r", author="user")["race"]["id"]
    agent(runtime, scopes=tuple(SCOPES), role=roles.OWN)
    prefs.save(runtime.settings.data_dir, {"plan_builder": {"equipment": {"off": ["barbell"]}}})
    asked = {"race_id": ident, "template_id": "strength_ms", "lang": "en", "reason": "r"}
    assert _data(_call(runtime, AGENT, SCOPES, TOOL, **asked))["written"]
    with runtime.engine.connect() as conn:
        text = plan_model.session_text(dict(conn.execute(select(plan_session)).mappings().one()))
    assert "SQUAT/GOBLET_SQUAT" in text and "BARBELL_BACK_SQUAT" not in text
