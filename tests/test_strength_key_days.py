"""#810, STR-2: with the placement ``hard_day`` strength is on a key session's day, also after
a day preference, a rest day or a fixed moment moved that key session. All data is made up."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from vibesynergy.query import plan_builder, plan_invariants

MONDAY = date(2027, 3, 1)
HARD = ["hard_day"]


def _s(day: int, sport: str, role: str | None = None, **more: Any) -> dict[str, Any]:
    return {
        "date": (MONDAY + timedelta(days=day)).isoformat(),
        "sport": sport,
        "role": role,
        "minutes": 40,
        **more,
    }


def _strength_days(sessions: list[dict[str, Any]]) -> list[int]:
    return sorted(
        (date.fromisoformat(s["date"]) - MONDAY).days
        for s in sessions
        if s["sport"] == "strength" and not s.get("fixed")
    )


def _realign(sessions, rest=(), blocked=frozenset(), place=None):
    current = {"rest_days": list(rest)}
    return plan_builder._strength_on_key_days(
        MONDAY, sessions, current, HARD if place is None else place, blocked
    )


def test_strength_follows_a_key_session_that_moved() -> None:
    week = [_s(1, "swim", "easy"), _s(2, "strength", "strength"), _s(5, "swim", "key1")]
    assert _strength_days(_realign(week, rest=(0, 4))) == [5]


def test_two_strength_sessions_take_the_key_days_two_days_apart() -> None:
    week = [
        _s(1, "run", "key1"),
        _s(1, "strength", "strength"),
        _s(2, "ride", "key2"),
        _s(3, "run", "easy"),
        _s(3, "strength", "strength"),
        _s(5, "swim", "key1"),
    ]
    assert _strength_days(_realign(week, rest=(0, 4))) == [1, 5]


def test_a_week_that_already_holds_the_rule_is_left_alone() -> None:
    week = [_s(1, "run", "key1"), _s(1, "strength", "strength"), _s(3, "strength", "strength")]
    assert _realign(week) is week


def test_strength_stays_off_a_blocked_day_and_another_placement_is_not_touched() -> None:
    week = [_s(1, "swim", "easy"), _s(1, "strength", "strength"), _s(4, "swim", "key1")]
    assert _realign(week, blocked={3, 4, 5}) is week
    assert _realign(week, place=["after_easy"]) is week
    assert _strength_days(_realign(week)) == [4]


def test_a_fixed_strength_moment_does_not_move() -> None:
    week = [_s(2, "strength", "strength", fixed=True), _s(4, "swim", "key1")]
    assert _realign(week) is week


def _plan() -> Any:
    return SimpleNamespace(
        data={"addons": {"strength": {}}},
        strength_placement=lambda: HARD,
        addon_mode=lambda name: None,
        strength=lambda method_phase, phase, default=None: (["strength_a"], []),
    )


def _failures(sessions: list[dict[str, Any]]) -> list[Any]:
    week = {
        "start": MONDAY.isoformat(),
        "kind": "load",
        "phase": "build",
        "method_phase": "build",
        "sessions": sessions,
        "races": [],
    }
    case = SimpleNamespace(id="synthetic", strength=True)
    return plan_invariants._strength_after_key(None, case, {"weeks": [week]}, _plan(), {})


def test_the_check_fails_when_strength_misses_the_key_day() -> None:
    assert len(_failures([_s(2, "strength", "strength"), _s(5, "swim", "key1")])) == 1
    assert _failures([_s(5, "strength", "strength"), _s(5, "swim", "key1")]) == []


def test_a_key_day_next_to_a_hard_fixed_moment_is_not_a_day_for_strength() -> None:
    week = [
        _s(0, "strength", "strength"),
        _s(3, "run", None, fixed=True, load="hard"),
        _s(4, "swim", "key1"),
    ]
    assert _failures(week) == []
    easy = [{**s, "load": "easy"} if s.get("fixed") else s for s in week]
    assert len(_failures(easy)) == 1
