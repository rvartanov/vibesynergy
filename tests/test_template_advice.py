"""Advice with a refused season (#1182): whatever is offered is followed here, and then there is
a plan. Never a second refusal.

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
from datetime import date, timedelta
from typing import Any

import pytest
from test_template_events import _club, _event
from test_template_life import switch_on
from test_template_season import HALF, MONDAY, OLYMPIC, TODAY, _answer, _choose, _settings
from tests_helpers import add_race

from vibesynergy.query import plan_builder, plan_templates, plan_texts, template_season
from vibesynergy.query.template_season import (
    CALM_START,
    EVENTS,
    FIXED_MOMENTS,
    HOURS,
    LEAVABLE,
    NOT_ENOUGH,
    RACE_BETWEEN,
)

WEEKLY, FIT = (60, 150, 15), (75, 160, 0)
MARATHON = {**HALF, "distance": "marathon", "hours_max": 12}
ALL_DAYS = {"training_days": list(range(7))}


@pytest.fixture
def on(monkeypatch, runtime):
    switch_on(monkeypatch, runtime)


def _refused(rt) -> dict[str, Any]:
    with pytest.raises(plan_builder.Stays) as stays:
        _answer(rt)
    return stays.value.flag


def _advice(flag: dict[str, Any], days: list[int]) -> dict[str, dict[str, Any]]:
    """The settings that follow from each thing that is offered."""

    def on_day(day: str) -> dict[str, Any]:
        return {"goal": {"new": {"name": "Made-up Race", "date": day}}}

    shown, helps = template_season.blocked(flag, "en"), flag.get("helps") or {}
    out: dict[str, dict[str, Any]] = {}
    if shown and shown["leave_out"]:
        out["leave"] = {"leave_out": shown["leave_out"]}
    if helps.get("days"):
        for free in {*range(7)} - {*days}:  # only how many is said: any day will do
            out[f"day {free}"] = {"training_days": sorted([*days, free])}
    if helps.get("from"):
        out["from"] = on_day(helps["from"])
    if helps.get("goal"):
        out["shorter"] = {"distance": helps["goal"]}
    for more in filter(None, (flag.get("more"), helps.get("more"))):
        give = on_day(more["from"]) if more.get("from") else {}
        if more.get("hours"):
            give["hours_max"] = more["hours"]
        added = itertools.combinations(
            {*range(7)} - {*days}, more.get("days", len(days)) - len(days)
        )
        for x in added:
            out[f"more {x}"] = {**give, **({"training_days": sorted([*days, *x])} if x else {})}
    return out


@pytest.mark.parametrize(
    ("chosen", "run", "clubs", "away", "races", "reasons"),
    [
        pytest.param(
            {**HALF, "training_days": [0, 1, 2, 6]},
            WEEKLY,
            [(0, "run", 45, "hard"), (3, "run", 120, "hard")],
            None,
            [
                (19, "C", "run", 100),
                (17, "B", "ride", 100),
                (16, "B", "run", 30),
                (15, "B", "run", 21.1),
                (10, "B", "run", 10),
                (9, "C", "ride", 30),
                (8, "C", "ride", 10),
            ],
            {RACE_BETWEEN, FIXED_MOMENTS},
            id="races-and-clubs",
        ),
        pytest.param(
            {**MARATHON, "weeks": 24, **ALL_DAYS},
            (100, 350, 25),
            [(0, "run", 60, "hard")],
            (3, 21),
            [(4, "A", "run", 21.1)],
            {RACE_BETWEEN, EVENTS},
            id="main-race-and-holiday",
        ),
        pytest.param(
            {**OLYMPIC, "weeks": 12, "hours_max": 16, "training_days": [1, 2, 4, 5, 6]},
            FIT,
            [(3, "run", 60, "moderate"), (1, "run", 60, "hard")],
            (8, 14),
            [(6, "B", "ride", 100), (7, "B", "run", 21.1), (5, "A", "run", 21.1)],
            {RACE_BETWEEN, FIXED_MOMENTS},
            id="triathlon",
        ),
        pytest.param(
            {**HALF, "weeks": 12, "calm_start": True, **ALL_DAYS},
            (0, 0, 0),
            [],
            None,
            [],
            {CALM_START, NOT_ENOUGH},
            id="calm-start-and-too-little-time",
        ),
        pytest.param(
            {**MARATHON, "weeks": 18, "hours_max": 4, **ALL_DAYS},
            (120, 420, 40),
            [],
            None,
            [(4, "A", "run", 21.1)],
            {RACE_BETWEEN, HOURS},
            id="main-race-and-few-hours",
        ),
        pytest.param(
            {**HALF, "weeks": 12, **ALL_DAYS},
            WEEKLY,
            [],
            None,
            [
                (10, "B", "swim", 1.5),
                (9, "B", "triathlon", 51.5),
                (8, "B", "ride", 100),
                (6, "B", "run", 42.2),
                (5, "B", "duathlon", 25),
                (4, "B", "trail", 30),
            ],
            {RACE_BETWEEN},
            id="races-of-every-sport-make-the-template-unsound",
        ),
        pytest.param(
            {**OLYMPIC, "weeks": 12, "hours_max": 8, "training_days": [0, 1, 2, 3, 4, 5]}
            | {"rhythm": "2:1"},
            FIT,
            [],
            None,
            [
                *((weeks, "B", "ride", 100) for weeks in (10, 9, 8, 7)),
                (5, "B", "run", 42.2),
                (3, "B", "triathlon", 51.5),
            ],
            {RACE_BETWEEN},
            id="races-make-the-triathlon-template-unsound",
        ),
        pytest.param(
            {**HALF, "weeks": 18, "hours_max": 12, "training_days": [1, 3, 6]},
            WEEKLY,
            [(3, "run", 75, "easy")],
            (8, 7),
            [],
            {FIXED_MOMENTS},
            id="club-and-one-day-more",
        ),
        pytest.param(
            {**HALF, "hours_max": 4, "training_days": [0, 5, 6]},
            (100, 350, 25),
            [(4, "run", 60, "moderate")],
            (6, 21),
            [],
            {EVENTS, HOURS},
            id="holiday-and-few-hours",
        ),
    ],
)
def test_all_that_is_in_the_way_is_named_and_every_advice_gives_a_plan(
    runtime, on, chosen, run, clubs, away, races, reasons
):
    race = _settings(runtime, **chosen)
    longest, week, quality = run
    fields = {"longest": longest, "week": week, "quality": quality}
    said: dict[str, Any] = {"day": TODAY.isoformat(), "run": fields}
    if chosen.get("sport") == "triathlon":
        said |= {"ride": {**fields, "longest": 2 * longest}}
        said |= {"swim": {"longest": 60, "week": week // 2, "quality": 0}}
    _choose(runtime, starting_point=said)
    for day, sport, minutes, load in clubs:
        _club(runtime, MONDAY + timedelta(days=day), sport, minutes, load=load)
    if away:
        first = race - timedelta(weeks=away[0], days=6)
        last = first + timedelta(days=away[1] - 1)
        _event(runtime, "unavailable", first, end_date=last.isoformat())
    for n, (weeks, priority, sport, km) in enumerate(races):
        day = race - timedelta(weeks=weeks)
        add_race(runtime.engine, f"Made-up {n}", day, priority, sport=sport, distance_m=1000 * km)
    flag = _refused(runtime)
    assert set(flag["reasons"]) == reasons
    text = plan_texts.build(flag, "en")
    named = flag.get("events") or ()  # an event is called by its name
    assert all(plan_texts.unfit([code], "en", events=named) in text for code in reasons)
    assert bool(named) == (EVENTS in reasons)
    before = plan_builder.chosen_settings(runtime.settings.data_dir)
    advice = _advice(flag, chosen["training_days"])
    # Leaving it out is offered when that is enough, and then it takes out all of it.
    assert ("leave" in advice) == (reasons <= {*LEAVABLE})
    if "leave" in advice:
        assert set(advice["leave"]["leave_out"]["what"]) == reasons
    else:
        assert "eave that out" not in text and "leaving it out" not in text
    for name, settings in advice.items():
        _choose(runtime, **settings)
        assert _answer(runtime).season is not None, name
        _choose(runtime, **{key: before.get(key) for key in settings})


def test_a_later_race_counts_the_races_that_come_before_it_then(runtime, on):
    """Another race after this one is before it once it is later: that is tried as well."""
    race = _settings(runtime, **{**HALF, "weeks": 9, **ALL_DAYS})
    said = {"longest": 30, "week": 90, "quality": 0}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": said})
    plain = _refused(runtime)["helps"]["from"]
    between = race + (date.fromisoformat(plain) - race) // 14 * 7  # a main race on the way
    add_race(runtime.engine, "Made-up Later", between, "A", sport="run", distance_m=10000.0)
    flag = _refused(runtime)
    advice = _advice(flag, ALL_DAYS["training_days"])
    before = plan_builder.chosen_settings(runtime.settings.data_dir)
    for name, settings in advice.items():
        _choose(runtime, **settings)
        assert _answer(runtime).season is not None, name
        _choose(runtime, **{key: before.get(key) for key in settings})


def test_when_one_day_more_helps_on_some_days_only_the_number_that_always_helps_is_said(
    runtime, on
):
    """Four days help here only when the fourth is not the day of the club: never "too far"."""
    days = [2, 4, 5]
    race = _settings(
        runtime,
        **{**MARATHON, "weeks": 18, "hours_max": 4, "training_days": days, "taper_weeks": 3},
    )
    said = {"longest": 75, "week": 160, "quality": 0}
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": said})
    _club(runtime, MONDAY + timedelta(days=3), "run", 120, load="hard")
    _club(runtime, MONDAY + timedelta(days=5), "run", 120, load="moderate")
    first = race - timedelta(weeks=2, days=6)
    _event(runtime, "unavailable", first, end_date=(first + timedelta(days=9)).isoformat())
    for n, (weeks, priority, km) in enumerate(
        ((17, "B", 30), (13, "C", 100), (6, "B", 30), (5, "C", 21.1), (-7, "B", 21.1))
    ):
        day = race - timedelta(weeks=weeks)
        add_race(runtime.engine, f"Made-up {n}", day, priority, sport="run", distance_m=1000 * km)
    flag = _refused(runtime)
    assert "too_far" not in flag["helps"] and flag["helps"]["more"]["days"] > 4
    before = plan_builder.chosen_settings(runtime.settings.data_dir)
    for name, settings in _advice(flag, days).items():
        _choose(runtime, **settings)
        assert _answer(runtime).season is not None, name
        _choose(runtime, **{key: before.get(key) for key in settings})


@pytest.mark.parametrize("later", [True, False], ids=["a-later-race-works", "nothing-works"])
def test_a_season_that_does_not_build_up_says_so_and_what_works(runtime, on, monkeypatch, later):
    """Never an empty refusal, and never the fault itself."""
    _settings(runtime, **{**HALF, **ALL_DAYS})
    said = dict(zip(("longest", "week", "quality"), WEEKLY, strict=True))
    _choose(runtime, starting_point={"day": TODAY.isoformat(), "run": said})
    real = plan_templates.faults

    def faults(kb, base, season):
        sound = later and len(season["weeks"]) > HALF["weeks"]
        return real(kb, base, season) if sound else ["made-up inner fault"]

    monkeypatch.setattr(plan_templates, "faults", faults)
    flag = _refused(runtime)
    for text in (
        plan_texts.build(flag, "en"),
        *template_season.blocked(flag, "en")["what"],
    ):
        assert "leave no season that builds up well to your goal" in text
        assert "fault" not in text and "eave that out" not in text
        assert ("What does work: this distance from" in text) == later
        assert ("we found no change that solves it" in text) == (not later)
    advice = _advice(flag, ALL_DAYS["training_days"])
    assert set(advice) == ({"from"} if later else set())
    for settings in advice.values():
        _choose(runtime, **settings)
        assert _answer(runtime).season is not None
