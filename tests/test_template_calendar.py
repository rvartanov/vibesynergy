"""A plan from a template in the calendar, the season chart and Today: a club training is one
item, a holiday no load week and a test an important workout. All names and dates are synthetic."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from test_template_hours import _full_life
from test_template_season import (  # noqa: F401 - fixtures
    HALF,
    MONDAY,
    _apply,
    _rows,
    _settings,
    _stamp,
    _thresholds,
    _trained,
    on,
    seeded,
)

from vibesynergy.query import (
    plan_model,
    schedule,
    season_chart,
    start_page,
    training_plan,
)

CLUB = MONDAY + timedelta(days=3)
RACE = MONDAY + timedelta(weeks=11, days=6)
AWAY = RACE - timedelta(weeks=5, days=6)


@pytest.fixture
def plan(runtime, on, seeded):  # noqa: F811
    _full_life(runtime, "10k")
    return runtime


def _calendar(rt: Any, start: date, end: date) -> dict[str, Any]:
    return schedule.calendar(rt.engine, start, end, MONDAY)


def _club(rt: Any, day: date) -> dict[str, Any]:
    """The session the plan made of the club training of ``day``."""
    (row,) = [r for r in _rows(rt) if r["date"] == day and _stamp(r)["id"] == "fixed"]
    return row


def test_a_club_training_is_one_item_of_the_calendar(plan):
    """The athlete's own moment carries the session, so the week and the month show it once."""
    found = _calendar(plan, MONDAY, MONDAY + timedelta(days=13))
    clubs = {e["date"]: e for e in found["events"] if e["kind"] == "group_training"}
    assert len(clubs) == 2
    for day, event in clubs.items():
        session = _club(plan, date.fromisoformat(day))
        assert event["id"] and event["workout_id"] == session["id"]


def test_a_club_session_moved_to_another_day_is_an_item_of_its_own(plan):
    row = _club(plan, CLUB)
    plan_model.move_session(
        plan.engine,
        session_id=row["id"],
        day=CLUB + timedelta(days=1),
        reason="made up",
        author="athlete",
    )
    events = _calendar(plan, CLUB, CLUB + timedelta(days=1))["events"]
    assert [e["workout_id"] for e in events if e["kind"] == "group_training"] == [None]
    days = {d["date"]: d["items"] for d in start_page.upcoming(plan.engine, MONDAY)["days"]}
    assert "event" in [i["kind"] for i in days[str(CLUB)]]


def test_today_names_a_club_training_once(plan):
    days = {d["date"]: d["items"] for d in start_page.upcoming(plan.engine, MONDAY)["days"]}
    name = _club(plan, CLUB)["name"]
    assert [i["kind"] for i in days[str(CLUB)] if i["title"] == name] == ["workout"]
    assert "event" not in [i["kind"] for i in days[str(CLUB)]]


def test_a_holiday_is_no_load_week(plan):
    weeks = _calendar(plan, AWAY - timedelta(weeks=2), RACE)["weeks"]
    assert [w["start"] for w in weeks if w["away"]] == [str(AWAY)]
    assert all(w["number"] and w["phase"] and w["kind"] for w in weeks)
    for found in (
        training_plan.overview(plan.engine, MONDAY)["weeks"],
        season_chart.season(plan.engine, MONDAY, data_dir=plan.settings.data_dir)["weeks"],
    ):
        assert [w["start"] for w in found if w.get("away")] == [str(AWAY)]


def test_a_week_with_a_test_has_an_important_day(runtime, on, seeded):  # noqa: F811
    plan = runtime
    _trained(plan, (1, 60), (3, 55), (5, 45), (6, 95))
    _thresholds(plan)
    _settings(plan, **{**HALF, "weeks": 18, "training_days": [1, 3, 5, 6]})
    _apply(plan)
    tests = {
        r["id"] for r in _rows(plan) if (_stamp(r).get("measured") or {}).get("role") == "test"
    }
    assert tests
    weeks = season_chart.season(plan.engine, MONDAY, data_dir=plan.settings.data_dir)["weeks"]
    marked = {s["id"] for w in weeks for s in w["sessions"] if s["key"]}
    assert tests <= marked
