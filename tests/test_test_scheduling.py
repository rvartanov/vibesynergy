"""#735: when a test may be planned: the days around a race, one test in a recovery week and
the retest of a sport whose key sessions are in % of a threshold.

The season method's ``[tests]`` holds the numbers (``race_buffer_days``, ``per_recovery_week``,
``retest_weeks``, ``retest_late_weeks``); the spacing between two tests of a sport
(``[recent] test_fresh_weeks``) is checked by ``test.spacing`` (#290 F21). Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from test_long_sessions import (
    _draft,
    _season_kb,
    _settings,
    kb,  # noqa: F401  (the fixture)
)
from test_tests_and_race_weeks import SEASON_KB, _day, _tests
from tests_helpers import add_race

from vibesynergy.query import (
    plan_builder,
    plan_invariants,
    plan_methods,
    season_method,
    workout_method,
)

TESTS_KB = """
[tests]
race_buffer_days = 7
per_recovery_week = 1
retest_weeks = 8
retest_late_weeks = 1
"""


class _Case:
    id = "made-up"
    sport = "run"
    fixed = ()

    def __init__(self, **settings: Any) -> None:
        self._settings = settings

    def settings(self) -> dict[str, Any]:
        return self._settings


class _Plan:
    """A made-up season plan: one test per sport with the phases it names."""

    def __init__(self, phases: list[str] | None = None) -> None:
        self._phases = phases or []

    def tests(self, sport: str) -> dict[str, Any] | None:
        return {"phases": self._phases, "every_weeks": [4, 8]} if sport == "run" else None

    def addon_mode(self, name: str) -> str | None:
        return None


def _percent_session(day: date) -> dict[str, Any]:
    return {
        "date": day.isoformat(),
        "sport": "run",
        "role": "key1",
        "minutes": 45,
        "name": "Threshold intervals",
        "description": "Main set 3x\n- 8m 95-100% LTHR\n- 2m 70% LTHR\n",
    }


def _test_session(day: date) -> dict[str, Any]:
    return {"date": day.isoformat(), "sport": "run", "role": "test", "minutes": 30, "name": "Test"}


def _week(monday: date, kind: str, *sessions: dict[str, Any]) -> dict[str, Any]:
    return {
        "start": monday.isoformat(),
        "kind": kind,
        "phase": "build",
        "method_phase": "build",
        "sessions": list(sessions),
        "checks": [],
        "races": [],
    }


MONDAY = date(2027, 1, 4)


def _season(*weeks: dict[str, Any]) -> dict[str, Any]:
    return {"weeks": list(weeks), "notes": [], "race_date": None}


def _rules() -> dict[str, Any]:
    return season_method.parse(f"```toml\n{TESTS_KB}\n```")


# --- the invariants, on made-up seasons -------------------------------------------------------


def test_a_test_near_a_race_fails_the_invariant() -> None:
    race = MONDAY + timedelta(days=10)
    week = _week(MONDAY, "recovery", _test_session(MONDAY + timedelta(days=4)))
    week["races"] = [{"date": race.isoformat(), "priority": "C", "title": "Made-up race"}]
    found = plan_invariants._test_near_race(None, _Case(), _season(week), None, _rules())
    assert [f.invariant for f in found] == ["test.near_race"] and "6 days" in found[0].seen
    far = _week(MONDAY, "recovery", _test_session(MONDAY))
    far["races"] = week["races"]
    assert not plan_invariants._test_near_race(None, _Case(), _season(far), None, _rules())
    assert not plan_invariants._test_near_race(None, _Case(), _season(week), None, {})


def test_two_tests_in_a_recovery_week_fail_the_invariant() -> None:
    two = _week(MONDAY, "recovery", _test_session(MONDAY), _test_session(MONDAY + timedelta(1)))
    found = plan_invariants._test_per_week(None, _Case(), _season(two), None, _rules())
    assert [f.invariant for f in found] == ["test.per_week"]
    one = _week(MONDAY, "recovery", _test_session(MONDAY))
    assert not plan_invariants._test_per_week(None, _Case(), _season(one), None, _rules())
    load = _week(MONDAY, "load", _test_session(MONDAY), _test_session(MONDAY + timedelta(1)))
    assert not plan_invariants._test_per_week(None, _Case(), _season(load), None, _rules())


def _long_build(tested: dict[int, bool], weeks: int = 12) -> dict[str, Any]:
    out = []
    for i in range(weeks):
        monday = MONDAY + timedelta(weeks=i)
        sessions = [_percent_session(monday + timedelta(days=2))]
        if tested.get(i):
            sessions.append(_test_session(monday + timedelta(days=4)))
        out.append(_week(monday, "load", *sessions))
    return _season(*out)


def test_a_sport_in_percent_of_its_threshold_without_a_retest_fails_the_invariant() -> None:
    case = _Case(tests=True)
    found = plan_invariants._retest_due(None, case, _long_build({}), _Plan(), _rules())
    assert [f.invariant for f in found] == ["test.retest_due"]
    # Due after 8 weeks, 1 week late allowed: the first failing week is the 10th.
    assert found[0].where == (MONDAY + timedelta(weeks=9)).isoformat()
    assert found[0].severity == "error"
    # A test every 5 weeks keeps it fresh; a sport without tests on is not held to it.
    assert not plan_invariants._retest_due(
        None, case, _long_build({3: True, 8: True}), _Plan(), _rules()
    )
    assert not plan_invariants._retest_due(None, _Case(), _long_build({}), _Plan(), _rules())
    # The builder names a test it had no room for: a warning, not an error.
    named = _long_build({})
    named["notes"] = [{"kind": "incomplete", "weeks": [found[0].where]}]
    again = plan_invariants._retest_due(None, case, named, _Plan(), _rules())
    assert again[0].severity == "warning"
    # Weeks outside the phases of the test do not count.
    off = plan_invariants._retest_due(None, case, _long_build({}), _Plan(["base"]), _rules())
    assert not off


def test_percent_key_sports_reads_the_steps_of_key_sessions() -> None:
    monday = MONDAY
    easy = {**_percent_session(monday), "role": "easy"}
    zones = {**_percent_session(monday), "description": "Main set\n- 10m Z3\n"}
    assert plan_builder.percent_key_sports([_percent_session(monday)]) == {"run"}
    assert not plan_builder.percent_key_sports([easy, zones])
    eased = {**_percent_session(monday), "eased_for": "race"}
    assert not plan_builder.percent_key_sports([eased])


# --- the builder -----------------------------------------------------------------------------


def _recovery_monday(season: dict[str, Any], after: int = 2) -> date:
    weeks = [w for w in season["weeks"] if w["kind"] == "recovery"]
    return date.fromisoformat(weeks[after]["start"])


def test_the_builder_plans_no_test_within_the_kb_days_of_a_race(kb) -> None:  # noqa: F811
    """A 10 km C race on the Sunday before a recovery week: the week's test stood two days
    after it (a C race of an hour keeps one day of recovery). Now it waits, none lies within
    7 days of the race, and the invariant holds."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="2:1")
    monday = _recovery_monday(_draft(kb))
    race = monday - timedelta(days=1)
    add_race(kb.engine, "Lakeside 10", race, "C", sport="run", distance_m=10000)
    plain = _draft(kb)
    assert [t for t in _tests(plain) if abs((_day(t) - race).days) <= 7], "precondition"
    _season_kb(kb, SEASON_KB + TESTS_KB)
    season = _draft(kb)
    assert _tests(season)
    assert not [t for t in _tests(season) if abs((_day(t) - race).days) <= 7]
    case = _Case(tests=True)
    case.sport = "triathlon"  # type: ignore[attr-defined]
    rules = season_method.parse(f"```toml\n{SEASON_KB + TESTS_KB}\n```")
    assert not plan_invariants._test_near_race(None, case, season, None, rules)
    assert plan_invariants._test_near_race(None, case, plain, None, rules)
    # The test that waited is named.
    week = next(w for w in season["weeks"] if w["start"] == monday.isoformat())
    assert any(c["kind"] == "dropped" and c["role"] == "test" for c in week["checks"]), week


def test_the_builder_retests_a_sport_whose_key_sessions_are_in_percent(kb) -> None:  # noqa: F811
    """Daniels' time trial falls once, at the end of a phase, in a 10k season of 27 weeks while
    the key sessions are in % of threshold; with ``retest_weeks`` a retest follows within
    the KB's weeks, at least the spacing after the first, and the audit finds nothing."""
    _settings(
        kb, method="daniels", sport="run", distance="10k", hours_min=6, hours_max=9, rhythm="3:1"
    )
    _season_kb(kb, SEASON_KB + TESTS_KB.replace("retest_weeks = 8\n", ""))
    plain = _tests(_draft(kb))
    _season_kb(kb, SEASON_KB + TESTS_KB)
    season = _draft(kb)
    tests = _tests(season)
    assert len(plain) == 1 and len(tests) > len(plain)
    days = sorted(_day(t) for t in tests)
    assert all(b - a >= timedelta(weeks=6) for a, b in pairwise(days))
    current = plan_builder.chosen_settings(kb.settings.data_dir)
    plan, _ = plan_methods.season_plan(kb.engine, current, workout_method.load(kb.engine))
    assert plan is not None
    case = _Case(**current)
    assert not plan_invariants._retest_due(None, case, season, plan, _kb(kb))


def _kb(rt) -> dict[str, Any]:
    return season_method.load(rt.engine)


def test_a_recovery_week_holds_one_test_by_the_kb(kb) -> None:  # noqa: F811
    """The KB's ``per_recovery_week`` caps the tests of a recovery week even where the method
    would allow more; the sport that waited longest goes first."""
    _season_kb(kb, SEASON_KB + TESTS_KB.replace("per_recovery_week = 1", "per_recovery_week = 1"))
    _settings(kb, rhythm="2:1")
    season = _draft(kb)
    for w in season["weeks"]:
        if w["kind"] == "recovery":
            assert len([s for s in w["sessions"] if s.get("role") == "test"]) <= 1, w["start"]
    case = _Case(tests=True)
    case.sport = "triathlon"  # type: ignore[attr-defined]
    rules = season_method.parse(f"```toml\n{SEASON_KB + TESTS_KB}\n```")
    assert not plan_invariants._test_per_week(None, case, season, None, rules)


def test_the_rules_the_kb_lacks_are_named(kb) -> None:  # noqa: F811
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="2:1")
    season = _draft(kb)
    rules = {n.get("rule") for n in season["notes"]}
    assert {"tests.race_buffer_days", "tests.per_recovery_week", "tests.retest_weeks"} <= rules
    _season_kb(kb, SEASON_KB + TESTS_KB)
    named = {n.get("rule") for n in _draft(kb)["notes"]}
    assert not {r for r in named if str(r).startswith("tests.")}
