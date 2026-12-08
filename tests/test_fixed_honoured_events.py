"""``fixed.honoured`` reads a fixed moment from the events, with or without builder settings,
and counts a coach-written session of the event's sport as honouring it (#450). Synthetic
data only."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from vibesynergy.query import plan_checks, plan_model, race_events

MONDAY = date(2031, 1, 6)
THURSDAY = MONDAY + timedelta(days=3)
RUN_60 = "Easy.\n\nMain set\n- 60m Z2 HR"
RIDE_120 = "Long.\n\nMain set\n- 120m Z2 HR"


def _plan(rt: Any) -> str:
    return plan_model.create_plan(
        rt.engine,
        name="Own plan",
        start=MONDAY,
        end=MONDAY + timedelta(weeks=3),
        reason="made-up plan",
        author="athlete",
    )["plan_id"]


def _event(rt: Any, **values: Any) -> str:
    base: dict[str, Any] = {
        "kind": "coaching_session",
        "name": "Run group",
        "date": THURSDAY,
        "start_time": "19:00",
        "duration_min": 60,
        "session": {"sport": "run", "duration_min": 60},
        "repeat": {"freq": "WEEKLY", "interval": 1, "byday": ["TH"]},
    }
    done = race_events.add(rt.engine, {**base, **values}, reason="test", author="test")
    return done["race"]["id"]


def _session(rt: Any, day: date, name: str, sport: str, text: str) -> None:
    plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name=name,
        sport=sport,
        description=text,
        reason="made-up",
        author="athlete",
    )


def _honoured(rt: Any, chosen: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    found = plan_checks.plan_findings(
        plan_checks.stored(rt.engine, rt.settings.data_dir, chosen=chosen)
    )
    return [f for f in found["findings"] if f["id"] == "fixed.honoured"], found["checked"]


@pytest.mark.parametrize("chosen", [{}, {"sport": "run"}], ids=["no_settings", "settings"])
def test_a_session_on_the_events_day_honours_it_in_every_week(runtime, chosen) -> None:
    _plan(runtime)
    _event(runtime)
    for week in range(3):
        _session(runtime, THURSDAY + timedelta(weeks=week), "Group run", "Run", RUN_60)
    findings, checked = _honoured(runtime, chosen)
    assert "fixed.honoured" in checked
    assert findings == []


def test_without_a_session_the_event_is_not_honoured_in_that_week(runtime) -> None:
    _plan(runtime)
    _event(runtime)
    _session(runtime, THURSDAY, "Group run", "Run", RUN_60)
    _session(runtime, THURSDAY + timedelta(weeks=2), "Group run", "Run", RUN_60)
    # The week has other sessions (a week with none is not a week of the plan).
    _session(runtime, MONDAY + timedelta(weeks=1), "Own ride", "Ride", RIDE_120)
    findings, _ = _honoured(runtime, {})
    assert len(findings) == 1 and findings[0]["where"]["week"] == 2
    assert "Run group" in findings[0]["found"]["en"]


def test_an_occurrence_that_is_gone_leaves_no_finding_for_its_week(runtime) -> None:
    _plan(runtime)
    skipped = THURSDAY + timedelta(weeks=1)
    _event(
        runtime,
        repeat={"freq": "WEEKLY", "interval": 1, "byday": ["TH"], "exdates": [skipped.isoformat()]},
    )
    _session(runtime, THURSDAY, "Group run", "Run", RUN_60)
    _session(runtime, THURSDAY + timedelta(weeks=2), "Group run", "Run", RUN_60)
    _session(runtime, skipped - timedelta(days=3), "Own ride", "Ride", RIDE_120)
    findings, _ = _honoured(runtime, {})
    assert findings == []


def test_a_different_sport_session_does_not_honour_the_event(runtime) -> None:
    """The event still carries its run workout but only a long ride is planned that day:
    the finding stays."""
    _plan(runtime)
    _event(runtime, repeat=None)
    _session(runtime, THURSDAY, "Long ride", "Ride", RIDE_120)
    findings, _ = _honoured(runtime, {})
    assert len(findings) == 1 and "not on its day" in findings[0]["seen"]


def test_a_session_of_the_wrong_length_is_named(runtime) -> None:
    _plan(runtime)
    _event(runtime, repeat=None)
    _session(runtime, THURSDAY, "Group run", "Run", "Easy.\n\nMain set\n- 30m Z2 HR")
    findings, _ = _honoured(runtime, {})
    assert len(findings) == 1 and "30 min for 60 min" in findings[0]["seen"]


def test_an_event_without_a_workout_asks_for_no_session(runtime) -> None:
    _plan(runtime)
    _event(runtime, session=None)
    findings, _ = _honoured(runtime, {})
    assert findings == []
