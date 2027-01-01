"""The athlete's other races in a season from a plan template: what a B and a C race do to the
weeks around them, for every goal and method.

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
import random
from dataclasses import replace
from datetime import date, timedelta
from functools import cache
from typing import Any

import pytest
import template_replay as replay
from sqlalchemy import delete
from test_template_life import LIGHT, NOW, _made
from test_template_season import (
    HALF,
    RUN_10K,
    TODAY,
    _answer,
    _apply,
    _choose,
    _notes,
    _plan,
    _rows,
    _settings,
    _trained,
)
from tests_helpers import add_race

from vibesynergy.query import (
    kb_seeds,
    plan_builder,
    plan_templates,
    season_method,
    template_races,
    template_season,
    triathlon_templates,
    workout_method,
)
from vibesynergy.query.plan_templates import Start
from vibesynergy.query.triathlon_templates import Athlete
from vibesynergy.store.schema import calendar_item

GOAL = date(2027, 6, 20)  # a Sunday
RUNNERS = {
    "never ran": (0, 0, 0),
    "runs weekly": (45, 150, 0),
    "trains": (70, 240, 20),
    "experienced": (150, 550, 40),
}
DAYS = {
    3: ("tue", "thu", "sun"),
    5: ("tue", "wed", "fri", "sat", "sun"),
    7: plan_templates.DAYS,
}
RACES = (("run", 5), ("run", 10), ("run", 21.1), ("run", 42.2), ("ride", 40), ("ride", 120))
MULTI = (*RACES, ("triathlon", 25.7), ("triathlon", 51.5), ("swim", 2))


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


@cache
def _season_method():
    text = next(s.body_md for s in kb_seeds.load() if s.slug == season_method.SLUG)
    return season_method.parse(text)


def _races(*found: tuple[int, str, str, float]) -> tuple[template_races.Race, ...]:
    """Races as (days before the goal, priority, sport, km)."""
    rows = [
        {
            "date": GOAL - timedelta(days=days),
            "priority": priority,
            "sport": sport,
            "extra": {"distance": 1000 * km},
        }
        for days, priority, sport, km in found
    ]
    lacking: set[str] = set()
    out = template_races.races(_season_method(), rows, GOAL, 2, lacking)
    assert not lacking  # the knowledge base has every rule and length
    return out


def _who(goal: str, runner: str, days: int, found: Any = ()) -> Any:
    longest, week, quality = RUNNERS[runner]
    if _tools()[0]["goals"][goal]["sport"] == "run":
        return Start(longest, week, quality, days=DAYS[days], races=found)
    sports = {
        "swim": Start(longest / 2, week / 3, 0),
        "ride": Start(1.6 * longest, 1.4 * week, quality),
        "run": Start(0.7 * longest, 0.6 * week, quality),
    }
    return Athlete(sports=sports, days=DAYS[days], races=found)


def _laid(method: str, goal: str, runner: str, days: int, weeks: int, *found: Any):
    """(the module, the season) for this athlete with these races."""
    kb, base = _tools()
    who = _who(goal, runner, days, _races(*found))
    three = isinstance(who, Athlete)
    module: Any = triathlon_templates if three else plan_templates
    size = module.size_for(kb, goal, who)
    more = {"athlete" if three else "start": who}
    return module, module.season(kb, base, method, goal, size, weeks=weeks, **more)


def _at(season: dict[str, Any], left: int) -> dict[str, Any]:
    return next(w for w in season["weeks"] if w["to_race"] == left)


def _roles(week: dict[str, Any], *roles: str) -> list[str]:
    return [s["day"] for s in week["sessions"] if s["role"] in roles]


def _minutes(module: Any, season: dict[str, Any]) -> dict[int, float]:
    return {r["to_race"]: r["minutes"] for r in module.card(*_tools(), season)}


def test_a_b_race_has_an_easier_week_before_it_and_recovery_after_it():
    who = ("pyramidal", "half", "trains", 5, 20)
    module, plain = _laid(*who)
    _, season = _laid(*who, (42, "B", "run", 10))  # a Sunday, six weeks before
    week, after = _at(season, 6), _at(season, 5)
    assert _roles(_at(plain, 6), "long") == ["sun"] and len(_roles(_at(plain, 6), "key")) == 2
    # One sharp session early in the week, easy days before the race, and the race for the long.
    assert _roles(week, "key") == ["tue"] and not _roles(week, "long")
    assert "sun" not in {s["day"] for s in week["sessions"]}
    was, now = _minutes(module, plain), _minutes(module, season)
    assert now[6] <= 0.8 * was[6]
    assert [s["role"] for s in week["gave"]] == ["long"]
    # Two days without hard work or strength; the key session of the week after waits a day.
    assert _roles(_at(plain, 5), "key", "strength") == ["tue", "tue"]
    assert _roles(after, "key", "strength") == ["wed", "wed"]
    assert _roles(after, "long") == ["sun"] and now[5] == was[5]
    # Nothing before the race week changes, and the season ends the same.
    for left in (19, 12, 7, 2, 1, 0):
        assert _at(season, left)["sessions"] == _at(plain, left)["sessions"]


def test_a_c_race_is_the_key_session_of_its_week():
    who = ("pyramidal", "half", "trains", 4, 20)
    days = {**DAYS, 4: ("tue", "thu", "sat", "sun")}
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(DAYS, 4, days[4])
        _, plain = _laid(*who)
        _, season = _laid(*who, (42, "C", "run", 10))
    week = _at(season, 6)
    assert _roles(_at(plain, 6), "key") == ["tue"] and not _roles(week, "key")
    # The long run keeps its length and takes a free day, two days or more before the race.
    long = [s for s in week["sessions"] if s["role"] == "long"]
    assert [s["day"] for s in long] == ["thu"]
    was = next(s for s in _at(plain, 6)["sessions"] if s["role"] == "long")
    assert long[0]["params"] == was["params"]
    # The key session it stood in for comes the week after: no step of the ladder is lost.
    missed = next(s["params"] for s in _at(plain, 6)["sessions"] if s["role"] == "key")
    then = next(s["params"] for s in _at(season, 5)["sessions"] if s["role"] == "key")
    assert then["work_min"] == missed["work_min"]


def test_a_race_of_another_sport_takes_its_day_and_leaves_the_key_session():
    who = ("pyramidal", "half", "trains", 5, 20)
    week = _at(_laid(*who, (42, "C", "ride", 40))[1], 6)
    assert _roles(week, "key") and "sun" not in {s["day"] for s in week["sessions"]}
    # In a triathlon plan it is the hard session of its own sport.
    who = ("friel", "half_tri", "experienced", 7, 20)
    plain, season = _laid(*who)[1], _laid(*who, (42, "C", "ride", 40))[1]
    keys = [
        {s["sport"] for s in _at(x, 6)["sessions"] if s["role"] == "key"} for x in (plain, season)
    ]
    assert keys == [{"ride"}, set()]


def test_after_a_long_race_comes_a_recovery_week_and_the_rhythm_starts_again():
    who = ("pyramidal", "marathon", "experienced", 5, 30)
    module, plain = _laid(*who)
    _, season = _laid(*who, (98, "B", "run", 42.2))  # fourteen weeks before
    kinds = {w["to_race"]: w["kind"] for w in season["weeks"]}
    assert [_at(plain, n)["kind"] for n in (13, 12)] == ["load", "recovery"]
    assert [kinds[n] for n in (13, 12, 11, 10, 9)] == ["recovery", *["load"] * 3, "recovery"]
    longs = {r["to_race"]: r["long"] for r in module.card(*_tools(), season)}
    assert 0 < longs[13] <= 0.5 * max(v for n, v in longs.items() if n > 13) + 5
    # Seven days without anything hard after a race of more than four hours.
    assert not _roles(_at(season, 13), "key", "test", "strength")


@pytest.mark.parametrize("days", [7, 14, 21])
@pytest.mark.parametrize("priority", ["B", "C"])
@pytest.mark.parametrize("goal", ["10k", "marathon"])
def test_a_race_in_the_last_three_weeks(goal, priority, days):
    who = ("pyramidal", goal, "experienced", 5, 16)
    module, season = _laid(*who, (days, priority, "run", 10))
    assert module.faults(*_tools(), season) == []
    assert _roles(_at(season, 0), "key")  # race pace in the last week stays
    assert module.outlook(*_tools(), season)["state"] != "not_enough"


def _pairs() -> list[tuple[str, str]]:
    kb = _tools()[0]
    return [
        (m, g)
        for g, x in kb["goals"].items()
        for m in kb["methods"]
        if template_season.has_template(kb, g, m) and (x["sport"] != "run" or m != "friel")
    ]


PAIRS = _pairs()


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_races_anywhere_in_any_season_leave_no_fault(method, goal):
    """One to three races of every kind, on any day, for every start and number of days."""
    dice = random.Random(f"{method} {goal}")
    pool = RACES if _tools()[0]["goals"][goal]["sport"] == "run" else MULTI
    states = []
    for runner, days in itertools.product(RUNNERS, DAYS):
        weeks = dice.choice((8, 12, 16, 20, 30))
        found = [
            (dice.randint(4, min(7 * weeks, 140)), dice.choice("BC"), *dice.choice(pool))
            for _ in range(dice.choice((1, 1, 2, 3)))
        ]
        module, season = _laid(method, goal, runner, days, weeks, *found)
        assert module.faults(*_tools(), season) == [], (runner, days, weeks, found)
        states.append(module.outlook(*_tools(), season)["state"])
    assert {"on_course", "tight"} & set(states)


@pytest.mark.parametrize("goal", ["half", "half_tri"])
def test_the_check_sees_what_a_race_does_not_allow(goal):
    """A season laid out without the race has all of it: a session on the race day, hard work
    in the days before it and strength or hard work in the recovery after it."""
    method = "pyramidal" if goal == "half" else "friel"
    module, season = _laid(method, goal, "experienced", 7, 20)
    said = ""
    for days in range(35, 42):
        races = _races((days, "B", "run", 21.1))
        blind = {**season, "start": replace(season["start"], races=races)}
        found = module.faults(*_tools(), blind)
        assert found, days
        said += " ".join(found)
    for role, why in (("key", "a race"), ("strength", "a race"), ("long", "a race day")):
        assert f"a {role} on " in said and why in said


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("goal", ["half", "olympic_tri"])
def test_an_irregular_athlete_with_races_never_gets_a_jump(goal, seed):
    """Looked at again every week, with some sessions done and others not."""
    names = ("pyramidal" if goal == "half" else "friel", goal, "small")
    who = _who(goal, "trains", 5, _races((70, "C", "run", 10), (36, "B", "run", 10)))
    player = replay.Replay(*_tools(), names)
    for week in player.run(14, who, replay.now_and_then(seed, (0.5, 0.7, 0.9)[seed])):
        assert week.faults == [], week.left


@pytest.mark.parametrize("goal", ["half", "olympic_tri"])
def test_a_little_around_a_race_is_never_worse_than_nothing(goal):
    names = ("pyramidal" if goal == "half" else "friel", goal, "small")
    who = _who(goal, "trains", 5, _races((36, "B", "run", 10)))
    player = replay.Replay(*_tools(), names)

    def planned(share: float) -> list[float]:
        found = player.run(12, who, lambda n, left, s: share if left in (5, 6) else 1.0)
        return [w.planned for w in found if w.left < 5]

    nothing, little, half = planned(0.0), planned(0.2), planned(0.5)
    assert little == nothing
    # A round step may go to another week, as it does without a race; never a week's worth.
    assert sum(half) >= sum(little) - 1e-6
    assert all(b >= a - 5 - 1e-6 for a, b in zip(little, half, strict=True))


# --- a plan of the athlete with other races ---------------------------------------------------


@pytest.fixture
def on(monkeypatch, runtime):
    monkeypatch.setenv(template_season.ENV, "1")
    kb_seeds.sync(runtime.engine, create_only=True)


def _days(rows: list[dict[str, Any]], day: date) -> list[str]:
    return [r["slot"] for r in rows if r["date"] == day]


@pytest.mark.parametrize(("priority", "km"), [("B", 10), ("C", 5), (None, 5)])
def test_a_plan_with_another_race_is_made_and_stays(runtime, on, priority, km):
    _trained(runtime)
    race = _settings(runtime, **HALF, **LIGHT)
    day = race - timedelta(weeks=5)
    add_race(runtime.engine, "Made-up Trial", day, priority, sport="run", distance_m=1000.0 * km)
    out = _apply(runtime)
    rows = _rows(runtime)
    assert not _days(rows, day)  # nothing on the race day, no mobility either
    assert template_season.stored(runtime.engine, "season")["kind"] == "template"
    assert [n["why"] for n in _notes(out, "incomplete")] and not _notes(out, "kb_rule_missing")
    before = _plan(runtime)
    assert _apply(runtime, whole=True)["revision"] is None and _plan(runtime) == before


def test_a_race_added_and_taken_out_under_way_changes_only_what_is_around_it(runtime, on):
    race = _settings(runtime, **RUN_10K)
    _apply(runtime)
    before = {r["id"]: r for r in _rows(runtime)}
    day = race - timedelta(weeks=5)
    ident = add_race(runtime.engine, "Made-up Trial", day, "B", sport="run", distance_m=5000.0)
    assert _plan(runtime) and {r["id"]: r for r in _rows(runtime)} == before  # not by itself
    assert _apply(runtime, NOW, whole=True)["revision"]
    now = _rows(runtime)
    assert not _days(now, day)
    monday = day - timedelta(days=day.weekday())
    early = {k: r for k, r in before.items() if r["date"] < monday - timedelta(days=7)}
    assert early.items() <= {r["id"]: r for r in now}.items()
    with runtime.engine.begin() as conn:
        conn.execute(delete(calendar_item).where(calendar_item.c.id == ident))
    _apply(runtime, NOW, whole=True)
    keys = ("date", "slot", "name", "duration_s")
    then, again = ([[r[k] for k in keys] for r in x] for x in (before.values(), _rows(runtime)))
    assert sorted(again) == sorted(then)


def test_races_that_take_the_room_for_the_goal_are_the_reason(runtime, on):
    """There is time enough for the goal: the week calculation builds it, and says why."""
    _trained(runtime)
    race = _settings(runtime, **HALF)
    assert _answer(runtime).season is not None
    for n in range(2, 10):
        day = race - timedelta(weeks=n)
        add_race(runtime.engine, f"Made-up {n}", day, "B", sport="run", distance_m=10000.0)
    assert _answer(runtime).reasons == (template_season.RACE_BETWEEN,)
    season = _left_out(runtime, template_season.RACE_BETWEEN)
    assert not any(n["kind"].startswith("race") for n in season["notes"])


def _left_out(rt, *codes: str, longest: int = 75, week: int = 160) -> dict[str, Any]:
    """The season of an athlete with answers about the start, who leaves out of it what the
    plan form says stands in the way: then there is a plan, and it says so."""
    said = {"longest": longest, "week": week, "quality": 0}
    _choose(rt, starting_point={"day": TODAY.isoformat(), "run": said})
    with pytest.raises(plan_builder.Stays) as stays:
        _answer(rt)
    blocked = template_season.blocked(stays.value.flag, "en")
    assert blocked is not None and blocked["leave_out"]["what"] == sorted(codes)
    _choose(rt, leave_out=blocked["leave_out"])
    season = _answer(rt).season
    (note,) = (n for n in season["notes"] if n["kind"] == "template_unfit")
    assert note["chosen"] and sorted(note["reasons"]) == sorted(codes)
    return season


def test_a_race_after_the_goal_goes_on_as_the_week_calculation_does(runtime, on):
    race = _settings(runtime, **RUN_10K)
    plain = _made(runtime)
    later = race + timedelta(weeks=5)
    add_race(runtime.engine, "Made-up Later", later, "B", sport="run", distance_m=10000.0)
    season = _made(runtime)
    count = len(plain["weeks"])
    assert season["weeks"][:count] == plain["weeks"]
    assert season["end_date"] == later.isoformat() and season["race_date"] == race.isoformat()
    rest = season["weeks"][count:]
    asked = (runtime.engine, runtime.settings.data_dir, TODAY)
    assert rest == plan_builder._season_weeks(*asked)["weeks"][count:] and len(rest) == 5
    _apply(runtime)
    assert max(r["date"] for r in _rows(runtime)) > race
    before = _plan(runtime)
    assert _apply(runtime, whole=True)["revision"] is None and _plan(runtime) == before
