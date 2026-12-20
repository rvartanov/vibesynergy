"""#783: what follows a race. A long C race, like a long B race, makes the week after it a
recovery week; the recovery days after a B or C race hold no strength when the KB says so.
Synthetic data only: made-up races, settings and plans."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, ClassVar

from test_long_sessions import (
    TODAY,
    _draft,
    _season_kb,
    _settings,
    kb,  # noqa: F401  (the fixture)
)
from test_race_rhythm import RULES, _case, _race, _session, _week
from test_race_week_load import _week_of
from test_tests_and_race_weeks import B_RACE, SEASON_KB, _b_half, _day
from tests_helpers import add_race

from vibesynergy.query import plan_invariants, season_method

C_RULES = (
    "recovery_week_over_minutes = 150\nrecovery_week_long_share = 0.5\nrecovery_strength = false\n"
)
KB_BODY = SEASON_KB.replace("[races.B]\n", "[races.B]\n" + RULES + "recovery_strength = false\n", 1)
KB_BODY = KB_BODY.replace("[races.C]\n", "[races.C]\n" + C_RULES, 1)


def _trail(rt, day: date = B_RACE) -> None:
    """A 42 km trail run: 252 minutes at the synthetic 6 min a km, a long C race."""
    add_race(rt.engine, "Hillside Trail", day, "C", sport="run", distance_m=42000)


def test_the_week_after_a_long_c_race_is_a_recovery_week(kb) -> None:  # noqa: F811
    _season_kb(kb, KB_BODY)
    _settings(kb, rhythm="3:1")
    _trail(kb)
    season = _draft(kb)
    after = _week_of(season, B_RACE + timedelta(days=7))
    assert after["kind"] == "recovery" and after["after_race"] == "C"
    assert after["hours"] < max(w["hours"] for w in season["weeks"] if w["start"] < after["start"])
    case = _case(_race(B_RACE, "run", 42, "C"))
    assert not plan_invariants._after_race(None, case, season, None, season_method.load(kb.engine))


def test_a_short_c_race_and_a_missing_rule_leave_the_week_alone(kb) -> None:  # noqa: F811
    _season_kb(kb, KB_BODY)
    _settings(kb, rhythm="3:1")
    add_race(kb.engine, "Parkside 10k", B_RACE, "C", sport="run", distance_m=10000)
    assert not _week_of(_draft(kb), B_RACE + timedelta(days=7)).get("after_race")
    _season_kb(kb, SEASON_KB)  # no recovery_week_over_minutes for C
    season = _draft(kb)
    assert "races.C.recovery_week_over_minutes" in {n.get("rule") for n in season["notes"]}


def test_no_strength_in_the_recovery_days_after_a_race_when_the_kb_says_so(kb) -> None:  # noqa: F811
    _season_kb(kb, KB_BODY)
    _settings(kb, rhythm="3:1", strength=True)
    _b_half(kb)  # 127 minutes: 3 recovery days
    season = _draft(kb)
    rules = season_method.load(kb.engine)
    case = _case(_race(B_RACE, "run", 21.1, "B"))
    after = _week_of(season, B_RACE + timedelta(days=7))
    window = {B_RACE + timedelta(days=k) for k in (1, 2, 3)}
    assert not [s for s in after["sessions"] if s["sport"] == "strength" and _day(s) in window]
    assert not [
        f
        for f in plan_invariants._race_recovery(None, case, season, None, rules)
        if "strength" in f.seen
    ]


def test_the_check_names_strength_in_the_recovery_days() -> None:
    rules = {
        "races": {"B": {"recovery_days": [{"days": 3}], "recovery_strength": False}},
        "race_length": {"minutes_per_km": {"run": 6.0}},
    }
    start = TODAY + timedelta(days=7)
    race_day = start + timedelta(days=6)
    case = _case(_race(race_day, "run", 21.1, "B"))
    gym = _session(race_day + timedelta(days=2), "strength", "strength", 45, "moderate")
    season = {"weeks": [_week(start + timedelta(days=7), "load", [gym])]}
    found = plan_invariants._race_recovery(None, case, season, None, rules)
    assert [f.invariant for f in found] == ["race.recovery"] and "strength" in found[0].seen
    rules["races"]["B"]["recovery_strength"] = True
    assert not plan_invariants._race_recovery(None, case, season, None, rules)


# --- #784: tests and the athlete's own hard moments are hard days ---------------------------

DAY = "2026-11-10"


def _s(sport: str, role: str | None, load: str, day: str = DAY, **more: Any) -> dict[str, Any]:
    return {"date": day, "sport": sport, "role": role, "load": load, "template": "t", **more}


def test_a_fixed_hard_moment_keeps_its_day_and_the_plans_hard_session_moves() -> None:
    from vibesynergy.query import plan_builder

    group = _s("run", None, "hard", fixed=True)
    key = _s("ride", "key1", "hard")
    out = plan_builder._one_hard_a_day([group, key], None)  # pyright: ignore[reportPrivateUsage]
    assert group in out and [s for s in out if s.get("was")] == [out[1]]
    assert out[1]["eased_for"] == "hard_days"
    # A fixed moment that is not hard does not claim the day; two fixed ones are left alone.
    easy = _s("run", None, "moderate", fixed=True)
    assert plan_builder._one_hard_a_day([easy, key], None) == [easy, key]  # pyright: ignore[reportPrivateUsage]
    two = [group, _s("swim", None, "hard", fixed=True)]
    assert plan_builder._one_hard_a_day(two, None) == two  # pyright: ignore[reportPrivateUsage]


def test_a_hard_test_takes_a_hard_day_whatever_race_counts() -> None:
    from vibesynergy.query import plan_builder

    test = _s("ride", "test", "hard", "2026-11-11")
    reserved, before = plan_builder._test_hard_days([test], frozenset(), False)  # pyright: ignore[reportPrivateUsage]
    assert reserved == {date(2026, 11, 11)} and before == {date(2026, 11, 10)}
    easy = _s("run", "test", "easy", "2026-11-11")
    assert plan_builder._test_hard_days([easy], frozenset(), False)[0] == set()  # pyright: ignore[reportPrivateUsage]


class _Plan:
    """A method with two hard days a week, 48 hours apart (made up)."""

    min_gap_days = 2
    data: ClassVar[dict[str, Any]] = {"hard_days": {}}

    def per_week(self, *_a: Any) -> int:
        return 2


def _hard_week(*sessions: dict[str, Any]) -> dict[str, Any]:
    monday = date(2026, 11, 9)
    return {
        "start": monday.isoformat(),
        "kind": "load",
        "phase": "base",
        "method_phase": "base",
        "week_kind": None,
        "races": [],
        "sessions": [{"name": s["role"] or "moment", **s} for s in sessions],
    }


def test_the_checks_name_a_test_next_to_a_hard_day_and_a_second_hard_session() -> None:
    case = _case()
    key = _s("ride", "key1", "hard", "2026-11-10")
    test = _s("run", "test", "hard", "2026-11-11")
    season = {"weeks": [_hard_week(key, test)]}
    found = plan_invariants._hard(None, case, season, _Plan(), {})  # pyright: ignore[reportPrivateUsage]
    assert [f.invariant for f in found] == ["hard.spacing"]
    assert "under 2 days" in found[0].seen
    # Two days apart is fine; a test between two hard days with room for two is too many.
    far = _s("run", "test", "hard", "2026-11-12")
    assert not plan_invariants._hard(None, case, {"weeks": [_hard_week(key, far)]}, _Plan(), {})  # pyright: ignore[reportPrivateUsage]
    third = _s("swim", "key2", "hard", "2026-11-14")
    found = plan_invariants._hard(None, case, {"weeks": [_hard_week(key, far, third)]}, _Plan(), {})  # pyright: ignore[reportPrivateUsage]
    assert any("hard days with tests, method 2" in f.seen for f in found)
    # A hard moment of the athlete with a hard session of the plan on its day.
    moment = _s("run", None, "hard", "2026-11-10", fixed=True)
    both = {"weeks": [_hard_week(moment, key)]}
    found = plan_invariants._one_hard(None, case, both, None, {})  # pyright: ignore[reportPrivateUsage]
    assert [f.invariant for f in found] == ["day.one_hard"] and "2 hard sessions" in found[0].seen
    assert not plan_invariants._one_hard(None, case, {"weeks": [_hard_week(moment)]}, None, {})  # pyright: ignore[reportPrivateUsage]
