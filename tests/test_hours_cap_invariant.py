"""#731: a week above the athlete's hours maximum must be named by a flag, or the plan audit
fails it; what counts follows the setting (all training, or the endurance sports only).
Synthetic weeks and made-up numbers only."""

from __future__ import annotations

from types import SimpleNamespace

from vibesynergy.query import plan_invariants


def _session(sport: str, minutes: int) -> dict:
    return {"sport": sport, "minutes": minutes, "role": None}


def _week(start: str, hours: float, sessions: list[dict], sports: dict | None = None) -> dict:
    return {
        "start": start,
        "kind": "load",
        "races": [],
        "hours": hours,
        "sports": sports if sports is not None else {"run": hours},
        "sessions": sessions,
    }


def _case(covers: str = "all", cap: float = 8.0) -> SimpleNamespace:
    return SimpleNamespace(id="made-up", hours=(5.0, cap), fixed=(), hours_covers=covers)


def _caps(case, week: dict, notes: list | None = None) -> list:
    season = {"weeks": [week], "notes": notes or []}
    return [
        f for f in plan_invariants._hours(None, case, season, None, None) if "cap" in f.invariant
    ]


def test_a_cap_violation_without_a_flag_is_an_error() -> None:
    week = _week("2027-01-04", 8.0, [_session("run", 300), _session("ride", 240)])
    found = _caps(_case(), week)
    assert [(f.invariant, f.severity) for f in found] == [("week.hours_cap", "error")]


def test_a_flag_for_that_week_turns_it_into_a_named_warning() -> None:
    week = _week("2027-01-04", 8.0, [_session("run", 300), _session("ride", 240)])
    flag = {"kind": "hours_cap", "weeks": ["2027-01-04"]}
    assert [f.severity for f in _caps(_case(), week, [flag])] == ["warning"]
    other = {"kind": "hours_cap", "weeks": ["2027-01-11"]}
    assert [f.severity for f in _caps(_case(), week, [other])] == ["error"]


def test_the_title_above_the_maximum_fails_too() -> None:
    week = _week("2027-01-04", 9.5, [_session("run", 300)])
    assert [f.severity for f in _caps(_case(), week)] == ["error"]


def test_endurance_only_leaves_strength_out_of_the_cap() -> None:
    sessions = [_session("run", 240), _session("ride", 220), _session("strength", 60)]
    week = _week("2027-01-04", 7.5, sessions)
    assert _caps(_case("endurance"), week) == []  # 7.67 h of endurance, 8 h allowed
    assert [f.severity for f in _caps(_case("all"), week)] == ["error"]  # 8.67 h in all


def test_title_and_targets_that_disagree_fail() -> None:
    week = _week("2027-01-04", 7.0, [_session("run", 420)], {"run": 5.0})
    found = [
        f
        for f in plan_invariants._hours(None, _case(), {"weeks": [week], "notes": []}, None, None)
        if f.invariant == "week.hours_agree"
    ]
    assert [f.severity for f in found] == ["error"]
    agree = _week("2027-01-04", 7.0, [_session("run", 420)], {"run": 4.0, "ride": 3.0})
    assert not [
        f
        for f in plan_invariants._hours(None, _case(), {"weeks": [agree], "notes": []}, None, None)
        if f.invariant == "week.hours_agree"
    ]
