"""#730: B races steer the rhythm.

The week after a B race that takes longer than the season method's
``[races.B] recovery_week_over_minutes`` is a recovery week in the rhythm, with its long
session capped at ``recovery_week_long_share`` of the longest one so far. A B race's own week
has at most ``sharpen_per_sport`` sharpening sessions per sport and no hard strength in the
``heavy_strength_days`` before the race. The plan audit's invariants ``rhythm.after_b_race``
and ``week.b_race_shape`` check both.

Synthetic data only: made-up races, settings and plans."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta
from itertools import pairwise
from typing import Any

from test_long_sessions import (
    TODAY,
    _draft,
    _season_kb,
    _settings,
    kb,  # noqa: F401  (the fixture)
)
from test_race_week_load import _case, _race, _week_of
from test_tests_and_race_weeks import B_RACE, SEASON_KB, _b_half, _day
from tests_helpers import add_race

from vibesynergy.query import plan_invariants, season_method

RULES = (
    "recovery_week_over_minutes = 150\n"
    "recovery_week_long_share = 0.5\n"
    "sharpen_per_sport = 1\n"
    "heavy_strength_days = 6\n"
)
KB_BODY = SEASON_KB.replace("[races.B]\n", "[races.B]\n" + RULES, 1)
# An 80 km ride takes 176 minutes at the synthetic 2.2 min per km: longer than the 150 minutes.
LONG_RACE_KM = 80


def _rules(rt) -> dict[str, Any]:
    return season_method.load(rt.engine)


def _long_ride(rt) -> None:
    add_race(rt.engine, "Lakeside ride", B_RACE, "B", sport="ride", distance_m=LONG_RACE_KM * 1000)


def _week_after(season: dict[str, Any]) -> dict[str, Any]:
    return _week_of(season, B_RACE + timedelta(days=7))


def test_the_week_after_a_long_b_race_is_a_recovery_week_with_a_capped_long_session(kb) -> None:  # noqa: F811
    _season_kb(kb, KB_BODY)
    _settings(kb, rhythm="3:1")
    _long_ride(kb)
    season = _draft(kb)
    after = _week_after(season)
    assert after["kind"] == "recovery"
    assert after["after_b_race"] is True
    longest = max(
        s["minutes"]
        for w in season["weeks"]
        if w["start"] < after["start"]
        for s in w["sessions"]
        if s.get("role") == "long" and s["sport"] == "ride"
    )
    for s in after["sessions"]:
        if s.get("role") == "long" and s["sport"] == "ride":
            assert s["minutes"] <= longest * 0.5 + 5, s
    assert any(n.get("kind") == "b_race_rhythm" for n in season["notes"])
    case = _case(_race(B_RACE, "ride", LONG_RACE_KM, "B"))
    assert not plan_invariants._after_b_race(None, case, season, None, _rules(kb))
    # The rhythm counts again from that week: two recovery weeks never follow each other.
    kinds = [w["kind"] for w in season["weeks"]]
    assert ("recovery", "recovery") not in list(pairwise(kinds))


def test_a_short_b_race_does_not_change_the_week_after(kb) -> None:  # noqa: F811
    """A half marathon takes about 127 minutes (the synthetic 6 min a km): under the limit."""
    _season_kb(kb, KB_BODY)
    _settings(kb, rhythm="3:1")
    _b_half(kb)
    season = _draft(kb)
    assert not _week_after(season).get("after_b_race")
    assert not [n for n in season["notes"] if n.get("kind") == "b_race_rhythm"]


def test_without_the_rule_the_week_stays_and_the_rule_is_named(kb) -> None:  # noqa: F811
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="3:1")
    _long_ride(kb)
    season = _draft(kb)
    assert not _week_after(season).get("after_b_race")
    rules = {n.get("rule") for n in season["notes"]}
    assert "races.B.recovery_week_over_minutes" in rules
    assert "races.B.sharpen_per_sport" in rules


def test_a_b_race_week_has_one_sharpening_session_per_sport_and_no_heavy_strength(kb) -> None:  # noqa: F811
    _season_kb(kb, KB_BODY)
    _settings(kb, rhythm="3:1", strength=True)
    _b_half(kb)
    season = _draft(kb)
    week = _week_of(season, B_RACE)
    sharpening: Counter = Counter()
    for s in week["sessions"]:
        if s.get("fixed"):
            continue
        if s["sport"] == "strength":
            assert not (s.get("load") == "hard" and 0 <= (B_RACE - _day(s)).days <= 6), s
        elif (
            s["sport"] not in ("mobility", "core")
            and not s.get("eased_for")
            and (s.get("role") in ("key1", "key2", "key3", "test") or s.get("load") == "hard")
        ):
            sharpening[s["sport"]] += 1
    assert all(n <= 1 for n in sharpening.values()), sharpening
    case = _case(_race(B_RACE, "run", 21.1, "B"))
    assert not plan_invariants._b_race_shape(None, case, season, None, _rules(kb))


# --- the invariants fail on a plan that ignores the B race --------------------------------------


def _session(day, sport: str, role: str, minutes: int, load: str, **extra: Any) -> dict[str, Any]:
    return {
        "date": day.isoformat(),
        "sport": sport,
        "role": role,
        "minutes": minutes,
        "load": load,
        "name": f"Made-up {role}",
        **extra,
    }


def _week(monday, kind: str, sessions: list[dict[str, Any]], races=()) -> dict[str, Any]:
    return {
        "start": monday.isoformat(),
        "kind": kind,
        "phase": "build",
        "sessions": sessions,
        "races": list(races),
    }


def test_the_invariants_fail_on_a_plan_that_ignores_a_long_b_race() -> None:
    """The synthetic example of the issue: a 4 h B race on a Saturday; the next week is a load
    week with the season's longest ride, and the race week has heavy strength early and two
    key rides."""
    rules = {
        "races": {
            "B": {
                "recovery_week_over_minutes": 150,
                "recovery_week_long_share": 0.5,
                "sharpen_per_sport": 1,
                "heavy_strength_days": 6,
            }
        },
        "race_length": {"minutes_per_km": {"ride": 2.2}},
    }
    start = TODAY + timedelta(days=7)
    race_day = start + timedelta(days=7 * 3 + 6)
    case = _case(_race(race_day, "ride", 110, "B"))  # 242 minutes
    before = _week(
        start + timedelta(days=14),
        "load",
        [_session(start + timedelta(days=19), "ride", "long", 180, "easy")],
    )
    race_week = _week(
        start + timedelta(days=21),
        "load",
        [
            _session(start + timedelta(days=21), "strength", "strength", 50, "hard"),
            _session(start + timedelta(days=22), "ride", "key1", 60, "hard"),
            _session(start + timedelta(days=24), "ride", "key2", 60, "hard"),
        ],
        races=[{"title": "Made-up race", "date": race_day.isoformat(), "priority": "B"}],
    )
    after = _week(
        start + timedelta(days=28),
        "load",
        [_session(start + timedelta(days=33), "ride", "long", 240, "easy")],
    )
    season = {"weeks": [before, race_week, after]}
    found = plan_invariants._after_b_race(None, case, season, None, rules)
    assert [f.invariant for f in found] == ["rhythm.after_b_race"]
    assert "load week after a 242-min B race" in found[0].seen
    shape = plan_invariants._b_race_shape(None, case, season, None, rules)
    assert {f.invariant for f in shape} == {"week.b_race_shape"}
    assert len(shape) == 2  # the strength three days before the race, two key rides
    # A recovery week whose long ride is not capped fails too; a capped one passes.
    after["kind"] = "recovery"
    assert "at most 90" in plan_invariants._after_b_race(None, case, season, None, rules)[0].seen
    after["sessions"][0]["minutes"] = 90
    assert not plan_invariants._after_b_race(None, case, season, None, rules)
