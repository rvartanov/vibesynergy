"""Training for a B or C race in another sport in a season from a plan template.

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from test_template_life import NOW
from test_template_races import DAYS, PAIRS, RUNNERS, _tools, _who
from test_template_season import HALF, _answer, _apply, _plan, _rows, _settings, _trained
from tests_helpers import add_race

from vibesynergy.query import kb_seeds, plan_templates, template_season
from vibesynergy.query.template_events import Events

RUNS = [p for p in PAIRS if p[0] != "friel"]
SWIM = {"sport": "swim", "distance_m": 1500}
TOUR = {"sport": "ride", "distance_m": 100 * 1000}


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
        lent = tuple((r["to_race"], 0.3 * r["minutes"]) for r in cards if r["to_race"] >= 4)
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
    monkeypatch.setenv(template_season.ENV, "1")
    kb_seeds.sync(runtime.engine, create_only=True)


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


def test_a_b_race_that_asks_more_than_the_weeks_can_lend(runtime, on):
    """A new season is built by the week calculation, which has all the athlete's hours."""
    _trained(runtime)
    race = _settings(runtime, **HALF)
    add_race(runtime.engine, "Made-up Tour", race - timedelta(weeks=6), "B", **TOUR)
    assert _answer(runtime).reasons == (template_season.RACE_BLOCKS,)


def test_such_a_race_under_way_gets_what_fits_and_says_so(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    _apply(runtime)
    add_race(runtime.engine, "Made-up Tour", race - timedelta(weeks=6), "B", **TOUR)
    season = _answer(runtime, NOW).season
    (block,) = season["blocks"]
    assert block["needed_ratio"] > 1 and any(_days(w, True) for w in season["weeks"])
    assert "block" in {n["kind"] for n in season["notes"]}
