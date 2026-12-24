"""#785: a run of days in a row with endurance training stays within the KB's limit; the
builder marks the shortest easy sessions of a longer run optional, with the reason. Synthetic
athletes and sessions only."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from vibesynergy.query import knowledge, plan_builder, plan_checks, plan_invariants, season_method

MONDAY = date(2027, 1, 4)  # a Monday, made up


def _s(day: date, sport: str = "run", role: str = "easy", minutes: int = 40, **extra) -> dict:
    return {
        "date": day.isoformat(),
        "sport": sport,
        "role": role,
        "minutes": minutes,
        "description": "- 40m Z2",
        **extra,
    }


def test_a_run_longer_than_the_limit_gets_its_shortest_easy_day_optional() -> None:
    days = [MONDAY + timedelta(days=i) for i in range(7)]
    week = [_s(d, minutes=60 - 5 * i) for i, d in enumerate(days)]
    week[3] = _s(days[3], role="key1", minutes=30)  # a key session never goes optional
    out, run, problems = plan_builder._optional_streak(MONDAY, week, 0, 5, set())
    optional = [s for s in out if s.get("optional")]
    assert len(optional) == 1
    assert optional[0]["date"] in {d.isoformat() for d in days}
    assert "Optioneel" in optional[0]["description"]
    assert [p["kind"] for p in problems] == ["optional"]
    # What is left has no run above the limit, also counting the day marked optional as off.
    assert plan_invariants.endurance_streaks({"weeks": [{"sessions": out}]})
    assert (
        max(n for _d, n in plan_invariants.endurance_streaks({"weeks": [{"sessions": out}]})) <= 5
    )
    assert run <= 5


def test_a_fixed_moment_and_a_race_day_are_never_made_optional() -> None:
    days = [MONDAY + timedelta(days=i) for i in range(7)]
    week = [_s(d, role="easy", fixed=True) for d in days[:4]] + [_s(d) for d in days[4:]]
    out, _run, problems = plan_builder._optional_streak(MONDAY, week, 0, 5, {days[6]})
    assert not any(s.get("fixed") and s.get("optional") for s in out)
    assert all(p["kind"] in ("optional", "streak") for p in problems)


def test_the_run_carries_over_the_week_edge() -> None:
    days = [MONDAY + timedelta(days=i) for i in range(7)]
    week = [_s(d) for d in days[:3]]
    out, run, _p = plan_builder._optional_streak(MONDAY, week, 5, 7, set())
    assert any(s.get("optional") for s in out)  # 5 days before, 3 now: one is off
    assert run <= 7


def test_the_check_reads_stored_and_built_plans(runtime) -> None:
    from test_plan_methods import TODAY, _settings, _workout_kb

    _workout_kb(runtime)
    knowledge.upsert_article(
        runtime.engine,
        slug="season-method",
        title="Seizoensmethode",
        topic="season-method",
        body_md="```toml\n[rest]\nmax_streak_days = 7\n```\n",
        author="athlete",
        status="active",
    )
    _settings(runtime, sport="triathlon", distance="full", hours_min=12, hours_max=16)
    season = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    limit = season_method.number(season_method.load(runtime.engine), "rest", "max_streak_days")
    assert limit == 7
    runs = plan_invariants.endurance_streaks(season)
    assert max(n for _d, n in runs) <= limit or any(
        c["kind"] == "streak" for w in season["weeks"] for c in w["checks"]
    )
    assert "rest.streak" in plan_checks.NEEDS


def test_a_longer_run_is_a_finding() -> None:
    days = [MONDAY + timedelta(days=i) for i in range(9)]
    season = {"weeks": [{"sessions": [_s(d) for d in days]}]}
    case = SimpleNamespace(id="x")
    found = plan_invariants._rest_streak(None, case, season, None, {"rest": {"max_streak_days": 7}})
    assert [f.invariant for f in found] == ["rest.streak"] and "9 days" in found[0].seen
    optional = {
        "weeks": [
            {"sessions": [_s(d, optional=True) if i == 4 else _s(d) for i, d in enumerate(days)]}
        ]
    }
    assert (
        plan_invariants._rest_streak(None, case, optional, None, {"rest": {"max_streak_days": 7}})
        == []
    )


def test_a_race_day_counts_in_the_run_of_days() -> None:
    kb = {"rest": {"max_streak_days": 7}}
    days = [MONDAY + timedelta(days=i) for i in range(9)]
    sessions = [_s(d) for i, d in enumerate(days) if i != 4]
    week = {"sessions": sessions, "races": [{"date": days[4].isoformat(), "priority": "C"}]}
    found = plan_invariants._rest_streak(None, SimpleNamespace(id="x"), {"weeks": [week]}, None, kb)
    assert len(found) == 1 and "9 days" in found[0].seen
    main = {"weeks": [{"sessions": sessions, "races": []}], "race_date": days[4].isoformat()}
    assert plan_invariants.endurance_streaks(main) == [(MONDAY, 9)]
