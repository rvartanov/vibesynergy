"""Training for a B or C race in another sport in a season from a plan template.

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from test_template_life import NOW, switch_on
from test_template_races import DAYS, PAIRS, RUNNERS, _left_out, _tools, _who
from test_template_season import (
    HALF,
    MONDAY,
    TODAY,
    _answer,
    _apply,
    _plan,
    _rows,
    _settings,
    _trained,
)
from tests_helpers import add_race

from vibesynergy.query import plan_builder, plan_templates, template_season
from vibesynergy.query.template_events import Events
from vibesynergy.store.schema import plan_target

RUNS = [p for p in PAIRS if p[0] != "friel"]
SWIM = {"sport": "swim", "distance_m": 1500}
TOUR = {"sport": "ride", "distance_m": 100 * 1000}
KEYS = ("key1", "key2", "test")


def _season(method: str, goal: str, who: Any, weeks: int) -> dict[str, Any]:
    kb, base = _tools()
    size = plan_templates.size_for(kb, goal, who)
    return plan_templates.season(kb, base, method, goal, size, weeks=weeks, start=who)


@pytest.mark.parametrize(("method", "goal"), RUNS, ids=["-".join(p) for p in RUNS])
def test_lending_to_a_block_leaves_no_fault_and_takes_easy_running_only(method, goal):
    kb, base = _tools()
    turn = itertools.cycle((8, 12, 20, 30))
    lighter = 0
    for runner, days in itertools.product(RUNNERS, DAYS):
        weeks, who = next(turn), _who(goal, runner, days)
        plain = _season(method, goal, who, weeks)
        cards = plan_templates.card(kb, base, plain)
        lent = tuple((r["to_race"], 0.6 * r["minutes"]) for r in cards if r["to_race"] >= 4)
        season = _season(method, goal, replace(who, events=Events(lent=lent)), weeks)
        assert plan_templates.faults(kb, base, season) == [], (runner, days, weeks)
        first, was = season["weeks"][0]["sessions"], plain["weeks"][0]["sessions"]
        hard = ("key", "test", "long")
        assert Counter(s["role"] for s in first if s["role"] in hard) == Counter(
            s["role"] for s in was if s["role"] in hard
        )
        now = plan_templates.card(kb, base, season)
        lighter += sum(r["minutes"] for r in now) < sum(r["minutes"] for r in cards)
    assert lighter > len(RUNNERS) * len(DAYS) / 2


# --- a plan of the athlete -----------------------------------------------------------------------


@pytest.fixture
def on(monkeypatch, runtime):
    switch_on(monkeypatch, runtime)


def _days(week: dict[str, Any], block: bool) -> list[str]:
    return [s["date"] for s in week["sessions"] if bool(s.get("block")) == block]


def test_a_c_race_in_another_sport_has_its_training_until_that_race(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    side = race - timedelta(weeks=8)
    add_race(runtime.engine, "Made-up Swim", side, "C", **SWIM)
    season = _answer(runtime).season
    with_one = 0
    for week in season["weeks"]:
        swims = _days(week, True)
        with_one += bool(swims)
        assert len(swims) <= 1 and all(date.fromisoformat(d) < side for d in swims)
        heavy = {s["date"] for s in week["sessions"] if s.get("role") in ("long", "key1", "test")}
        assert not heavy & set(swims)
        assert len({s["date"] for s in week["sessions"]}) < 7
    assert with_one >= 8  # the recovery weeks have no room for it
    assert [b["sport"] for b in season["blocks"]] == ["swim"]
    assert "block_plan" in {n["kind"] for n in season["notes"]}
    _apply(runtime)
    assert "Swim" in {r["sport"] for r in _rows(runtime)}
    before = _plan(runtime)
    assert _apply(runtime, whole=True)["revision"] is None and _plan(runtime) == before


def test_a_block_switched_off_is_not_made(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF, block_sports={"swim": False, "ride": False})
    add_race(runtime.engine, "Made-up Swim", race - timedelta(weeks=8), "C", **SWIM)
    season = _answer(runtime).season
    assert not season["blocks"] and not any(_days(w, True) for w in season["weeks"])


def _asked(season: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [(b["sport"], b["needed_ratio"], b["borrowed_hours"]) for b in season["blocks"]]


@pytest.mark.parametrize(("priority", "side"), [("B", TOUR), ("C", SWIM)], ids=["ride", "swim"])
def test_a_block_has_its_share_of_the_hours_the_week_calculation_has(runtime, on, priority, side):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    add_race(runtime.engine, "Made-up Race", race - timedelta(weeks=6), priority, **side)
    season = _answer(runtime).season
    old = plan_builder.draft(runtime.engine, runtime.settings.data_dir, TODAY)
    assert _asked(season) == _asked(old)
    short = season["blocks"][0]["needed_ratio"] > 1
    assert short == (priority == "B")
    assert short == ("block" in {n["kind"] for n in season["notes"]})


def test_a_block_in_the_way_of_the_goal_is_left_out_and_the_race_stays(runtime, on):
    race = _settings(runtime, **{**HALF, "weeks": 15})
    add_race(runtime.engine, "Made-up Tour", race - timedelta(weeks=4), "B", **TOUR)
    season = _left_out(runtime, template_season.RACE_BLOCKS, longest=40, week=90)
    assert not season["blocks"] and not any(_days(w, True) for w in season["weeks"])
    assert any(r["title"] == "Made-up Tour" for w in season["weeks"] for r in w["races"])


def test_the_hours_of_a_block_stay_those_of_the_start_of_the_season(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    add_race(runtime.engine, "Made-up Tour", race - timedelta(weeks=6), "B", **TOUR)
    _apply(runtime)
    begin = template_season.stored(runtime.engine, "season")[template_season.BEGIN]
    assert begin["first_hours"] > 0
    asked = _asked(_answer(runtime, NOW).season)
    _trained(runtime, (0, 90), (4, 90))  # recordings of the weeks before, added later
    assert _asked(_answer(runtime, NOW).season) == asked


def test_such_a_race_under_way_gets_what_fits_and_says_so(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    _apply(runtime)
    add_race(runtime.engine, "Made-up Tour", race - timedelta(weeks=6), "B", **TOUR)
    season = _answer(runtime, NOW).season
    (block,) = season["blocks"]
    assert block["needed_ratio"] > 1 and any(_days(w, True) for w in season["weeks"])
    assert "block" in {n["kind"] for n in season["notes"]}


def test_a_week_with_a_block_has_hours_and_a_target_for_that_sport(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    add_race(runtime.engine, "Made-up Tour", race - timedelta(weeks=6), "B", **TOUR)
    weeks = _answer(runtime).season["weeks"]
    asked = []
    for week in weeks:
        rides = sum(s["minutes"] for s in week["sessions"] if s["sport"] == "ride")
        assert week["sports"].get("ride", 0) == pytest.approx(rides / 60, abs=0.01)
        if rides:
            asked.append(week["sports"]["ride"] * 3600)
    assert asked
    _apply(runtime)
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(plan_target).where(plan_target.c.sport == "ride")).mappings()
        found = [r["time_s"] for r in rows if r["time_s"]]
    assert sorted(found) == pytest.approx(sorted(asked), abs=1)


def test_a_block_has_no_swim_on_a_day_without_a_pool(runtime, on):
    _trained(runtime)
    first, last = MONDAY + timedelta(weeks=9), MONDAY + timedelta(weeks=9, days=6)
    away = [{"item": "pool", "from": first.isoformat(), "to": last.isoformat()}]
    race = _settings(runtime, **HALF, equipment={"away": away})
    add_race(runtime.engine, "Made-up Swim", race - timedelta(weeks=6), "C", **SWIM)
    weeks = _answer(runtime).season["weeks"]
    week = weeks[9]
    assert [s["sport"] for s in week["left_out"]] == ["swim"] and not _days(week, True)
    assert week["sports"].get("swim", 0) == 0
    assert week["hours"] <= sum(s["minutes"] for s in week["sessions"]) / 60 + 0.01
    assert _days(weeks[8], True) and not weeks[8]["left_out"]


TRIAL = {"sport": "ride", "distance": "time_trial", "method": "coggan", "hours_max": 12}


@pytest.mark.parametrize("hours", [(4, 7), (7, 12)])
def test_the_hard_session_of_a_block_keeps_its_distance_from_every_key_session(runtime, on, hours):
    """Also from one whose load is called moderate (tempo), and over the end of the week."""
    more = {"preferences": {"long_ride_days": [5]}, "rhythm": "2:1"}
    low, high = hours
    race = _settings(runtime, 20, **{**TRIAL, **more, "hours_min": low, "hours_max": high})
    side = race - timedelta(weeks=8)
    add_race(runtime.engine, "Made-up Run", side, "B", sport="run", distance_m=21097)
    season = _answer(runtime).season
    weeks, hard_ones = season["weeks"], 0
    key = [s["date"] for w in weeks for s in w["sessions"] if s.get("role") in KEYS]
    for s in (s for w in weeks for s in w["sessions"] if s.get("block")):
        if s["load"] == "hard":
            hard_ones += 1
            own = date.fromisoformat(s["date"])
            near = [d for d in key if abs((date.fromisoformat(d) - own).days) < 2]
            assert not near, (s["date"], s["name"], near)
    assert hard_ones  # the race still gets its own hard work
