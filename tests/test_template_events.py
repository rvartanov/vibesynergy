"""Events and fixed moments in a season from a plan template: a holiday, a trip, a club
training, for every goal and method.

All names, dates and data are synthetic."""

from __future__ import annotations

import itertools
import random
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
import template_replay as replay
from sqlalchemy import select
from test_template_life import LIGHT, NOW, _made, switch_on
from test_template_races import (
    DAYS,
    PAIRS,
    RUNNERS,
    _at,
    _left_out,
    _minutes,
    _races,
    _roles,
    _tools,
    _who,
    unnamed,
)
from test_template_season import (
    HALF,
    MONDAY,
    OLYMPIC,
    RUN_10K,
    TODAY,
    _answer,
    _apply,
    _choose,
    _notes,
    _plan,
    _rows,
    _run_as_planned,
    _settings,
    _swims_rides_and_runs,
    _trained,
)
from tests_helpers import add_race

from vibesynergy.query import (
    fixed_events,
    plan_builder,
    plan_templates,
    plan_texts,
    race_events,
    template_events,
    template_life,
    template_races,
    template_season,
    triathlon_templates,
)
from vibesynergy.query.template_events import FIXED, Events
from vibesynergy.query.template_races import Moment, Race

# A race of 10 km, a B race seven weeks before the goal.
_TENTH = Race(
    day=-43,
    priority="B",
    sports=("run",),
    minutes=46,
    before=2,
    after=3,
    hours=0.75,
    own=46,
    own_most=0.8,
    long=0.5,
    keys=1,
    heavy=2,
    test_days=7,
)
HALF_PLAN = ("pyramidal", "half", "trains", 5, 20)


def _laid(method: str, goal: str, runner: str, days: int, weeks: int, events: Events, done=()):
    """(the module, the season) for this athlete with these events."""
    kb, base = _tools()
    who = replace(_who(goal, runner, days), events=events)
    three = kb["goals"][goal]["sport"] == "triathlon"
    module: Any = triathlon_templates if three else plan_templates
    more = {"athlete" if three else "start": who, "done": done}
    size = module.size_for(kb, goal, who)
    return module, module.season(kb, base, method, goal, size, weeks=weeks, **more)


def _every_week(day: int, sport: str, minutes: float, load: str, weeks: int = 20, **more: Any):
    long = minutes >= {"run": 120, "ride": 210}.get(sport, 999)
    return tuple(
        Moment(day - 7 * n, sport, minutes, load, stays=load == "easy", long=long, **more)
        for n in range(1, weeks)
    )


def _held(week: dict[str, Any]) -> list[tuple[str, str]]:
    return [(s["day"], s["role"]) for s in week["sessions"] if s["role"] != "strength"]


@pytest.mark.parametrize("week", [235, 240, 245])
def test_a_long_club_training_leaves_a_run_in_the_weekend_of_the_taper(week):
    """Fewer minutes, not fewer runs: the third one stays, the shortest there is."""
    kb, base = _tools()
    club = Events(moments=_every_week(1, "run", 75, "hard", 18))
    days = ("tue", "thu", "sat", "sun")
    who = plan_templates.Start(longest=95, week=week, quality=20, days=days, events=club)
    season = plan_templates.season(kb, base, "pyramidal", "half", "small", weeks=18, start=who)
    taper = _at(season, 1)
    assert taper["kind"] == "taper" and len(_held(taper)) == 3
    assert any(day in ("sat", "sun") for day, _ in _held(taper))
    minutes = _minutes(plan_templates, season)
    most = max(minutes[w["to_race"]] for w in season["weeks"] if w["kind"] == "load")
    assert minutes[1] <= kb["rules"]["taper_most_share"] * most + kb["rules"]["round_minutes"] / 2
    assert plan_templates.faults(kb, base, season) == []


def test_a_taper_week_that_is_full_with_a_club_training_gets_no_run_on_top():
    kb, base = _tools()
    club = Events(moments=_every_week(1, "run", 90, "hard", 18))
    days = ("tue", "thu", "sat", "sun")
    who = plan_templates.Start(longest=60, week=160, quality=20, days=days, events=club)
    season = plan_templates.season(kb, base, "pyramidal", "half", "small", weeks=18, start=who)
    assert _held(_at(season, 1)) == [("tue", FIXED), ("thu", "key")]


def test_a_club_training_takes_the_place_of_a_session_of_its_kind():
    plain = _at(_laid(*HALF_PLAN, Events())[1], 14)
    week = _at(_laid(*HALF_PLAN, Events(moments=_every_week(3, "run", 75, "moderate")))[1], 14)
    assert ("thu", FIXED) in _held(week)
    for role in ("key", "long"):  # they stay as they are
        assert [s for s in week["sessions"] if s["role"] == role] == [
            s for s in plain["sessions"] if s["role"] == role
        ]
    assert len(_roles(week, "easy")) < len(_roles(plain, "easy"))
    # A hard one is the key session, and nothing hard is on the days next to it.
    hard = _at(_laid(*HALF_PLAN, Events(moments=_every_week(1, "run", 60, "hard")))[1], 14)
    assert ("tue", FIXED) in _held(hard) and not _roles(hard, "key", "test")
    assert not set(_roles(hard, "strength")) & {"mon", "tue", "wed"}
    # In a week with two key sessions it is the second one: the first goes on.
    assert _roles(
        _at(_laid(*HALF_PLAN, Events(moments=_every_week(1, "run", 60, "hard")))[1], 6), "key"
    ) == ["fri"]


def test_the_long_run_gives_its_day_to_a_club_training_and_stays():
    events = Events(moments=_every_week(6, "run", 60, "moderate"))
    plain, season = _laid(*HALF_PLAN, Events())[1], _laid(*HALF_PLAN, events)[1]
    long = [next(s for s in _at(x, 6)["sessions"] if s["role"] == "long") for x in (plain, season)]
    assert [s["day"] for s in long] == ["sun", "sat"]
    assert long[0]["params"] == long[1]["params"]
    # As long as the long run is, it is the long run, and that is named.
    long_one = Events(moments=_every_week(6, "run", 120, "moderate"))
    week = _at(_laid(*HALF_PLAN, long_one)[1], 6)
    assert not _roles(week, "long") and [s["role"] for s in week["gave"]] == ["long"]


@pytest.mark.parametrize("goal", ["5k", "10k", "half", "marathon"])
def test_a_hard_club_training_never_takes_the_work_at_race_pace(goal):
    """It takes the general hard work, which is named; race pace goes on another day."""
    who = ("pyramidal", goal, "experienced", 5, 16)
    module, plain = _laid(*who, Events())
    _, season = _laid(*who, Events(moments=_every_week(1, "run", 60, "hard")))
    assert module.faults(*_tools(), season) == [] == unnamed(plain, season)

    def paced(week: dict[str, Any]) -> list[str]:
        named = ("run_race_blocks", "run_long_race")
        return sorted(s["template"] for s in week["sessions"] if s["template"] in named)

    for was, now in zip(plain["weeks"], season["weeks"], strict=True):
        assert paced(now) == paced(was), now["to_race"]
        assert now["to_race"] == 0 or ("tue", FIXED) in _held(now)
    gone = [s for w in season["weeks"] for s in w["gave"] if s["role"] == "key"]
    assert gone and all(s[template_races.AS_KEY] for s in gone)
    assert module.outlook(*_tools(), season) == {"state": "on_course", "reasons": []}


@pytest.mark.parametrize(
    ("who", "days", "sport"),
    [
        (("friel", "full", "runs weekly", 5, 30), (2, 6), "ride"),
        (("css", "3800m", "never ran", 5, 30), (0,), "swim"),
        (("css", "750m", "runs weekly", 3, 30), (0,), "swim"),
    ],
)
def test_a_recovery_week_is_never_the_largest_of_its_block(who, days, sport):
    """Long moments of the athlete's own leave a load week less room than a recovery week has."""
    club = tuple(m for day in days for m in _every_week(day, sport, 150, "hard", 30))
    module, season = _laid(*who, Events(moments=club))
    rows = module.card(*_tools(), season)
    assert not [f for f in module.faults(*_tools(), season) if "recovery week" in f]
    block, seen = [], 0
    for week, row in zip(season["weeks"], rows, strict=True):
        if week["kind"] != "recovery":
            block = [*block, row["minutes"]] if week["kind"] in ("load", "peak") else []
            continue
        if block:
            seen += 1
            assert row["minutes"] <= max(block) + 1e-6, week["to_race"]
            assert len(week["sessions"]) > len(days)  # and it keeps training of its own
        block = []
    assert seen >= 4


def test_race_pace_without_a_day_goes_in_the_long_run_or_counts_as_missed():
    who = ("pyramidal", "half", "trains", 5, 20)
    module, _ = _laid(*who, Events())
    long = _every_week(5, "run", 120, "hard")  # the long run, on a Saturday
    found = module.outlook(*_tools(), _laid(*who, Events(moments=long))[1])
    assert found["state"] == "on_course"  # its race pace has a weekday
    two = Events(moments=(*_every_week(1, "run", 45, "hard"), *long))  # and now it has none
    found = module.outlook(*_tools(), _laid(*who, two)[1])
    assert found["state"] == "not_enough"
    lack = next(r for r in found["reasons"] if r["code"] == "race_pace")
    assert lack["reached"] < lack["wanted"]
    # One that had no room is tight and is said; the plan is still there.
    template = {**_laid(*who, Events())[1]}
    template["weeks"] = [
        {**w, plan_templates.PACED: [1 if w["to_race"] else 0, 1]} if w["to_race"] < 3 else w
        for w in template["weeks"]
    ]
    found = module.outlook(*_tools(), template)
    assert found["state"] == "tight"
    assert found["reasons"] == [{"code": "race_pace", "reached": 2, "wanted": 3}]


def test_race_pace_never_goes_in_a_long_run_beside_a_hard_club_training():
    """The long run on the day after it stays easy."""
    club = tuple(m for m in _every_week(5, "run", 45, "hard", 8) if m.day != -20)
    events = Events(off=frozenset((-20, -19)), moments=club)  # a Tuesday and a Wednesday
    module, season = _laid("polarised", "5k", "experienced", 5, 8, events)
    week = _at(season, 3)
    assert {("sat", FIXED), ("sun", "long")} <= set(_held(week))
    assert "run_long_race" not in {s["template"] for s in week["sessions"]}
    assert module.faults(*_tools(), season) == []


def test_a_hard_club_ride_never_takes_race_pace_of_a_triathlete():
    who = ("friel", "half_tri", "trains", 6, 16)
    module, plain = _laid(*who, Events())
    _, season = _laid(*who, Events(moments=_every_week(1, "ride", 60, "hard", 16)))
    for week in plain["weeks"]:
        was, now = (
            [s["template"] for s in w["sessions"]].count("ride_race_blocks")
            for w in (week, _at(season, week["to_race"]))
        )
        assert was == now, week["to_race"]
    assert sum("ride_race_blocks" in str(w["sessions"]) for w in plain["weeks"]) >= 2
    assert any(s.get(template_races.AS_KEY) for w in season["weeks"] for s in w["gave"])
    # With five days one has no room: that is said, and the plan is tight.
    five = ("friel", "olympic_tri", "trains", 5, 16)
    _, season = _laid(*five, Events(moments=_every_week(5, "ride", 90, "hard", 16)))
    found = module.outlook(*_tools(), season)
    assert found["state"] == "tight" and "race_pace" in {r["code"] for r in found["reasons"]}


def test_with_few_days_race_pace_goes_in_the_long_run():
    who = ("pyramidal", "10k", "trains", 4, 20)
    plain = _laid(*who, Events())[1]
    season = _laid(*who, Events(moments=_every_week(2, "run", 60, "hard")))[1]
    there = [
        w["to_race"]
        for w, was in zip(season["weeks"], plain["weeks"], strict=True)
        if any(s["template"] == "run_long_race" for s in w["sessions"])
        and not any(s["template"] == "run_long_race" for s in was["sessions"])
    ]
    assert there == [5, 3, 2, 1]


def test_the_race_week_keeps_race_pace_off_the_day_of_a_club_run():
    club = (Moment(1, "run", 45, "moderate"),)  # the Tuesday of the race week
    plain, season = (_at(_laid(*HALF_PLAN, Events(moments=m))[1], 0) for m in ((), club))
    assert _roles(plain, "key") == ["tue"]
    assert ("tue", FIXED) in _held(season) and "tue" not in _roles(season, "key")


@pytest.mark.parametrize("goal", ["sprint_tri", "olympic_tri", "half_tri", "full"])
def test_an_easy_club_run_costs_a_triathlete_no_hard_run(goal):
    for days, (load, minutes) in itertools.product((5, 6), (("easy", 45), ("moderate", 60))):
        weeks = 30 if goal == "full" else 16
        who = ("friel", goal, "trains", days, weeks)
        module, plain = _laid(*who, Events())
        club = Events(moments=_every_week(3, "run", minutes, load, weeks))
        _, season = _laid(*who, club)
        gone = [s for w in season["weeks"] for s in w["gave"]]
        assert not [s for s in gone if s["role"] in ("key", "test", "brick")], (days, load)
        assert module.faults(*_tools(), season) == [] == unnamed(plain, season)
        assert module.outlook(*_tools(), season)["state"] == "on_course"


@pytest.mark.parametrize(
    ("method", "goal", "days", "weeks", "club"),
    [
        # The week lacked room for one more easy run by a few minutes, every week again.
        ("pyramidal", "marathon", 6, 24, (1, "run", 60, "easy")),
        # So did the week of running: every other run went, every week.
        ("friel", "half_tri", 7, 24, (1, "run", 90, "easy")),
        # The long run gave its minutes to a key session while it was still behind.
        ("friel", "full", 7, 24, (1, "run", 60, "easy")),
        # The long ride stayed on the day of the club, and its run had no place there.
        ("friel", "half_tri", 7, 24, (5, "run", 60, "easy")),
        ("friel", "half_tri", 7, 24, (5, "ride", 60, "easy")),
    ],
)
def test_a_club_training_leaves_an_ordinary_athlete_the_goal(method, goal, days, weeks, club):
    who = (method, goal, "runs weekly", days, weeks)
    module, plain = _laid(*who, Events())
    assert module.outlook(*_tools(), plain)["state"] != "not_enough"
    _, season = _laid(*who, Events(moments=_every_week(*club, weeks)))
    assert module.faults(*_tools(), season) == []
    found = module.outlook(*_tools(), season)
    assert found["state"] != "not_enough", found["reasons"]


@pytest.mark.parametrize("at", [8, 10])
def test_a_long_swim_lost_to_a_holiday_moves_to_a_week_beside_it(at):
    """Half a triathlon in 18 weeks: one long swim fewer kept it from the goal."""
    away = Events(off=frozenset(range(-7 * at, -7 * at + 7)))
    module, season = _laid("friel", "half_tri", "trains", 5, 18, away)
    found = module.outlook(*_tools(), season)
    assert found["state"] != "not_enough"
    assert "continuous" not in [x["code"] for x in found["reasons"]]
    assert module.faults(*_tools(), season) == []


def test_a_holiday_costs_what_it_costs_and_the_weeks_after_it_build_up_again():
    week = Events(off=frozenset(range(-42, -35)))
    module, plain = _laid(*HALF_PLAN, Events())
    _, season = _laid(*HALF_PLAN, week)
    was, now = _minutes(module, plain), _minutes(module, season)
    assert now[6] == 0 and now[7] == was[7]
    assert 0 < now[5] < was[5]  # a missed week, not a rest that was planned
    assert {s["role"] for s in _at(season, 6)["gave"]} == {"key", "long"}


@pytest.mark.parametrize(("method", "goal"), [("pyramidal", "half"), ("friel", "olympic_tri")])
@pytest.mark.parametrize("every", [3, 4])
@pytest.mark.parametrize("weeks", [18, 21])
def test_weeks_off_are_rests_of_the_rhythm(method, goal, every, weeks):
    """Every week off and every pair of them: never more load weeks in a row than the method
    has, never a recovery week beside one, never one as the last week before the peak."""
    kb = plan_templates.adapted(_tools()[0], method, goal, every)
    m = plan_templates.method_of(kb, method, "run" if goal == "half" else "")
    kinds = plan_templates._kinds(m, kb["goals"][goal]["taper_weeks"], weeks)
    last = min(left for left, kind, _ in kinds if kind in ("load", "recovery"))
    spots = range(last, weeks - 1)
    for off in [(n,) for n in spots] + list(itertools.combinations(spots, 2)):
        days = frozenset(n for left in off for n in range(-7 * left, -7 * left + 7))
        who = replace(_who(goal, "trains", 5), events=Events(off=days))
        found = {n: kind for n, kind, _ in template_events.rhythm(kinds, who, m, [])[0]}
        since = 0
        for n in range(weeks - 1, last - 1, -1):
            rest = n in off or found[n] == "recovery"
            since = 0 if rest else since + 1
            assert since < every, (off, n)
            if rest and n not in off:
                assert not {n + 1, n - 1} & {*off}, (off, n)
                assert n != last, off


@pytest.mark.parametrize(("method", "goal"), [("pyramidal", "half"), ("friel", "olympic_tri")])
@pytest.mark.parametrize("every", [3, 4])
def test_the_weeks_to_come_follow_the_rhythm_of_the_weeks_behind(method, goal, every):
    """A holiday that is taken out under way, after any number of weeks: the recovery weeks to
    come are counted from what the weeks behind were."""
    kb = plan_templates.adapted(_tools()[0], method, goal, every)
    m = plan_templates.method_of(kb, method, "run" if goal == "half" else "")
    kinds = plan_templates._kinds(m, kb["goals"][goal]["taper_weeks"], 18)
    last = min(left for left, kind, _ in kinds if kind in ("load", "recovery"))
    who = _who(goal, "trains", 5)
    for left in range(last, 17):
        off = Events(off=frozenset(range(-7 * left, -7 * left + 7)))
        stored = template_events.rhythm(kinds, replace(who, events=off), m, [])[0]
        for gone in range(1, 18 - last):
            behind = {n: kind == "recovery" for n, kind, _ in stored[:gone]}
            later = replace(who, events=Events(behind=tuple(behind.items())))
            found = {n: k for n, k, _ in template_events.rhythm(kinds, later, m, [])[0]}
            assert {n: found[n] == "recovery" for n in behind} == behind
            since = 0
            for n in range(17, last - 1, -1):
                since = 0 if found[n] == "recovery" else since + 1
                assert n in behind or since < every, (left, gone, n, found)


def test_two_weeks_off_close_together_leave_the_goal_in_reach():
    """Off 11 and 9 weeks before a half marathon: less room, but no season that falls short."""
    kb, base = plan_templates.adapted(_tools()[0], "pyramidal", "half", 4), _tools()[1]
    days = frozenset(n for left in (11, 9) for n in range(-7 * left, -7 * left + 7))
    who = replace(_who("half", "trains", 5), events=Events(off=days))
    size = plan_templates.size_for(kb, "half", who)
    season = plan_templates.season(kb, base, "pyramidal", "half", size, weeks=18, start=who)
    assert plan_templates.outlook(kb, base, season)["state"] == "tight"


def test_after_a_week_off_the_load_still_builds_to_the_race():
    """A half marathon with a holiday, a club run of 75 minutes and a race of 10 km: the real
    long runs come back, and the heaviest week is not the one before the holiday."""
    runner = replace(
        _who("half", "trains", 5), longest=95, week=255, days=("tue", "thu", "sat", "sun")
    )
    club = _every_week(1, "run", 75, "easy", 18)
    away = frozenset(range(-77, -70))
    kb, base = _tools()
    who = replace(runner, events=Events(off=away, moments=club), races=(_TENTH,))
    season = plan_templates.season(kb, base, "pyramidal", "half", "small", weeks=18, start=who)
    assert plan_templates.outlook(kb, base, season)["state"] == "on_course"
    long = {w["to_race"]: _roles(w, "long") for w in season["weeks"]}
    for w in season["weeks"]:
        if w["kind"] == "load" and w["to_race"] not in (10,):
            # The club run stands for the long run only in the first week back.
            assert long[w["to_race"]], w["to_race"]
    minutes = _minutes(plan_templates, season)
    assert max(minutes[n] for n in range(2, 7)) >= max(minutes[n] for n in range(12, 18))


def test_the_weeks_behind_keep_their_kind_when_a_week_off_is_added():
    weeks = {left: left == 12 for left in range(12, 18)}  # the recovery week is behind
    off = frozenset(range(-77, -70))
    _, new = _laid("pyramidal", "half", "trains", 5, 18, Events(off=off))
    _, late = _laid(
        "pyramidal", "half", "trains", 5, 18, Events(off=off, behind=tuple(weeks.items()))
    )
    assert _at(new, 12)["kind"] == "load"
    assert [w["kind"] for w in late["weeks"] if w["to_race"] in weeks] == [
        "recovery" if rest else "load" for rest in weeks.values()
    ][::-1]


def test_two_weeks_off_leave_every_test_a_week_of_its_own():
    """Two tests that move never land on the same recovery week while another one is free."""
    kb = _tools()[0]
    m = kb["methods"]["pyramidal"]
    kinds = plan_templates._kinds(m, 3, 22)
    for first, second in itertools.combinations(range(4, 21), 2):
        days = {n for left in (first, second) for n in range(-7 * left, -7 * left + 7)}
        who = replace(_who("half", "trains", 5), events=Events(off=frozenset(days)))
        for asked in ([16, 8], [20, 12, 4], [12, 4]):
            new, tests = template_events.rhythm(kinds, who, m, asked)
            assert len(set(tests)) == len(asked), (first, second, asked, tests)
            rests = {n for n, kind, _ in new if kind == "recovery"} - {first, second}
            lost = [n for n in tests if n not in rests]
            free = [n for n in rests - set(tests) if lost and n < max(lost)]
            assert not (lost and free), (first, second, asked, tests)


@pytest.mark.parametrize("off", [range(4, 17), range(4, 16)])
def test_a_season_with_a_week_off_keeps_its_rhythm_while_it_runs(off):
    """Whatever week it is: the weeks behind as they were stored give the same weeks to come."""
    kb = _tools()[0]
    m = kb["methods"]["pyramidal"]
    kinds = plan_templates._kinds(m, 2, 18)
    for left in off:
        days = range(-7 * left, -7 * left + (7 if off.stop == 17 else 14))
        who = replace(_who("half", "trains", 5), events=Events(off=frozenset(days)))
        new, tests = template_events.rhythm(kinds, who, m, m["tests"])
        for gone in range(1, 18):
            behind = tuple((n, kind == "recovery") for n, kind, _ in new[:gone])
            later = replace(who, events=replace(who.events, behind=behind))
            assert template_events.rhythm(kinds, later, m, m["tests"]) == (new, tests), (left, gone)


@pytest.mark.parametrize(("method", "goal"), [("pyramidal", "half"), ("friel", "olympic_tri")])
def test_a_weekend_away_moves_the_long_ones_and_makes_the_other_days_no_fuller(method, goal):
    who = (method, goal, "experienced", 7, 20)
    module, plain = _laid(*who, Events())
    _, season = _laid(*who, Events(off=frozenset((-37, -36))))  # that Saturday and Sunday
    week, before = _at(season, 6), _at(plain, 6)
    assert not {"sat", "sun"} & {s["day"] for s in week["sessions"]}
    assert len(_roles(week, "long")) == len(_roles(before, "long"))
    assert _minutes(module, season)[6] < _minutes(module, plain)[6]


def test_a_hard_trip_has_an_easy_day_before_and_after_it():
    trip = Events(off=frozenset((-37,)), hard=frozenset((-37,)), quiet=frozenset((-36,)))
    week = _at(_laid(*HALF_PLAN, trip)[1], 6)
    assert not set(_roles(week, "key", "test", "long", "strength")) & {"fri", "sat", "sun"}


@pytest.mark.parametrize("goal", ["half", "half_tri"])
def test_the_check_sees_what_an_event_does_not_allow(goal):
    """A season laid out without the event has all of it."""
    method = "pyramidal" if goal == "half" else "friel"
    module, season = _laid(method, goal, "experienced", 7, 20, Events())
    said = ""
    for day in range(-42, -35):
        for blind in (
            Events(off=frozenset((day,))),
            Events(quiet=frozenset((day,))),
            Events(moments=(Moment(day, "run", 60, "hard"),)),
        ):
            found = {**season, "start": replace(season["start"], events=blind)}
            said += " ".join(module.faults(*_tools(), found))
    for role, why in (
        ("key", "a day away"),
        ("long", "a day away"),
        ("strength", "a day away"),
        ("key", "right after an event"),
        ("key", "too near a race or a hard day"),
        ("strength", "too near a race or a hard day"),
    ):
        assert any(f"a {role} on {day}, {why}" in said for day in plan_templates.DAYS), (role, why)
    assert "24 hours apart" in said


def test_a_moment_that_is_most_of_a_small_week_is_no_fault():
    """A long club run can leave no room for another run; the swims stay."""
    run = Events(moments=_every_week(3, "run", 150, "moderate", 12))
    module, season = _laid("8020", "5k", "never ran", 5, 12, run)
    alone = [w for w in season["weeks"] if [s["role"] for s in w["sessions"]].count(FIXED)]
    assert alone and module.faults(*_tools(), season) == []
    hard = Events(moments=_every_week(2, "run", 150, "hard", 12, alone=True))
    module, season = _laid("friel", "sprint_tri", "runs weekly", 3, 12, hard)
    assert all("swim" in {s.get("sport") for s in w["sessions"]} for w in season["weeks"])
    assert module.faults(*_tools(), season) == []


def _some(dice: random.Random, weeks: int, plan: str) -> Events:
    """Made-up events and moments: days away, a hard trip, one or two weekly trainings."""
    off: set[int] = set()
    quiet: set[int] = set()
    hard: set[int] = set()
    for _ in range(dice.choice((0, 1, 1, 2))):
        day = -dice.randint(1, 7 * weeks - 7)
        off |= {day + n for n in range(dice.choice((1, 2, 3, 7, 14))) if day + n < 0}
    if dice.random() < 0.4:
        day = -dice.randint(2, 7 * weeks - 7)
        off.add(day)
        hard.add(day)
        quiet.add(day + 1)
    moments: list[Moment] = []
    for _ in range(dice.choice((0, 1, 1, 2))):
        mine = ("swim", "ride", "run") if plan == "triathlon" else (plan, plan)
        sport = dice.choice((*mine, ""))
        load, minutes = dice.choice(("easy", "moderate", "hard")), dice.choice((45, 75, 150))
        more = {} if sport else {"kind": dice.choice(("strength", "core", ""))}
        moments += _every_week(
            dice.randrange(7), sport, minutes, load, weeks, alone=dice.random() < 0.1, **more
        )
    kept = tuple(m for m in moments if m.day not in off)
    return Events(frozenset(off), frozenset(quiet), frozenset(hard), kept)


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_events_and_moments_in_any_season_leave_no_fault(method, goal):
    dice = random.Random(f"{method} {goal}")
    sport, states = _tools()[0]["goals"][goal]["sport"], set()
    for runner, days in itertools.product(RUNNERS, DAYS):
        weeks = dice.choice((8, 12, 16, 20, 30))
        events = _some(dice, weeks, sport)
        module, season = _laid(method, goal, runner, days, weeks, events)
        assert module.faults(*_tools(), season) == [], (runner, days, weeks, events)
        _, plain = _laid(method, goal, runner, days, weeks, Events())
        assert unnamed(plain, season) == [], (runner, days, weeks, events)
        states.add(module.outlook(*_tools(), season)["state"])
    assert {"on_course", "tight"} & states


@pytest.mark.parametrize("goal", ["half", "olympic_tri"])
def test_an_irregular_athlete_with_events_never_gets_a_jump(goal):
    names = ("pyramidal" if goal == "half" else "friel", goal, "small")
    moments = _every_week(3, "run", 60, "moderate", 14)
    away = frozenset(range(-42, -38))
    kept = tuple(m for m in moments if m.day not in away)
    who = replace(_who(goal, "trains", 5), events=Events(off=away, moments=kept))
    player = replay.Replay(*_tools(), names)
    for week in player.run(14, who, replay.now_and_then(1, 0.7)):
        assert week.faults == [], week.left
        ahead = [w for w in week.season["weeks"] if 0 < w["to_race"] < week.left]
        for w in ahead:  # the club training stays where it is, whatever was done
            club = ("thu", FIXED) in [(s["day"], s["role"]) for s in w["sessions"]]
            assert club == (w["to_race"] != 6), (week.left, w["to_race"])


@pytest.mark.parametrize("goal", ["half", "olympic_tri"])
def test_a_little_around_a_week_away_is_never_worse_than_nothing(goal):
    names = ("pyramidal" if goal == "half" else "friel", goal, "small")
    away = frozenset(range(-42, -35))
    kept = tuple(m for m in _every_week(3, "run", 45, "moderate", 12) if m.day not in away)
    who = replace(_who(goal, "trains", 5), events=Events(off=away, moments=kept))
    player = replay.Replay(*_tools(), names)

    def planned(share: float) -> list[float]:
        found = player.run(12, who, lambda n, left, s: share if left in (5, 7) else 1.0)
        return [w.planned for w in found if w.left < 5]

    nothing, little, half = planned(0.0), planned(0.2), planned(0.5)
    for less, more in ((nothing, little), (little, half)):  # two steps of rounding in a week
        assert all(b >= a - 10 - 1e-6 for a, b in zip(less, more, strict=True))
        assert sum(more) >= sum(less) - 1e-6
    assert sum(half) >= sum(nothing) - 1e-6


# --- a plan of the athlete with events ---------------------------------------------------------


@pytest.fixture
def on(monkeypatch, runtime):
    switch_on(monkeypatch, runtime)


def _event(rt, kind: str, day: date, **more: Any) -> int:
    values = {"kind": kind, "name": "Made-up event", "date": day.isoformat(), **more}
    return race_events.add(rt.engine, values, reason="made up", author="portal")["audit_id"]


def _club(rt, day: date, sport: str = "run", minutes: int = 60, **more: Any) -> int:
    name = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")[day.weekday()]
    more = {"repeat": {"freq": "WEEKLY", "interval": 1, "byday": [name]}, **more}
    session = {"sport": sport, "duration_min": minutes}
    return _event(rt, "group_training", day, duration_min=minutes, session=session, **more)


@pytest.mark.parametrize(("chosen", "sport"), [(HALF, "run"), (OLYMPIC, "swim")])
def test_a_plan_with_a_club_training_and_a_holiday_is_made_and_stays(runtime, on, chosen, sport):
    (_trained if sport == "run" else _swims_rides_and_runs)(runtime)
    race = _settings(runtime, **chosen, **LIGHT)
    thursday = MONDAY + timedelta(days=3)
    _club(runtime, thursday, sport, 45)
    first = race - timedelta(weeks=8)
    _event(runtime, "unavailable", first, end_date=(first + timedelta(days=4)).isoformat())
    out = _apply(runtime)
    assert template_season.stored(runtime.engine, "season")["kind"] == "template"
    rows = _rows(runtime)
    away = [first + timedelta(days=n) for n in range(5)]
    assert not [r["id"] for r in rows if r["date"] in away]
    clubs = [r for r in rows if (r["workout"].get("template") or {}).get("id") == "fixed"]
    assert {r["date"].weekday() for r in clubs} == {3} and len(clubs) >= 8
    assert any(n["why"] == "off" for n in _notes(out, "incomplete"))
    before = _plan(runtime)
    assert _apply(runtime, whole=True)["revision"] is None and _plan(runtime) == before


@pytest.mark.parametrize("keep", [True, False])
def test_a_holiday_that_is_past_keeps_the_weeks_behind_as_stored(runtime, on, monkeypatch, keep):
    """Also when the athlete takes the event out afterwards: no week behind gets another kind."""
    from vibesynergy.store.schema import plan_week

    _trained(runtime)
    race = _settings(runtime, **HALF, **LIGHT)
    monday = race - timedelta(days=race.weekday())
    _apply(runtime)
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(plan_week.c.monday, plan_week.c.kind)).all()
    usual = {r.monday: r.kind for r in rows}
    rest = min(day for day, kind in usual.items() if kind == "recovery")
    away = rest + timedelta(weeks=1)
    change = _event(runtime, "unavailable", away, end_date=(away + timedelta(days=6)).isoformat())
    _apply(runtime, whole=True)
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(plan_week.c.monday, plan_week.c.kind)).all()
    stored = {r.monday: r.kind for r in rows}
    assert stored[rest] != usual[rest]
    if not keep:
        race_events.revert(runtime.engine, change, reason="made up", author="portal")
    seen: list[dict[str, Any]] = []
    season = plan_templates.season

    def watched(*args: Any, **given: Any) -> dict[str, Any]:
        seen.append(season(*args, **given))
        return seen[-1]

    monkeypatch.setattr(plan_templates, "season", watched)
    now = away + timedelta(weeks=2)
    _answer(runtime, now)
    assert seen
    for week in seen[0]["weeks"]:
        day = monday - timedelta(weeks=week["to_race"])
        if day < now:
            assert week["kind"] == stored[day], day


def test_an_event_added_and_taken_back_under_way(runtime, on):
    race = _settings(runtime, **RUN_10K)
    _apply(runtime)
    before = {r["id"]: r for r in _rows(runtime)}
    day = race - timedelta(weeks=5)
    change = _event(runtime, "unavailable", day)
    assert {r["id"]: r for r in _rows(runtime)} == before  # not by itself
    assert _apply(runtime, NOW, whole=True)["revision"]
    now = _rows(runtime)
    assert day not in {r["date"] for r in now} and day in {r["date"] for r in before.values()}
    monday = day - timedelta(days=day.weekday())
    early = {k: r for k, r in before.items() if r["date"] < monday}
    assert early.items() <= {r["id"]: r for r in now}.items()
    race_events.revert(runtime.engine, change, reason="made up", author="portal")
    _apply(runtime, NOW, whole=True)
    keys = ("date", "slot", "name", "duration_s")
    then, again = ([[r[k] for k in keys] for r in x] for x in (before.values(), _rows(runtime)))
    assert sorted(again) == sorted(then)


@pytest.mark.parametrize("done", [True, False])
def test_a_plan_under_way_with_a_club_training_is_made_again(runtime, on, done):
    """The club training of the running week holds its own minutes: nothing is read from a
    workout, for it has none. Also after weeks without training, when that week gets lighter."""
    _trained(runtime)
    _settings(runtime, **HALF)
    _club(runtime, MONDAY + timedelta(days=5))
    _apply(runtime)
    if done:
        _run_as_planned(runtime, NOW)
    assert _answer(runtime, NOW).reasons == ()
    club = [r["id"] for r in _rows(runtime) if r["date"].weekday() == 5 and r["sport"] == "Run"]
    _apply(runtime, NOW, whole=True)
    assert template_season.stored(runtime.engine, "season")["kind"] == "template"
    assert set(club) <= {r["id"] for r in _rows(runtime)}


def test_a_club_training_that_is_new_leaves_the_running_week_as_it_is(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    _run_as_planned(runtime, NOW)
    sunday = NOW + timedelta(days=6 - NOW.weekday())
    before = [r for r in _rows(runtime) if r["date"] <= sunday]
    _club(runtime, NOW + timedelta(days=1))
    _apply(runtime, NOW, whole=True)
    rows = _rows(runtime)
    assert [r for r in rows if r["date"] <= sunday] == before
    later = [r for r in rows if r["date"] == NOW + timedelta(days=8) and r["sport"] == "Run"]
    assert [r["duration_s"] / 60 for r in later] == [60]


@pytest.mark.parametrize(("days", "moved"), [([1, 2, 4, 5, 6], False), ([0, 1, 3, 5, 6], True)])
def test_a_weekend_away_new_in_the_running_week(runtime, on, days, moved):
    """The long run goes to a day still to come, or stays where it is and is named."""
    _trained(runtime)
    _settings(runtime, **HALF, training_days=days)
    _apply(runtime)
    _run_as_planned(runtime, NOW)
    saturday = NOW + timedelta(days=5 - NOW.weekday())
    sunday = saturday + timedelta(days=1)

    def weekend() -> list[dict[str, Any]]:
        return [r for r in _rows(runtime) if saturday <= r["date"] <= sunday]

    before = weekend()
    assert before
    _event(runtime, "unavailable", saturday, end_date=sunday.isoformat())
    out = _apply(runtime, NOW, whole=True)
    said = [n for n in _notes(out, "incomplete") if n["problem"] == "away_stays"]
    if moved:
        assert not weekend() and not said
        return
    assert weekend() == before
    monday = (saturday - timedelta(days=5)).isoformat()
    assert [(n["role"], n["weeks"]) for n in said] == [("long", [monday])]
    assert "still on a day you are away" in plan_texts.build(said[0], "en")
    assert "een dag dat je weg bent" in plan_texts.build(said[0], "nl")


def _refused(rt, *codes: str) -> dict[str, Any]:
    """No other plan comes in its place, also without answers about the start: what is lacking
    and what does work is said, and a plan without it can be chosen. What works, is returned."""
    with pytest.raises(plan_builder.Stays) as stays:
        _answer(rt)
    flag = stays.value.flag
    assert flag["kind"] == "template_blocked" and flag["reasons"] == [*codes] and flag["lacks"]
    lacks = plan_texts.lacks(flag["lacks"], "en")
    shown = template_season.blocked(flag, "en")
    assert shown is not None
    (text,) = shown["what"]
    assert all(x in text and x in stays.value.said("en") for x in lacks)
    helps, said = flag["helps"], stays.value.said("en")
    assert ("What does work" in text) == bool(helps) and "leaving it out of this plan" in said
    assert ("training days a week" in text) == ("days" in helps)
    for x in (text, said):
        assert all(str(n) in x for k, n in helps.items() if k == "days")
        assert ("this distance from" in x) == ("from" in helps)
    named = ["Made-up event"]  # an event by its own name
    assert plan_texts.unfit([*codes], "nl", events=named) in stays.value.said("nl")
    assert not _rows(rt)
    _choose(rt, leave_out=shown["leave_out"])
    assert _answer(rt).season is not None
    _choose(rt, leave_out=None)
    return helps


def _week_away(rt, race: date, weeks: int) -> None:
    first = race - timedelta(weeks=weeks, days=6)
    _event(rt, "unavailable", first, end_date=(first + timedelta(days=6)).isoformat())


def test_one_training_day_more_is_named_only_when_it_helps(runtime, on):
    _trained(runtime)
    race = _settings(runtime, weeks=18, distance="half", hours_max=12, training_days=[1, 3, 6])
    _week_away(runtime, race, 8)
    _club(runtime, MONDAY + timedelta(days=3), minutes=75, load="easy")
    helps = _refused(runtime, template_season.FIXED_MOMENTS)
    assert helps["days"] == 4
    more = template_season._more_days([1, 3, 6], 4)
    _choose(runtime, training_days=more)
    assert _answer(runtime).season is not None


def test_a_later_race_is_named_with_its_day_and_no_more_days_than_a_week_has(runtime, on):
    _trained(runtime)
    race = _settings(runtime, weeks=20, distance="marathon", hours_max=12)
    _week_away(runtime, race, 8)
    helps = _refused(runtime, template_season.EVENTS)
    assert "days" not in helps and date.fromisoformat(helps["from"]) > race


def test_a_race_a_few_weeks_later_is_found_when_one_a_year_later_does_not_work(runtime, on):
    _trained(runtime)
    race = _settings(
        runtime, weeks=14, distance="half", hours_max=12, training_days=[1, 2, 4, 5, 6]
    )
    _week_away(runtime, race, 8)
    _club(runtime, MONDAY + timedelta(days=1), minutes=75, load="easy")
    helps = _refused(runtime, template_season.FIXED_MOMENTS)
    assert race < date.fromisoformat(helps["from"]) <= race + timedelta(weeks=12)


def test_both_are_named_when_leaving_out_either_alone_is_not_enough(runtime, on):
    _trained(runtime)
    race = _settings(
        runtime, weeks=20, distance="marathon", hours_max=12, training_days=[1, 3, 5, 6]
    )
    _week_away(runtime, race, 8)
    _club(runtime, MONDAY + timedelta(days=3), minutes=90, load="easy")
    both = (template_season.FIXED_MOMENTS, template_season.EVENTS)
    _refused(runtime, *both)
    goal = template_season.blocked(_stays_flag(runtime), "en")["leave_out"]["goal"]
    for one in both:  # the promise is kept: with one of them in it there is no plan
        _choose(runtime, leave_out={"goal": goal, "what": [one]})
        with pytest.raises(plan_builder.Stays):
            _answer(runtime)


def _stays_flag(rt) -> dict[str, Any]:
    with pytest.raises(plan_builder.Stays) as stays:
        _answer(rt)
    return stays.value.flag


def test_a_hard_club_training_that_takes_race_pace_is_the_reason(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _club(runtime, MONDAY + timedelta(days=1), minutes=45, load="hard")
    _club(runtime, MONDAY + timedelta(days=5), minutes=120, load="hard")
    _refused(runtime, template_season.FIXED_MOMENTS)
    _left_out(runtime, template_season.FIXED_MOMENTS)


def test_a_moment_holds_nothing_when_it_is_optional_or_its_sport_is_paused(
    runtime, on, monkeypatch
):
    race = _settings(runtime, **HALF)
    _club(runtime, MONDAY + timedelta(days=3))
    kb, base = _tools()
    current = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)["settings"]
    until = MONDAY + timedelta(weeks=3)

    def clubs(paused: Any = lambda sport, day: False) -> list[date]:
        asked = (current, base, kb, "half", race, MONDAY, TODAY, set(), paused)
        events, found = template_life.events(runtime.engine, *asked)
        assert len(events.moments) == len(found)
        return [day for day, _, _ in found]

    every = clubs()
    assert len(every) > 6 and every[0] < until
    assert clubs(lambda sport, day: sport == "run" and day < until) == [
        d for d in every if d >= until
    ]
    assert clubs(lambda sport, day: sport == "ride") == every
    read = fixed_events.moments
    monkeypatch.setattr(
        fixed_events, "moments", lambda *a: [{**r, "frequency": "optional"} for r in read(*a)]
    )
    assert clubs() == []


def test_a_moment_that_does_not_count_adds_no_minutes():
    weeks = {}
    for counts in (True, False):
        club = Events(moments=_every_week(3, "run", 75, "moderate", counts=counts))
        module, season = _laid(*HALF_PLAN, club)
        (row,) = [s for s in _at(season, 14)["sessions"] if s["role"] == FIXED]
        assert row["did"]["minutes"] == (75 if counts else 0)
        weeks[counts] = module.card(*_tools(), season)
    assert weeks[True] != weeks[False]


def test_events_that_take_the_room_for_the_goal_are_the_reason(runtime, on):
    _trained(runtime)
    race = _settings(runtime, **HALF)
    assert _answer(runtime).season is not None
    first = race - timedelta(weeks=8)
    _event(runtime, "unavailable", first, end_date=(first + timedelta(weeks=5)).isoformat())
    _refused(runtime, template_season.EVENTS)
    season = _left_out(runtime, template_season.EVENTS)
    assert any(
        w["sports"].get("run")
        for w in season["weeks"]
        if w["start"] == (first + timedelta(days=1)).isoformat()
    )


def test_a_club_training_and_a_trip_are_left_out_one_after_the_other(runtime, on):
    """What was left out before stays out when something else stands in the way too."""
    _trained(runtime)
    race = _settings(runtime, **HALF)
    _club(runtime, MONDAY + timedelta(days=2), "run", 45)
    current = plan_builder.settings(runtime.engine, runtime.settings.data_dir, TODAY)["settings"]
    goal = template_season._key(current, race)
    _choose(runtime, leave_out={"goal": goal, "what": [template_season.FIXED_MOMENTS]})
    season = _answer(runtime).season
    assert not any(s.get("fixed") for w in season["weeks"] for s in w["sessions"])
    first = race - timedelta(weeks=8)
    _event(runtime, "unavailable", first, end_date=(first + timedelta(weeks=5)).isoformat())
    season = _left_out(runtime, template_season.EVENTS, template_season.FIXED_MOMENTS)
    assert not any(s.get("fixed") for w in season["weeks"] for s in w["sessions"])


@pytest.mark.parametrize(("chosen", "times"), [({"strength": True}, 2), ({}, 1)])
def test_a_strength_class_stands_for_one_of_the_strength_sessions(runtime, on, chosen, times):
    _settings(runtime, **RUN_10K, **LIGHT, **chosen)

    def strength() -> dict[int, int]:
        weeks = _made(runtime)["weeks"]
        return {
            n: sum(s["sport"] == "strength" and not s.get("fixed") for s in w["sessions"])
            for n, w in enumerate(weeks)
        }

    was = strength()
    _club(runtime, MONDAY + timedelta(days=2), "strength", 45)
    now = strength()
    assert max(was.values()) == times and all(now[n] == max(was[n] - 1, 0) for n in range(4))


# --- a club training takes its own place, and no more ---------------------------------------------


OLYMPIC_16: dict[str, Any] = {**OLYMPIC, "weeks": 16}


@pytest.mark.parametrize("minutes", [30, 45, 60])
def test_a_short_club_run_leaves_an_olympic_plan_possible(runtime, on, monkeypatch, minutes):
    """Without hard running before the plan the first weeks are easy, with strides in them: a
    club run that took those kept all hard running out of the season, whatever its size."""
    read, states = triathlon_templates.outlook, {}

    def noted(kb: Any, base: Any, season: dict[str, Any]) -> dict[str, Any]:
        found = read(kb, base, season)
        states[season["size"]] = found["state"]
        return found

    monkeypatch.setattr(triathlon_templates, "outlook", noted)
    _swims_rides_and_runs(runtime)
    _settings(runtime, **OLYMPIC_16)
    _club(runtime, MONDAY + timedelta(days=3), minutes=minutes)
    answer = _answer(runtime)
    assert answer.reasons == ()
    assert states["large"] == "on_course" and "not_enough" not in states.values()
    runs = Counter(
        s["role"] for w in answer.season["weeks"] for s in w["sessions"] if s["sport"] == "run"
    )
    assert runs["key1"] + runs["key2"] >= 3 and runs["brick"] >= 2


def test_a_smaller_size_is_tried_before_a_plan_is_refused(runtime, on, monkeypatch):
    _swims_rides_and_runs(runtime)
    _settings(runtime, **OLYMPIC_16)
    _club(runtime, MONDAY + timedelta(days=3), minutes=45)
    read = triathlon_templates.outlook

    def short(kb: Any, base: Any, season: dict[str, Any]) -> dict[str, Any]:
        moments = season["start"] and season["start"].events.moments
        if season["size"] == "large" and moments:
            return {"state": "not_enough", "reasons": [{"code": "no_key"}]}
        return read(kb, base, season)

    monkeypatch.setattr(triathlon_templates, "outlook", short)
    answer = _answer(runtime)
    assert answer.reasons == () and answer.season[template_season.RECORD]["size"] == "middle"


@pytest.mark.parametrize("runner", ["trains", "experienced"])
@pytest.mark.parametrize(("goal", "minutes"), [("full", 60), ("half_tri", 45), ("olympic_tri", 60)])
def test_a_club_training_adds_no_more_than_its_own_minutes(runner, goal, minutes):
    weeks = 30 if goal == "full" else 16
    for day, load in itertools.product((1, 3), ("easy", "moderate")):
        who = ("friel", goal, runner, 7, weeks)
        club = Events(moments=_every_week(day, "run", minutes, load, weeks))
        module, plain = _laid(*who, Events())
        _, season = _laid(*who, club)
        was, now = _minutes(module, plain), _minutes(module, season)
        for week in season["weeks"]:
            left = week["to_race"]
            more = 0 if week["kind"] in ("taper", "race") else minutes
            assert now[left] <= was[left] + more + 1e-6, (day, load, left)


def test_race_pace_of_a_long_run_goes_to_a_weekday_beside_a_long_club_run():
    club = Events(moments=_every_week(6, "run", 120, "moderate"))  # the long run, on a Sunday
    module, plain = _laid(*HALF_PLAN, Events())
    _, season = _laid(*HALF_PLAN, club)
    assert module.outlook(*_tools(), season)["state"] == "on_course"
    assert module.faults(*_tools(), season) == [] == unnamed(plain, season)
    for left in (5, 3, 2):
        assert "run_long_race" in {s["template"] for s in _at(plain, left)["sessions"]}
        keys = [s for s in _at(season, left)["sessions"] if s["role"] == "key"]
        assert [(s["day"], s["template"]) for s in keys] == [("tue", "run_race_blocks")]


def test_a_moderate_club_run_takes_no_key_session_of_a_small_week():
    for goal, runner, days, weeks in itertools.product(
        ("10k", "half"), ("runs weekly", "trains"), (3, 4), (8, 12)
    ):
        who = ("pyramidal", goal, runner, days, weeks)
        _, plain = _laid(*who, Events())
        club = Events(moments=_every_week(3, "run", 60, "moderate", weeks))
        module, season = _laid(*who, club)
        gone = [(w["to_race"], s["role"]) for w in season["weeks"] for s in w["gave"]]
        assert "key" not in {role for _, role in gone}, (who, gone)
        assert module.faults(*_tools(), season) == [] == unnamed(plain, season)


def test_a_long_run_is_not_next_to_a_club_run_that_is_a_long_day_too():
    club = Events(moments=_every_week(6, "run", 90, "moderate"))
    module, season = _laid(*HALF_PLAN, club)
    assert module.faults(*_tools(), season) == []
    found = [d for w in season["weeks"] for d in _roles(w, "long")]
    assert found and "sat" not in found and "mon" not in found
    # The same for a club run on the day before the long run, as long as a day is free that is
    # not beside the key session either: on five days there is none.
    before = Events(moments=_every_week(5, "run", 90, "moderate"))
    for days, on_day in ((7, "thu"), (5, "sun")):
        module, season = _laid(*HALF_PLAN[:3], days, 20, before)
        assert module.faults(*_tools(), season) == []
        assert {d for w in season["weeks"] for d in _roles(w, "long")} == {on_day}
    # A short one is no long day: the long run stays beside it.
    short = Events(moments=_every_week(6, "run", 30, "moderate"))
    assert "sat" in [d for w in _laid(*HALF_PLAN, short)[1]["weeks"] for d in _roles(w, "long")]


@pytest.mark.parametrize(("goal", "css"), [("750m", 170.0), ("1500m", None), ("5k_swim", 100.0)])
def test_a_hard_club_swim_puts_no_race_pace_in_the_long_swim(goal, css):
    """A long swim has no race pace in it: what the club leaves no day for is named."""
    kb, base = _tools()
    who = replace(_who(goal, "runs weekly", 5), css=css)
    club = replace(who, events=Events(moments=_every_week(1, "swim", 75, "hard")))
    plain, season = (
        plan_templates.season(kb, base, "css", goal, "small", weeks=16, start=x)
        for x in (who, club)
    )
    assert plan_templates.faults(kb, base, season) == [] == unnamed(plain, season)
    longs = [s for w in season["weeks"] for s in w["sessions"] if s["role"] == "long"]
    assert longs and not any("reps" in s["params"] for s in longs)


@pytest.mark.parametrize("minutes", [45, 60])
@pytest.mark.parametrize("method", ["coggan", "pyramidal", "friel"])
def test_a_short_club_ride_leaves_a_gran_fondo_its_long_ride(method, minutes):
    """It stands for a much longer easy ride: what that had more goes in one easy ride, or the
    week shrinks and the long ride with it."""
    who = (method, "gran_fondo", "trains", 5, 18)
    module, plain = _laid(*who, Events())
    _, season = _laid(*who, Events(moments=_every_week(3, "ride", minutes, "easy", 18)))
    assert season["size"] == "small" and module.faults(*_tools(), season) == []
    assert module.outlook(*_tools(), season)["state"] != "not_enough"
    was, now = _minutes(module, plain), _minutes(module, season)
    assert all(now[left] <= was[left] + minutes for left in was)


@pytest.mark.parametrize("goal", ["750m", "1500m", "3800m", "5k_swim"])
@pytest.mark.parametrize("minutes", [60, 90])
def test_a_club_swim_is_never_the_long_swim(goal, minutes):
    """How far it goes without a stop is not known, and that is what the goal asks."""
    who = ("css", goal, "trains", 3, 18)
    club = Events(moments=_every_week(3, "swim", minutes, "easy", 18))
    module, season = _laid(*who, club)
    assert module.faults(*_tools(), season) == []
    assert module.outlook(*_tools(), season)["state"] != "not_enough"


@pytest.mark.parametrize(("minutes", "css"), [(75, 170.0), (150, None)])
def test_a_long_swim_beside_a_club_swim_does_not_make_the_week_grow_too_fast(minutes, css):
    """The shortest long swim lasts longer than the few minutes that the club leaves."""
    kb, base = _tools()
    club = Events(moments=_every_week(3, "swim", minutes, "moderate", 20))
    who = replace(_who("750m", "never ran", 3), css=css, events=club)
    season = plan_templates.season(kb, base, "css", "750m", "small", weeks=20, start=who)
    assert plan_templates.faults(kb, base, season) == []


@pytest.mark.parametrize("day", [3, 5])
def test_a_long_run_stays_on_the_day_the_athlete_chose(day):
    """Also beside a long club run: only the plan's own choice makes way for that."""
    club = Events(moments=_every_week(day, "run", 90, "moderate"))
    for wished, long in (("fri", {"fri"}), ("", None)):
        who = replace(_who("half", "trains", 7), events=club, long_day=wished)
        season = plan_templates.season(*_tools(), "pyramidal", "half", "small", weeks=20, start=who)
        assert plan_templates.faults(*_tools(), season) == []
        found = {d for w in season["weeks"] for d in _roles(w, "long")}
        assert found == long if long else "fri" not in found


@pytest.mark.parametrize(
    ("method", "goal", "runner", "days", "club", "race"),
    [
        ("pyramidal", "10k", "trains", 7, 0, True),
        ("pyramidal", "5k", "trains", 7, 0, True),
        ("8020", "half", "runs weekly", 5, 60, False),
        ("friel", "gran_fondo", "never ran", 5, 60, False),
        ("coggan", "gran_fondo", "runs weekly", 5, 90, True),
        ("css", "1500m", "trains", 5, 60, True),
    ],
)
def test_a_season_done_as_planned_stays_as_it_was(method, goal, runner, days, club, race):
    """Given back with its own first weeks as done, nothing after them changes."""
    kb, base = _tools()
    sport, asked = kb["goals"][goal]["sport"], kb["goals"][goal]["race"]
    method_now = plan_templates.measured(kb, base, sport, plan_templates.FEEL, asked)
    found = _races((42, "B", "run", 10)) if race else ()
    for day, load in itertools.product((1, 3, 5), ("easy", "moderate")):
        mine = tuple(m for m in _every_week(day, sport, club, load, 18) if m.day != -42)
        events = Events(moments=mine if club else ())
        who = replace(_who(goal, runner, days, found), events=events)
        names = (method, goal, plan_templates.size_for(kb, goal, who))
        first = plan_templates.season(kb, base, *names, weeks=18, start=who)
        for behind in (2, 5, 9):
            done = [
                [
                    {**s, "did": plan_templates._session(method_now, s)}
                    for s in week["sessions"]
                    if s["role"] != "strength"
                ]
                for week in first["weeks"][:behind]
            ]
            again = plan_templates.season(kb, base, *names, weeks=18, start=who, done=done)
            for was, now in zip(first["weeks"][behind:], again["weeks"][behind:], strict=True):
                assert now["sessions"] == was["sessions"], (day, load, behind, was["to_race"])


@pytest.mark.parametrize(
    ("goal", "runner", "days", "weeks", "clubs", "minutes"),
    [
        ("full", "runs weekly", 5, 30, (2, 6), 150),
        ("olympic_tri", "trains", 5, 20, (2, 6), 150),
        ("half_tri", "trains", 7, 20, (2,), 120),
    ],
)
def test_a_triathlon_done_as_planned_stays_as_it_was(goal, runner, days, weeks, clubs, minutes):
    """Also beside hard club rides: what those cost is read from the season from the start."""
    club = tuple(m for day in clubs for m in _every_week(day, "ride", minutes, "hard", weeks))
    who = replace(_who(goal, runner, days), events=Events(moments=club))
    kb, base = _tools()
    player = replay.Replay(kb, base, ("friel", goal, triathlon_templates.size_for(kb, goal, who)))
    first = player.look(weeks, who, [])
    for behind in (2, 7, 12):
        done = [
            [
                {**s, "did": s.get("did") or player.session(s, who)[1]}
                for s in week["sessions"]
                if s["role"] != "strength"
            ]
            for week in first["weeks"][:behind]
        ]
        again = player.look(weeks, who, done)
        for was, now in zip(first["weeks"][behind:], again["weeks"][behind:], strict=True):
            assert now["sessions"] == was["sessions"], (behind, was["to_race"])


@pytest.mark.parametrize(
    ("goal", "runner", "days", "weeks", "race", "away", "club"),
    [
        ("olympic_tri", "trains", 5, 20, (43, "B", "triathlon", 51.5), 7, (2, "ride", 120, "easy")),
        ("half_tri", "trains", 7, 20, (43, "B", "run", 30.0), 4, (2, "run", 60, "moderate")),
        ("full", "experienced", 7, 24, (43, "B", "run", 42.2), 13, (3, "run", 120, "hard")),
    ],
)
def test_a_triathlon_with_a_long_race_and_a_club_training_stays_as_it_was(
    goal, runner, days, weeks, race, away, club
):
    """The easy week after that race is in the season from the start too, so what the club
    training takes is read from the same weeks at the first look and at every later one."""
    off = frozenset(range(-7 * away + 1, -7 * away + 4))
    events = Events(off=off, moments=_every_week(*club, weeks))
    who = replace(_who(goal, runner, days), races=_races(race), events=events)
    kb, base = _tools()
    player = replay.Replay(kb, base, ("friel", goal, triathlon_templates.size_for(kb, goal, who)))
    first = player.look(weeks, who, [])
    for behind in (2, 8):
        weeks_done = first["weeks"][:behind]
        done = [
            [
                {**s, "did": s.get("did") or player.session(s, who)[1]}
                for s in week["sessions"]
                if s["role"] != "strength"
            ]
            for week in weeks_done
        ]
        kept = tuple((w["to_race"], w["kind"] == "recovery") for w in weeks_done)
        again = player.look(weeks, replace(who, events=replace(events, behind=kept)), done)
        for was, now in zip(first["weeks"][behind:], again["weeks"][behind:], strict=True):
            assert now["sessions"] == was["sessions"], (behind, was["to_race"])


def test_a_race_new_in_the_running_week_names_the_long_run_it_takes(runtime, on):
    _trained(runtime)
    _settings(runtime, **HALF)
    _apply(runtime)
    _run_as_planned(runtime, NOW)
    monday = NOW - timedelta(days=NOW.weekday())
    sunday = monday + timedelta(days=6)
    assert [r for r in _rows(runtime) if r["date"] == sunday and r["sport"] == "Run"]
    assert not _notes(_apply(runtime, NOW, whole=True), "incomplete")
    add_race(runtime.engine, "Made-up Run", sunday, "B", distance_m=10000.0)
    out = _apply(runtime, NOW, whole=True)
    assert not [r for r in _rows(runtime) if r["date"] == sunday and r["sport"] == "Run"]
    here = [n for n in _notes(out, "incomplete") if monday.isoformat() in n["weeks"]]
    assert [(n["role"], n["why"]) for n in here] == [("long", "race")]


@pytest.mark.parametrize(
    ("goal", "run", "days", "weeks", "off", "club"),
    [
        ("olympic_tri", "trains", 5, 20, (9, 4), False),  # the long swim was a few seconds too long
        ("olympic_tri", "experienced", 7, 18, (13,), True),  # the brick made way for the club run
        ("full", "experienced", 7, 18, (15,), True),  # and the long swim
        ("marathon", "experienced", 7, 18, (8,), False),  # the last recovery week came early
    ],
)
def test_a_week_off_costs_no_long_swim_brick_or_long_run(goal, run, days, weeks, off, club):
    """What the season has without the week off it keeps with it: in the same week, or in the
    week beside it."""
    kb, base = _tools()
    moments = _every_week(1, "run", 75, "easy", weeks) if club else ()
    away = frozenset(n for left in off for n in range(-7 * left, -7 * left + 7))
    who = replace(_who(goal, run, days), events=Events(off=away, moments=moments))
    module: Any = plan_templates if goal == "marathon" else triathlon_templates
    size = module.size_for(kb, goal, who)
    if goal == "marathon":
        season = module.season(kb, base, "pyramidal", goal, size, weeks=weeks, start=who)
    else:
        season = module.season(kb, base, "friel", goal, size, weeks=weeks, athlete=who)
    assert module.outlook(kb, base, season)["reasons"] == []
