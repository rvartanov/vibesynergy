"""#290 phase B (F9, F10, F17, F18, F21; F22, F23, F26): tests and race weeks.

Tests follow the knowledge base (KB): a method's test only in the phases it names
(``[tests.<sport>] phases``), two tests of one sport at least the KB's spacing apart (the
season method's ``[recent] test_fresh_weeks`` within the method's ``every_weeks``), counting
the athlete's last real test. With ``race_counts`` a hard test takes one of the week's hard
days (``hard_days.per_week``; a recovery week holds at most ``hard_days.recovery_tests``).
A test day comes after an easy day, has no long session of any sport and is not the day
before a race.

Race weeks: no long, key or brick session and no test on the easy days around a B or C race
(``[races.<P>] easy_days_before / easy_days_after``): it moves to another day of the week or
goes, named in the plan. Never two endurance sessions of one sport on one day. A brick on
the long ride's day (a race simulation) shortens the long run right after it by the method's
``[addons.bricks] sim_long_share``.

Synthetic data only: made-up races, thresholds and settings."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from itertools import pairwise
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from test_long_sessions import (
    KEY_LIMITS,
    LIMITS,
    SPLIT,
    TODAY,
    _draft,
    _season_kb,
    _settings,
    kb,  # noqa: F401  (the fixture)
)
from test_plan_methods import DOCS
from test_race_blocks import SEASON
from test_recent_start import RECENT
from tests_helpers import add_race, as_seed

from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.portal import prefs
from vibesynergy.query import (
    knowledge,
    plan_builder,
    plan_methods,
    plan_model,
    plan_preferences,
    thresholds,
    workout_method,
)
from vibesynergy.store.schema import plan_session

SEASON_KB = SPLIT + LIMITS + KEY_LIMITS + SEASON + RECENT


def _tests(season: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for w in season["weeks"] for s in w["sessions"] if s.get("role") == "test"]


def _day(s: dict[str, Any]) -> date:
    return date.fromisoformat(s["date"])


def _family(s: dict[str, Any]) -> str:
    return plan_builder._family(s) or s["sport"]  # pyright: ignore[reportPrivateUsage]


def _weeks_apart(a: dict[str, Any], b: dict[str, Any]) -> int:
    return (_day(b) - _day(a)).days // 7


# --- tests ------------------------------------------------------------------------------------


def test_tests_keep_the_kb_spacing_and_a_recovery_week_stays_light(kb) -> None:  # noqa: F811
    """F21: a triathlon with a 2:1 rhythm had a run, a swim and a bike test in every
    recovery week. Now two tests of one sport are the KB's spacing apart (the season
    method's 6 weeks within Friel's 3 to 4: 4 weeks), and a recovery week holds at most the
    method's ``recovery_tests`` (1), the sport that waited longest first."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="2:1")
    season = _draft(kb)
    tests = _tests(season)
    assert {_family(t) for t in tests} == {"run", "ride", "swim"}
    for sport in ("run", "ride", "swim"):
        mine = [t for t in tests if _family(t) == sport]
        assert all(_weeks_apart(a, b) >= 4 for a, b in pairwise(mine))
    per_week = Counter(_day(t) - timedelta(days=_day(t).weekday()) for t in tests)
    assert max(per_week.values()) == 1
    recovery = [w for w in season["weeks"] if w["kind"] == "recovery"]
    # The three sports take turns: the first three recovery weeks test three sports.
    assert [
        next(_family(s) for s in w["sessions"] if s.get("role") == "test") for w in recovery[:3]
    ] == ["swim", "ride", "run"]


def test_without_the_recovery_rule_a_recovery_week_holds_no_hard_test(kb) -> None:  # noqa: F811
    """F9: the method counts a test as a hard day (``race_counts``) and allows none in a
    recovery week; without ``recovery_tests`` there is no test there, and the plan says so."""
    _season_kb(kb, SEASON_KB)
    friel = (DOCS / "method-friel.md").read_text(encoding="utf-8")
    knowledge.upsert_article(
        as_seed(kb.engine, "method-friel"),
        slug="method-friel",
        title="Friel",
        topic=plan_methods.TOPIC,
        body_md=friel.replace("recovery_tests = 1\n", ""),
        author="athlete",
        status="active",
    )
    _settings(kb, rhythm="2:1")
    season = _draft(kb)
    assert not _tests(season)
    (note,) = [n for n in season["notes"] if n.get("rule") == "hard_days.recovery_tests"]
    assert "herstelweek" in note["text"]


def test_a_real_test_counts_for_the_spacing(kb) -> None:  # noqa: F811
    """F21: the athlete's last real test (his newest threshold) counts too."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="2:1")
    first = next(
        _day(t) for t in _tests(_draft(kb)) if _family(t) == "swim"
    )  # the first swim test without a recent one
    thresholds.set_value(
        kb.engine,
        sport="swim",
        metric="css",
        value=100,
        date_set=TODAY - timedelta(days=3),
        today=TODAY,
    )
    later = [t for t in _tests(_draft(kb)) if _family(t) == "swim"]
    assert later and all(_day(t) > first for t in later)
    assert all((_day(t) - (TODAY - timedelta(days=3))).days >= 4 * 7 for t in later)


def test_a_test_only_in_the_phases_it_names(kb) -> None:  # noqa: F811
    """F18: Lydiard's time trial belongs to the coordination phase, not every phase."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, sport="run", distance="10k", method="lydiard", hours_min=5, hours_max=8)
    season = _draft(kb)
    tests = [(w, s) for w in season["weeks"] for s in w["sessions"] if s.get("role") == "test"]
    assert tests
    assert {w.get("method_phase") for w, _ in tests} == {"coordination"}
    # Two time trials at least the spacing apart: 6 weeks within Lydiard's 1 to 2: 2 weeks.
    days = [_day(s) for _, s in tests]
    assert all((b - a).days >= 14 for a, b in pairwise(days))


@pytest.mark.parametrize(
    ("method", "sport", "distance", "hours"),
    [
        ("friel", "triathlon", "full", (9, 20)),
        ("norwegian", "run", "5k", (6, 10)),
        ("maf", "triathlon", "olympic", (6, 10)),
    ],
)
def test_a_test_comes_after_an_easy_day_and_not_on_a_long_day(
    kb,  # noqa: F811
    method: str,
    sport: str,
    distance: str,
    hours: tuple[int, int],
) -> None:
    """F10, F17: no hard session (another test included) the day before a test, no long
    session of any sport on the test day, no test the day before a race."""
    _season_kb(kb, SEASON_KB)
    _settings(
        kb, method=method, sport=sport, distance=distance, hours_min=hours[0], hours_max=hours[1]
    )
    add_race(
        kb.engine,
        "Lakeside 10",
        TODAY + timedelta(days=7 * 8 + 6),
        "C",
        sport="run",
        distance_m=10000,
    )
    season = _draft(kb)
    sessions = [s for w in season["weeks"] for s in w["sessions"]]
    races = {date.fromisoformat(r["date"]) for w in season["weeks"] for r in w["races"]}
    races.add(date.fromisoformat(season["race_date"]))
    hard = {_day(s) for s in sessions if s.get("load") == "hard" and not s.get("fixed")}
    longs = {_day(s) for s in sessions if s.get("role") == "long"}
    tests = _tests(season)
    assert tests
    for t in tests:
        assert _day(t) - timedelta(days=1) not in hard, t["date"]
        assert _day(t) not in longs, t["date"]
        assert _day(t) + timedelta(days=1) not in races, t["date"]


def test_no_strength_in_the_method_s_last_days_before_the_a_race(kb) -> None:  # noqa: F811
    """F9: ``[addons.strength] stop_days_before_A`` (10 in Friel): a load week whose
    strength days fall in those days plans no strength there."""
    _settings(kb)
    current = plan_builder.chosen_settings(kb.settings.data_dir)
    method = workout_method.load(kb.engine)
    plan, _ = plan_methods.season_plan(kb.engine, current, method)
    assert plan is not None and plan_builder.strength_stop(plan, None) == 10
    week = {"method_phase": "base", "phase": "base", "kind": "load", "week_kind": None}
    minutes = {"swim": 120.0, "ride": 300.0, "run": 180.0}

    def strength(no_strength: frozenset[int]) -> list[int]:
        rules = plan_builder.TestRules({}, None, no_strength)
        specs, _ = plan_builder._method_specs(  # pyright: ignore[reportPrivateUsage]
            week, minutes, current, plan, method, set(), {}, 0, rules
        )
        return [day for day, sport, *_ in specs if sport == "strength"]

    # STR-2 (#737): after the key sessions of the week (days 1 and 3 here), not on fixed days.
    assert strength(frozenset()) == [1, 3]
    assert strength(frozenset({3, 4, 5, 6})) == [1]


# --- race weeks -------------------------------------------------------------------------------

B_RACE = TODAY + timedelta(days=7 * 13 + 6)  # a Sunday in the build


def _b_half(rt, day: date = B_RACE) -> None:
    add_race(rt.engine, "Riverside Half", day, "B", sport="run", distance_m=21100)


def test_a_b_race_has_no_long_key_or_test_on_its_easy_days(kb) -> None:  # noqa: F811
    """F22: the easy days before and after a B race (``[races.B]``, 2 and 1 in the
    synthetic season method; the method's own on top) hold no long, key or brick session
    and no test. What moved stays a long session earlier in the week; what could not move
    is named."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="3:1")
    _b_half(kb)
    season = _draft(kb)
    window = {B_RACE + timedelta(days=k) for k in range(-2, 2)}
    week = next(w for w in season["weeks"] if any(r["priority"] == "B" for r in w["races"]))
    for s in week["sessions"]:
        if _day(s) in window and not s.get("fixed"):
            assert s.get("role") not in ("long", "key1", "key2", "key3", "brick", "test"), s
            assert s.get("load") != "hard", s
    # The long ride of the race weekend does not move earlier in the week (#290 F30): it
    # goes, and the plan says why.
    rides = [s for s in week["sessions"] if s["sport"] == "ride" and s.get("role") == "long"]
    assert all(_day(s) < B_RACE - timedelta(days=2) for s in rides)
    assert not [s for s in week["sessions"] if s.get("moved_for") == "race"]
    assert any(c["kind"].startswith("race_") for c in week["checks"]), week["checks"]


def test_never_two_endurance_sessions_of_one_sport_on_a_day(kb) -> None:  # noqa: F811
    """F23: the weekend is not available and the long ride moves to a weekday: it does not
    join a day that already has an endurance ride; when no day is free the shorter one goes
    and the plan says so."""
    _season_kb(kb, SEASON_KB)
    _settings(
        kb,
        rhythm="3:1",
        preferences={"long_ride_days": [5, 6], "long_run_days": [5, 6]},
    )
    _b_half(kb)
    season = _draft(kb)
    for w in season["weeks"]:
        by_day = Counter(
            (s["date"], _family(s)) for s in w["sessions"] if plan_preferences.is_endurance(s)
        )
        assert max(by_day.values(), default=0) <= 1, w["start"]


SIM = """
[race_sim]
long_share = 0.7
within_days = 1
"""


def _apply(rt) -> dict[str, Any]:
    return plan_builder.apply(
        rt.engine, rt.settings.data_dir, TODAY, reason="build", author="athlete", horizon_end=TODAY
    )


def _simulation(rt, day: date) -> None:
    """A race simulation made with the AI coach: swim, ride and run as one multisport."""
    for slot, sport, name, minutes in (
        ("ms1-swim", "Swim", "Simulatie: zwemmen", 30),
        ("ms2-ride", "Ride", "Simulatie: fietsen", 150),
        ("ms3-run", "Run", "Simulatie: lopen", 40),
    ):
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=day,
            name=name,
            sport=sport,
            description=f"Racetempo.\n\n- {minutes}m Z3 HR",
            reason="race simulation",
            author="ai-coach",
            slot=slot,
        )


def _long_runs(rt) -> dict[date, int]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(plan_session).where(
                plan_session.c.status == "planned", plan_session.c.sport == "Run"
            )
        ).mappings()
        return {
            r["date"]: round((r["duration_s"] or 0) / 60)
            for r in rows
            if "Lange duurloop" in r["name"]
        }


def test_a_race_simulation_shortens_the_long_session_after_it(kb) -> None:  # noqa: F811
    """F26: a race simulation the plan keeps (a multisport the athlete made with the AI
    coach) on a Saturday, and the season's long run on the Sunday: that long run keeps the
    season method's ``[race_sim] long_share`` and the revision names it."""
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
    before = _long_runs(kb)
    sunday = next(d for d in sorted(before) if d > TODAY + timedelta(days=7 * 14))
    _simulation(kb, sunday - timedelta(days=1))
    out = _apply(kb)
    after = _long_runs(kb)
    assert after[sunday] <= 0.7 * before[sunday] + 5
    assert all(after[d] == m for d, m in before.items() if d != sunday)
    (note,) = [f for f in out["flags"] if f.get("kind") == "race_sim"]
    assert format_user_date(sunday) in note["text"]
    # Without the rule the long run stays and the missing rule is named.
    _season_kb(kb, SEASON_KB)
    out = _apply(kb)
    assert _long_runs(kb)[sunday] == before[sunday]
    assert "race_sim.long_share" in {f.get("rule") for f in out["flags"]}


def test_the_long_run_after_a_simulation_keeps_the_language_of_the_plan(kb) -> None:  # noqa: F811
    """#969: ``merge`` renders that run again, and it came back in Dutch in an English plan."""
    _season_kb(kb, SEASON_KB + SIM)
    _settings(kb, strength=False)
    stored = prefs.load(kb.settings.data_dir)
    prefs.save(kb.settings.data_dir, {**stored, "language": "en"})
    plan_model.create_plan(
        kb.engine,
        name="Season",
        start=TODAY,
        end=TODAY + timedelta(days=7 * 30),
        reason="new season",
        author="athlete",
    )
    _apply(kb)
    season = _draft(kb)
    assert season["language"] == "en"
    sunday = next(
        _day(s)
        for w in season["weeks"][14:]
        for s in w["sessions"]
        if s["sport"] == "run" and s.get("role") == "long"
    )
    _simulation(kb, sunday - timedelta(days=1))
    seen: list[str] = []
    real = plan_builder._after_simulation

    def spy(s, day, sims, rule, method, *rest):
        seen.append(method.lang)
        return real(s, day, sims, rule, method, *rest)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(plan_builder, "_after_simulation", spy)
        _apply(kb)
    assert set(seen) == {"en"}


def test_strength_does_not_follow_a_key_session_into_the_days_before_a_b_race(
    kb,  # noqa: F811
    monkeypatch,
) -> None:
    """#969: strength moved along to a key session on an easy day before the race, where
    neither may stay; the days of the race window are closed for it from the start."""
    _season_kb(kb, SEASON_KB)
    _settings(kb, rhythm="3:1")
    _b_half(kb)
    monday = B_RACE - timedelta(days=6)
    closed: list[set[int]] = []
    real = plan_builder._strength_on_key_days

    def spy(start, sessions, current, place, blocked=frozenset()):
        if start == monday:
            closed.append(set(blocked))
        return real(start, sessions, current, place, blocked)

    monkeypatch.setattr(plan_builder, "_strength_on_key_days", spy)
    _draft(kb)
    assert closed and all({4, 5, 6} <= days for days in closed)


@pytest.mark.parametrize("rest", [(), (1,), (4,), (1, 4), (1, 3), (1, 3, 6)])
def test_a_method_with_fixed_strength_days_follows_the_days_he_trains(rest) -> None:
    """A fixed day he does not train gives another one, two days or more from the other."""
    week = [(0, "run", "run_easy", 0.2, "easy"), (2, "run", "run_threshold", 0.2, "key1"),
            (3, "run", "run_easy", 0.2, "easy"), (5, "run", "run_long", 0.4, "long")]  # fmt: skip
    current = {"training_days": [d for d in range(7) if d not in rest]}
    found = plan_builder.strength_days(2, week, current, [], [1, 3], ["hard_day", "after_easy"])
    assert len(found) == 2 and not set(found) & set(rest)
    assert found[1] - found[0] >= 2
    if not set(rest) & {1, 3}:
        assert found == [1, 3]  # the method's own days


def test_a_method_without_its_own_stop_takes_the_season_method_s() -> None:
    plan = SimpleNamespace(data={"addons": {"strength": {"mode": "allows"}}})
    assert plan_builder.strength_stop(plan, {"stop": 10}) == 10
    assert plan_builder.strength_stop(plan, None) is None
    plan.data["addons"]["strength"]["stop_days_before_A"] = 7
    assert plan_builder.strength_stop(plan, {"stop": 10}) == 7
