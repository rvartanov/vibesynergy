"""The athlete's other races in a season from a plan template: what a B and a C race do to the
weeks around them, for every goal and method.

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
import random
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from functools import cache
from typing import Any

import pytest
import template_replay as replay
from sqlalchemy import delete, select, update
from test_template_life import LIGHT, NOW, _made, switch_on
from test_template_season import (
    HALF,
    MONDAY,
    OLYMPIC,
    RUN_10K,
    TODAY,
    _answer,
    _apply,
    _choose,
    _held,
    _notes,
    _plan,
    _rows,
    _settings,
    _swims_rides_and_runs,
    _trained,
)
from tests_helpers import add_race

from vibesynergy.query import (
    kb_seeds,
    plan_builder,
    plan_checks,
    plan_model,
    plan_templates,
    plan_texts,
    season_method,
    template_races,
    template_season,
    triathlon_templates,
    workout_method,
)
from vibesynergy.query.plan_templates import Start
from vibesynergy.query.triathlon_templates import Athlete
from vibesynergy.store.schema import calendar_item, plan_revision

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
# Also on these, in a test of their own.
ON = {**DAYS, 4: ("tue", "thu", "sat", "sun"), 6: plan_templates.DAYS[1:]}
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
    sport = _tools()[0]["goals"][goal]["sport"]
    if sport == "ride":
        longest, week = 1.6 * longest, 1.4 * week
    if sport != "triathlon":
        return Start(longest, week, quality, days=ON[days], races=found)
    sports = {
        "swim": Start(longest / 2, week / 3, 0),
        "ride": Start(1.6 * longest, 1.4 * week, quality),
        "run": Start(0.7 * longest, 0.6 * week, quality),
    }
    return Athlete(sports=sports, days=ON[days], races=found)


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


def _asked(sessions: list[dict[str, Any]]) -> Counter[tuple[str, str]]:
    roles = ("key", "long", "test", "brick", "css")
    return Counter((s["role"], s.get("sport", "")) for s in sessions if s["role"] in roles)


def unnamed(plain: dict[str, Any], season: dict[str, Any]) -> list[Any]:
    """The key, long, test and brick sessions of the season without races, events and moments
    that this one has not and does not name (``gave``): always none. A long race starts the
    rhythm again: what one such week has less, another may have more, but for a test."""
    lost: list[Any] = []
    more = Counter[tuple[str, str]]()
    for was, now in zip(plain["weeks"], season["weeks"], strict=True):
        asked, held = _asked(was["sessions"]), _asked(now["sessions"])
        shifted = was["kind"] != now["kind"]
        gone = asked - held - _asked(now["gave"])
        lost += [(now["to_race"], shifted and s[0] != "test", s) for s in gone.elements()]
        more += held - asked if shifted else Counter()
    out = []
    for week, shifted, s in lost:
        if shifted and more[s]:
            more[s] -= 1
        else:
            out.append((week, s))
    return out


def no_longer(plain: dict[str, Any], season: dict[str, Any], left: int) -> bool:
    """Whether no easy ride or run of a week is longer than the longest without the race."""
    found = []
    for x in (plain, season):
        easy = [s for s in _at(x, left)["sessions"] if s["role"] == "easy"]
        found.append(
            {
                sport: max(s["params"]["minutes"] for s in easy if s.get("sport", "run") == sport)
                for sport in ("ride", "run")
                if any(s.get("sport", "run") == sport for s in easy)
            }
        )
    was, now = found
    return all(now[sport] <= was[sport] for sport in now if sport in was)


def _minutes(module: Any, season: dict[str, Any]) -> dict[int, float]:
    return {r["to_race"]: r["minutes"] for r in module.card(*_tools(), season)}


def test_what_a_shifted_rhythm_costs_is_not_called_recovery():
    """A long race starts the rhythm again: what falls out weeks later is for that."""
    _, season = _laid("pyramidal", "10k", "experienced", 5, 16, (105, "A", "run", 42.2))
    gave = [(w["to_race"], s["role"], s["why"]) for w in season["weeks"] for s in w["gave"]]
    assert gave == [(8, "test", "rhythm"), (2, "key", "rhythm")]
    said = plan_texts.build(
        {"kind": "incomplete", "problem": "dropped", "sport": "run", "role": "test"}
        | {"why": "rhythm", "weeks": ["2027-01-04"]},
        "nl",
    )
    assert "de herstelweken vallen anders na een wedstrijd" in said


def test_the_average_of_a_marathon_counts_its_other_races():
    found = (42, "B", "run", 21.1), (28, "C", "run", 10)
    who = ("pyramidal", "marathon", "experienced", 5, 20)
    module, season = _laid(*who, *found)
    kb, base = _tools()
    near, far = kb["goals"]["marathon"]["average_weeks"]
    rows = [r for r in module.card(kb, base, season) if near <= r["to_race"] <= far]
    held = sum(r["minutes"] for r in rows) / len(rows)
    goal = {**kb["goals"]["marathon"]}
    goal["enough"] = {**goal["enough"], "average": held + 5}
    tight = {**kb, "goals": {**kb["goals"], "marathon": goal}}
    assert "average" not in {r["code"] for r in module.outlook(tight, base, season)["reasons"]}
    goal["enough"]["average"] = held + sum(r.minutes for r in _races(*found)) / len(rows) + 5
    assert "average" in {r["code"] for r in module.outlook(tight, base, season)["reasons"]}


@pytest.mark.parametrize("day", range(7))
def test_no_test_in_the_recovery_week_after_a_long_race(day):
    """Not either when that race is early in its week and the test late in the next."""
    who, seen = ("friel", "half_tri", "experienced", 7, 20), 0
    _, plain = _laid(*who)
    for left in (w["to_race"] for w in plain["weeks"] if _roles(w, "test") and w["to_race"] < 18):
        module, season = _laid(*who, (7 * (left + 1) + 6 - day, "C", "run", 42.2))
        assert module.faults(*_tools(), season) == [] == unnamed(plain, season)
        seen += 1
        assert not _roles(_at(season, left), "test", "key"), left
    assert seen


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
    # The long run and the second key session make way, and are named as long as they were.
    gave = [s for s in _at(plain, 6)["sessions"] if s["role"] == "long" or s["rank"] == 4]
    assert len(gave) == 2
    assert week["gave"] == [{**s, template_races.WHY: "race"} for s in gave]
    # No other run gets longer for it, and the one on the day before the race is short.
    easy = {s["day"]: s["params"]["minutes"] for s in week["sessions"] if s["role"] == "easy"}
    assert no_longer(plain, season, 6) and easy["sat"] == 20 < easy["wed"]
    # Two days without hard work or strength; the key session of the week after waits a day.
    assert _roles(_at(plain, 5), "key", "strength") == ["tue", "tue"]
    assert _roles(after, "key", "strength") == ["wed", "wed"]
    assert _roles(after, "long") == ["sun"] and now[5] == was[5]
    # Nothing before the race week changes, and the season ends the same.
    for left in (19, 12, 7, 2, 1, 0):
        assert _at(season, left)["sessions"] == _at(plain, left)["sessions"]


def test_a_c_race_is_the_key_session_of_its_week():
    who = ("pyramidal", "half", "trains", 4, 20)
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


@pytest.mark.parametrize(("sport", "km"), [("run", 10), ("ride", 120)])
def test_no_long_session_on_the_easy_days_before_a_b_race(sport, km):
    """The athlete's long day is the day before the race: that day has a short easy one at
    most, and the long session is named as gone."""
    kb, base = _tools()
    plain = replace(_who("5k", "runs weekly", 7), long_day="sat")
    size = plan_templates.size_for(kb, "5k", plain)
    was, now = (
        _at(plan_templates.season(kb, base, "pyramidal", "5k", size, weeks=20, start=who), 6)
        for who in (plain, replace(plain, races=_races((42, "B", sport, km))))
    )
    assert _roles(was, "long") == ["sat"] and not _roles(now, "long")
    eve = [s for s in now["sessions"] if s["day"] == "sat"]
    assert all(s["role"] == "easy" and s["params"]["minutes"] <= 20 for s in eve)
    assert "long" in {s["role"] for s in now["gave"]}


def test_no_long_swim_on_the_easy_days_before_a_b_race():
    who = ("friel", "full", "trains", 7, 30)
    plain, season = _laid(*who)[1], _laid(*who, (42, "B", "swim", 3.8))[1]
    days = {"fri", "sat", "sun"}
    assert days & {
        s["day"] for s in _at(plain, 6)["sessions"] if (s["role"], s["sport"]) == ("long", "swim")
    }
    week = _at(season, 6)
    assert not days & {s["day"] for s in week["sessions"] if s["role"] == "long"}
    assert not unnamed(plain, season)


@pytest.mark.parametrize(("sport", "km", "stays"), [("run", 21.1, True), ("swim", 1.9, False)])
def test_the_long_swim_of_a_triathlon_goes_only_for_a_race_with_swimming(
    runtime, on, sport, km, stays
):
    """It is easy, and one of the few without a stop: a run race does not ask it to go. The plan
    check reads the plan the same way."""
    _swims_rides_and_runs(runtime)
    day = _settings(runtime, **OLYMPIC) - timedelta(weeks=5)
    add_race(runtime.engine, "Made-up Race", day, "B", sport=sport, distance_m=1000 * km)
    season = _answer(runtime).season
    around = {(day - timedelta(days=n)).isoformat() for n in (1, 2)}
    held = [s for w in season["weeks"] for s in w["sessions"] if s["date"] in around]
    assert [s["sport"] for s in held if s["role"] == "long"] == (["swim"] if stays else [])
    _apply(runtime)
    found = plan_checks.check(runtime.engine, runtime.settings.data_dir)["findings"]
    assert "race.easy_days" not in {x["id"] for x in found}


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


def test_what_makes_way_in_any_week_is_named():
    """A test in a recovery week, and the race pace two weeks before a marathon."""
    who = ("pyramidal", "half", "trains", 5, 20)
    week = _at(_laid(*who, (28, "C", "run", 5))[1], 4)
    assert week["kind"] == "recovery" and [s["role"] for s in week["gave"]] == ["test"]
    who = ("pyramidal", "marathon", "experienced", 7, 20)
    (gone,) = _at(_laid(*who, (14, "C", "run", 10))[1], 2)["gave"]
    assert (gone["role"], gone["template"]) == ("key", "run_race_blocks")
    # In a triathlon too: the sessions of its sport that the race stands in for.
    who = ("friel", "half_tri", "experienced", 7, 20)
    week = _at(_laid(*who, (42, "C", "ride", 40))[1], 6)
    assert ("key", "ride") in {(s["role"], s["sport"]) for s in week["gave"]}


def test_no_test_and_no_heavy_strength_in_the_week_before_a_b_race():
    who, base = ("pyramidal", "half", "trains", 5, 20), _tools()[1]
    plain = _laid(*who)[1]

    def heavy(season: dict[str, Any], *weeks: int) -> int:
        idents = [s["template"] for n in weeks for s in _at(season, n)["sessions"]]
        return sum((base.values(x) or {}).get("load") == "hard" for x in idents if "str" in x)

    # A race on a Sunday: that whole week has the lighter form of its strength.
    season = _laid(*who, (77, "B", "run", 10))[1]
    assert heavy(plain, 11) and not heavy(season, 11) and heavy(season, 13) == heavy(plain, 13)
    assert _roles(_at(season, 11), "strength")
    # The test of four weeks to go is on a Friday or a Tuesday: a race within a week takes it.
    assert _roles(_at(plain, 4), "test")
    assert _roles(_at(_laid(*who, (23, "B", "run", 5))[1], 4), "test") == ["tue"]
    for days in (28, 33):
        week = _at(_laid(*who, (days, "B", "run", 5))[1], 4)
        assert not _roles(week, "test") and "test" in [s["role"] for s in week["gave"]], days


def test_the_week_of_a_b_race_loses_a_fifth_and_a_c_race_its_own_minutes():
    (b, c) = _races((42, "B", "run", 10), (21, "C", "run", 10))
    week = template_races.week
    assert week((b, c), 6).minutes(300) == pytest.approx(240)
    assert week((b, c), 3).minutes(300) == pytest.approx(300 - c.minutes) and c.minutes > 30


def test_an_a_race_just_before_the_season_asks_for_recovery_first():
    """An easy week without anything fast or any strength, as the week calculation has it."""
    who = ("pyramidal", "10k", "experienced", 5, 16)
    module, plain = _laid(*who)
    behind = _races((112, "A", "run", 42.2))  # the day before the first Monday
    kb, base = _tools()
    start = replace(_who("10k", "experienced", 5), races=behind)
    size = module.size_for(kb, "10k", start)
    season = module.season(kb, base, "pyramidal", "10k", size, weeks=16, start=start)
    assert module.faults(kb, base, season) == [] and unnamed(plain, season) == []
    first, then = season["weeks"][:2]
    assert (first["kind"], then["kind"]) == ("recovery", "load")
    assert {s["template"] for s in first["sessions"]} <= {"run_easy", "run_long"}
    assert _minutes(module, season)[15] < 0.75 * _minutes(module, plain)[15]
    assert _roles(then, "strength")
    athlete = replace(_who("olympic_tri", "trains", 6), races=behind)
    size = triathlon_templates.size_for(kb, "olympic_tri", athlete)
    more = {"weeks": 16, "athlete": athlete}
    season = triathlon_templates.season(kb, base, "friel", "olympic_tri", size, **more)
    roles = {s["role"] for s in season["weeks"][0]["sessions"]}
    assert roles <= {"easy", "long"} and triathlon_templates.faults(kb, base, season) == []


def test_a_run_race_right_after_a_brick_takes_its_run():
    """In the peak week the long run comes before the long ride, and the race after both."""
    who = ("friel", "olympic_tri", "trains", 6, 16)
    _, plain = _laid(*who)
    module, season = _laid(*who, (14, "C", "run", 10))
    week, was = _at(season, 2), _at(plain, 2)
    assert was["kind"] == "peak" and _roles(was, "brick") and not _roles(week, "brick")
    assert "brick" in [s["role"] for s in week["gave"]]
    ride = next(s for s in week["sessions"] if s["role"] == "long" and s["sport"] == "ride")
    assert ride["template"] == "ride_long"  # easy, without the race pace of a brick
    assert module.faults(*_tools(), season) == []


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
    pool = RACES if _tools()[0]["goals"][goal]["sport"] in ("run", "ride") else MULTI
    states = []
    for runner, days in itertools.product(RUNNERS, DAYS):
        weeks = dice.choice((8, 12, 16, 20, 30))
        found = [
            (dice.randint(4, min(7 * weeks, 140)), dice.choice("BC"), *dice.choice(pool))
            for _ in range(dice.choice((1, 1, 2, 3)))
        ]
        module, season = _laid(method, goal, runner, days, weeks, *found)
        assert module.faults(*_tools(), season) == [], (runner, days, weeks, found)
        plain = _laid(method, goal, runner, days, weeks)[1]
        assert unnamed(plain, season) == [], (runner, days, weeks, found)
        raced = {n for r in season["start"].races if (n := -(r.day // 7)) < weeks}
        assert all(no_longer(plain, season, left) for left in raced), (runner, days, weeks, found)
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
    switch_on(monkeypatch, runtime)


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
    (week,) = (w for w in _made(runtime)["weeks"] if w["races"])
    (load,) = week["race_load"]
    assert load["priority"] == (priority or "C") and load["minutes"] > 20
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


def test_a_key_session_comes_on_the_day_of_a_skipped_easy_run(runtime, on):
    """Skipped is the easy run, not what the week after a race brings to that day."""
    race = _settings(runtime, **{**HALF, "training_days": [1, 2, 4, 5, 6]})
    _trained(runtime)
    _apply(runtime)
    day = race - timedelta(weeks=6)
    wednesday = day + timedelta(days=3)
    (easy,) = (r for r in _rows(runtime) if r["date"] == wednesday and r["sport"] == "Run")
    skip = {"reason": "skipped", "author": "portal"}
    plan_model.skip_session(runtime.engine, session_id=easy["id"], **skip)
    _apply(runtime, whole=True)
    assert not _days(_rows(runtime), wednesday)  # the same easy run stays skipped
    add_race(runtime.engine, "Made-up Trial", day, "B", sport="run", distance_m=10000.0)
    _apply(runtime, whole=True)
    (key,) = (r for r in _rows(runtime) if r["date"] == wednesday and r["sport"] == "Run")
    assert key["workout"]["template"]["measured"]["role"] == "key"
    before = _plan(runtime)
    assert _apply(runtime, whole=True)["revision"] is None and _plan(runtime) == before


def test_what_makes_way_is_named_under_way_too(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    day = race - timedelta(weeks=5)
    add_race(runtime.engine, "Made-up Trial", day, "B", sport="run", distance_m=10000.0)
    _apply(runtime)
    for today in (TODAY, NOW):
        (week,) = (w for w in _answer(runtime, today).season["weeks"] if w["races"])
        assert "long" in {c["role"] for c in week["checks"]}, today


def test_an_a_race_behind_the_athlete_is_read(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    plain = _made(runtime)
    last = MONDAY - timedelta(days=1)
    add_race(runtime.engine, "Made-up Big", last, "A", sport="run", distance_m=42195.0)
    season = _made(runtime)
    first = season["weeks"][0]
    assert first["kind"] == "recovery" and first["hours"] < plain["weeks"][0]["hours"]
    assert {s["sport"] for s in first["sessions"]} == {"run"}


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


# --- a shorter triathlon on the way to a longer one ---

TRIATHLONS = {"full": 113, "half_tri": 51.5, "olympic_tri": 25.7}


@pytest.mark.parametrize("priority", ["B", "C"])
@pytest.mark.parametrize("goal", TRIATHLONS)
def test_a_shorter_triathlon_on_the_way_keeps_the_goal_in_reach(goal, priority):
    """The long swim its week has no room for is in another week, and the race itself is a long
    ride with a run right after it: from twelve to three weeks before the goal."""
    for left in range(3, 13):
        race = (7 * left, priority, "triathlon", TRIATHLONS[goal])
        module, season = _laid("friel", goal, "experienced", 7, 26, race)
        assert module.outlook(*_tools(), season)["state"] != "not_enough", left
        assert module.faults(*_tools(), season) == [], left


def test_a_half_five_weeks_before_a_full_gives_a_template(runtime, on):
    _swims_rides_and_runs(runtime)
    race = _settings(
        runtime, 26, sport="triathlon", distance="full", method="friel", hours_min=8, hours_max=15
    )
    day = race - timedelta(weeks=5)
    add_race(runtime.engine, "Made-up Half", day, "B", sport="triathlon", distance_m=113_000.0)
    _apply(runtime)
    season = _answer(runtime).season
    assert season is not None and season["builder"]["kind"] == "template"
    assert season["outlook"]["state"] != "not_enough"


def test_a_race_that_makes_the_plan_tight_is_named():
    flag = {"kind": "template_outlook", "state": "tight", "because": "race"}
    reasons = [{"code": "ride", "reached": 240, "wanted": 270}]
    assert "door een wedstrijd ervoor" in plan_texts.build({**flag, "reasons": reasons}, "nl")
    aim = {"kind": "template_aim", "why": "hours", "swims": [2.0, 3], "metres": [2500, 3800]}
    said = plan_texts.build(aim, "nl")
    assert said.startswith("Je uren per week") and "2 keer zwemmen" in said


@pytest.mark.parametrize("stored", [True, False])
def test_a_plan_under_way_keeps_the_aims_it_was_made_with(runtime, on, stored):
    """A plan of before the aims is made again without them, until the athlete makes a new one."""
    _swims_rides_and_runs(runtime)
    _settings(
        runtime, 28, sport="triathlon", distance="full", method="friel", hours_min=8, hours_max=15
    )
    _apply(runtime)
    if not stored:
        with runtime.engine.begin() as conn:
            for ident, cause in conn.execute(select(plan_revision.c.id, plan_revision.c.cause)):
                record = {k: v for k, v in cause["builder"].items() if k != template_season.AIMS}
                changed = update(plan_revision).where(plan_revision.c.id == ident)
                conn.execute(changed.values(cause={**cause, "builder": record}))
    maker, _, _ = _held(runtime, MONDAY + timedelta(weeks=3, days=1))
    assert maker.aims is stored
    assert (triathlon_templates.AIM in maker.kb["goals"]["full"]) is stored
    assert (triathlon_templates.TEST_WEEKS in maker.kb["methods"]["friel"]) is stored


@pytest.mark.parametrize("hours", [11, 12])
def test_more_swimming_stays_within_the_hours_and_says_what_is_less(runtime, on, hours):
    """The aim never takes the weeks above the hours maximum: then the plan holds what is enough
    and names the hours."""
    _swims_rides_and_runs(runtime)
    _settings(
        runtime,
        26,
        sport="triathlon",
        distance="full",
        method="friel",
        hours_min=6,
        hours_max=hours,
    )
    season = _answer(runtime).season
    assert season is not None and season["outlook"]["state"] == "on_course"
    assert max(w["hours"] for w in season["weeks"]) <= hours
    short = [n for n in season["notes"] if n["kind"] == "template_aim"]
    assert [n["why"] for n in short] == (["hours"] if hours == 11 else [])
