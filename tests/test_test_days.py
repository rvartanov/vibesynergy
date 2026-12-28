"""No test right before a race simulation or a long ride or run, and the longest session of a
stored season is checked for a method with several phases on one stored phase.

Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from test_long_sessions import (
    TODAY,
    _season_kb,
    _settings,
    kb,  # noqa: F401  (the fixture)
)
from test_plan_checks import PARTIAL, _read, applied
from test_plan_checks import kb as checks_kb  # noqa: F401  (the fixture)
from test_tests_and_race_weeks import SEASON_KB, _apply, _simulation

from vibesynergy.query import plan_builder, plan_checks, plan_invariants, plan_model

SIM = """
[race_sim]
long_share = 0.7
within_days = 1
test_free_days = 3
test_free_before = 3
"""


def _planned_tests(rt) -> list[date]:
    season = plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY)
    return [
        date.fromisoformat(s["date"])
        for w in season["weeks"]
        for s in w["sessions"]
        if s.get("role") == "test"
    ]


def test_a_test_right_before_a_simulation_moves_and_is_not_lost(kb) -> None:  # noqa: F811
    _season_kb(kb, SEASON_KB + SIM)
    _settings(kb, strength=False)
    plan_model.create_plan(
        kb.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 30),
        reason="new season",
        author="athlete",
    )
    _apply(kb)
    before = _planned_tests(kb)
    test_day = next(d for d in before if d > TODAY + timedelta(days=7 * 6))
    sim = test_day + timedelta(days=2)
    _simulation(kb, sim)
    after = _planned_tests(kb)
    assert all(not -3 <= (d - sim).days <= 3 for d in after)
    assert len(after) >= len(before) - 1 and any(d > sim for d in after)


def test_the_day_right_before_a_long_ride_or_run_is_left_for_another() -> None:
    specs: list[Any] = [
        (5, "ride", "ride_long", 0.5, "long"),
        (6, "run", "run_long", 0.5, "long"),
        (2, "swim", "swim_long", 0.5, "long"),
    ]
    assert plan_builder._near_long(specs, 1) == {4, 5, 6}
    assert plan_builder._near_long(specs, None) == set()


def _season(kind: str, *sessions: dict[str, Any]) -> dict[str, Any]:
    return {"weeks": [{"start": "2027-05-17", "kind": kind, "sessions": list(sessions)}]}


def _s(day: str, sport: str, role: str | None, slot: str | None = None) -> dict[str, Any]:
    return {"date": day, "sport": sport, "role": role, "name": f"{sport} {role}", "slot": slot}


CASE = SimpleNamespace(id="made-up")


@pytest.mark.parametrize(("kind", "found"), [("load", 1), ("recovery", 0)])
def test_the_check_sees_a_test_the_day_before_a_long_ride(kind: str, found: int) -> None:
    season = _season(kind, _s("2027-05-21", "ride", "test"), _s("2027-05-22", "ride", "long"))
    rules = {"tests": {"long_free_days": 1}}
    out = plan_invariants._test_before_long(None, CASE, season, None, rules)
    assert len(out) == found
    assert not plan_invariants._test_before_long(None, CASE, season, None, {})


@pytest.mark.parametrize(("day", "found"), [("2027-05-19", 1), ("2027-05-17", 0)])
def test_the_check_sees_a_test_right_before_a_simulation(day: str, found: int) -> None:
    season = _season(
        "load",
        _s(day, "run", "test"),
        _s("2027-05-21", "ride", None, "ms1-ride"),
        _s("2027-05-21", "run", None, "ms2-run"),
    )
    rules = {"race_sim": {"test_free_days": 3, "test_free_before": 3}}
    assert len(plan_invariants._test_near_simulation(None, CASE, season, None, rules)) == found


def test_the_longest_session_is_checked_with_several_phases_on_one_stored_phase(
    checks_kb,  # noqa: F811
) -> None:
    case = PARTIAL["daniels"]
    with applied(checks_kb, case) as (rt, season):
        stored = _read(rt, case)
        found = plan_checks.plan_findings(stored)
    assert "method_phase" in stored.missing
    assert {"long.reaches_distance", "long.reaches_max"} <= set(found["checked"])
    drafted = {
        (s["date"], s["name"]): s.get("role") for w in season["weeks"] for s in w["sessions"]
    }
    longs = [s for w in stored.season["weeks"] for s in w["sessions"] if s.get("role") == "long"]
    assert longs
    assert all(drafted[(s["date"], s["name"])] == "long" for s in longs)


def test_a_test_leaves_the_only_light_day_of_the_week_alone():
    """The week's one day without a ride or run is its rest; with two, one can hold a test."""
    week = [
        (0, "swim", "s", None, "easy"),
        (1, "run", "r", None, "key1"),
        (2, "ride", "b", None, "key1"),
        (3, "run", "r", None, "easy"),
        (4, "run", "r", None, "easy"),
        (5, "ride", "b", None, "long"),
        (6, "run", "r", None, "long"),
    ]
    rank = plan_builder._test_day_rank
    assert rank(week, 3) < rank(week, 0) < rank(week, 1)
    two = [spec for spec in week if spec[0] != 4]
    assert rank(two, 0) == rank(two, 3) == 0


def test_a_day_with_only_another_test_is_no_light_day():
    """The ride test on Monday leaves Wednesday the only day without a ride or run."""
    week = [(d, "run", "r", None, "easy") for d in (1, 3, 4, 5, 6)]
    week.append((0, "ride:test", "b", None, "test"))
    assert plan_builder._test_day_rank(week, 2) == 1


def test_the_later_move_of_a_test_keeps_it_off_the_day_before_a_long_ride():
    """Thursday follows a hard day and Friday is right before the long ride: the test goes to
    Tuesday. With a hard Tuesday too, a fresh test goes before a fresh long ride."""
    week = [
        (0, "swim", "s", None, "easy"),
        (1, "run", "r", None, "easy"),
        (2, "ride", "b", None, "key1"),
        (3, "ride", "t", None, "test"),
        (3, "run", "r", None, "easy"),
        (4, "run", "r", None, "easy"),
        (5, "ride", "b", None, "long"),
        (6, "run", "r", None, "long"),
    ]
    day = {
        rule: next(
            s[0] for s in plan_builder._test_days(week, {}, long_free=rule) if s[4] == "test"
        )
        for rule in (None, 1)
    }
    assert day == {None: 4, 1: 1}
    week[1] = (1, "run", "r", None, "key1")
    moved = plan_builder._test_days(week, {}, long_free=1)
    assert next(s[0] for s in moved if s[4] == "test") == 4
