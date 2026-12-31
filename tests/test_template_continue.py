"""What a second review of the plan templates found: room before the race, a season that follows
what was really done, and starts and lengths that are out of the ordinary."""

from __future__ import annotations

import copy
from functools import cache

import pytest
import template_replay as replay

from vibesynergy.query import plan_templates, triathlon_templates, workout_method
from vibesynergy.query.plan_templates import DAYS, STRENGTH, Start
from vibesynergy.query.triathlon_templates import SPORTS, Athlete

TEN = ("pyramidal", "10k", "middle")
FULL = ("friel", "full", "middle")
FIT = {
    "swim": Start(longest=70, week=150, quality=15),
    "ride": Start(longest=200, week=400, quality=40),
    "run": Start(longest=100, week=240, quality=25),
}


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


def _module(names):
    return triathlon_templates if names[1] == "full" else plan_templates


def _season(names, weeks=None, start=None, done=()):
    who = {"athlete" if names[1] == "full" else "start": start}
    return _module(names).season(*_tools(), *names, weeks=weeks, done=done, **who)


def _faults(names, found):
    return _module(names).faults(*_tools(), found)


def _state(names, found):
    return _module(names).outlook(*_tools(), found)["state"]


def _card(names, found):
    return _module(names).card(*_tools(), found)


def _done(names, start, found, count, change=lambda n, s, x: x):
    """The first ``count`` weeks as done; ``change`` says what a session really held."""
    player = replay.Replay(*_tools(), names)
    out = []
    for n, week in enumerate(found["weeks"][:count]):
        runs = [s for s in week["sessions"] if s["role"] != STRENGTH]
        held = [(s, change(n, s, player.session(s, start)[1])) for s in runs]
        out.append([{**s, "did": x} for s, x in held if x])
    return out


def _easy(x):
    """The same minutes, all of them easy."""
    return {k: v if k in ("minutes", "load", "metres") else 0.0 for k, v in x.items()}


def _week(found, left):
    return next(w for w in found["weeks"] if w["to_race"] == left)


# --- room before the race --------------------------------------------------------------------


def _in_front(found, race_day):
    """The sessions less than 48 hours before the race."""
    race = DAYS.index(race_day)
    return [
        s
        for w in found["weeks"]
        for s in w["sessions"]
        if 0 <= 7 * w["to_race"] + race - DAYS.index(s["day"]) < 2
    ]


def test_a_key_session_and_strength_keep_away_from_the_race():
    start = Start(100, 300, 30, days=("mon", "tue", "wed", "sun"), long_day="tue", race_day="mon")
    found = _season(TEN, 14, start)
    assert _faults(TEN, found) == []
    assert not any(s["role"] in ("key", "test", STRENGTH) for s in _in_front(found, "mon"))
    last = _week(found, 1)["sessions"]
    assert {"key", STRENGTH} <= {s["role"] for s in last}  # it moves, it does not go


@pytest.mark.parametrize("race_day", DAYS)
@pytest.mark.parametrize("long_day", DAYS)
@pytest.mark.parametrize("goal", ["5k", "10k", "half", "marathon"])
def test_no_race_day_has_hard_work_in_front_of_it(goal, long_day, race_day):
    names = ("pyramidal", goal, "middle")
    for days in ((), DAYS, ("mon", "wed", "fri", "sun"), ("sat", "sun", "tue")):
        start = Start(90, 280, 25, days=days, long_day=long_day, race_day=race_day)
        found = _season(names, 9, start)
        assert _faults(names, found) == []
        held = [s for s in _in_front(found, race_day) if s["template"] != "run_strides"]
        assert all(s["template"] in ("run_easy", "run_long") for s in held)


@pytest.mark.parametrize("race_day", DAYS)
def test_no_race_day_has_hard_work_in_front_of_it_in_three_sports(race_day):
    for days in ((), ("mon", "tue", "wed", "fri", "sun")):
        found = _season(FULL, 12, Athlete(sports=FIT, days=days, race_day=race_day))
        assert _faults(FULL, found) == []
        assert not any(
            s["role"] in ("key", "test", "css", STRENGTH) for s in _in_front(found, race_day)
        )


@pytest.mark.parametrize("names", [TEN, FULL])
def test_the_check_sees_what_is_too_close_to_the_race(names):
    found = _season(names)
    tired = {"day": "sat", "role": STRENGTH, "rank": 5, "template": "strength_sm", "params": {}}
    _week(found, 0)["sessions"].append({**tired, "sport": ""})
    assert any("before the race" in f for f in _faults(names, found))
    found = _season(names)
    key = next(s for s in _week(found, 0)["sessions"] if s["role"] == "key")
    key["day"] = "sat"
    assert any("before the race" in f for f in _faults(names, found))


# --- the week after a week that is done ------------------------------------------------------


def test_the_first_week_respects_the_last_hard_day_that_was_done():
    start = Start(60, 220, 16, days=("mon", "wed", "fri", "sun"), long_day="wed")
    found = _season(TEN, 14, start)
    done = _done(TEN, start, found, 3)
    assert {s["day"] for s in done[2] if s["role"] == "key"} == {"mon"}
    swap = {"mon": "sun", "sun": "mon"}
    done[2] = [{**s, "day": swap.get(s["day"], s["day"])} for s in done[2]]
    done[2].sort(key=lambda s: DAYS.index(s["day"]))
    after = _season(TEN, 14, start, done)
    assert _faults(TEN, after) == []
    assert not any(s["day"] == "mon" and s["role"] == "key" for s in after["weeks"][3]["sessions"])


@pytest.mark.parametrize("day", DAYS)
@pytest.mark.parametrize("goal", ["5k", "10k", "half", "marathon"])
def test_a_long_or_hard_day_can_have_been_any_day(goal, day):
    names, start = ("pyramidal", goal, "large"), Start(110, 400, 35)
    found = _season(names, 14, start)
    for count in (3, 6, 12, 13):
        done = _done(names, start, found, count)
        hard = max(done[-1], key=lambda s: s["did"]["minutes"])
        hard["day"] = day
        done[-1] = [s for s in done[-1] if s is hard or s["day"] != day]
        assert _faults(names, _season(names, 14, start, done)) == []


# --- doing more ------------------------------------------------------------------------------


def _not_more(names, whole, after, count):
    for a, b in zip(_card(names, whole)[count:], _card(names, after)[count:], strict=True):
        if b["kind"] == "load":
            continue
        parts = (
            [(a, b)] if "sports" not in a else [(a["sports"][s], b["sports"][s]) for s in SPORTS]
        )
        for before, now in parts:
            for key in ("minutes", "longest", "work"):
                assert now[key] <= before[key] + 1e-6, (b["to_race"], key)


@pytest.mark.parametrize("week", [2, 24])
def test_one_long_ride_too_long_changes_no_recovery_and_no_taper(week):
    who = Athlete(sports={**FIT, "ride": Start(150, 300, 30), "run": Start(75, 160, 20)})
    whole = _season(FULL, 28, who)

    def longer(n, s, x):
        more = n == week and s["role"] == "long" and s["sport"] == "ride"
        return {k: 1.25 * v for k, v in x.items()} if more else x

    after = _season(FULL, 28, who, _done(FULL, who, whole, week + 1, longer))
    _not_more(FULL, whole, after, week + 1)


@pytest.mark.parametrize(
    ("names", "start"),
    [
        (TEN, Start(55, 200, 10)),
        (("pyramidal", "half", "small"), Start(40, 120, 5)),
        (("pyramidal", "10k", "small"), Start(20, 60)),
        (FULL, Athlete(sports=FIT)),
        (("friel", "full", "small"), Athlete()),
    ],
)
@pytest.mark.parametrize("share", [1.25, 1.6])
def test_who_does_more_gets_no_heavier_recovery_or_taper(names, start, share):
    whole = _season(names, 20, start)
    for count in (3, 7, 15, 18):
        done = _done(
            names, start, whole, count, lambda n, s, x: {k: share * v for k, v in x.items()}
        )
        after = _season(names, 20, start, done)
        _not_more(names, whole, after, count)


# --- bricks and key sessions that were not what they were meant to be ------------------------


def _bricks(change):
    who = Athlete(sports=FIT)
    whole = _season(FULL, 20, who)
    done = [change(week) for week in _done(FULL, who, whole, 18)]
    after = _season(FULL, 20, who, done)
    return sum(r["brick"] for r in _card(FULL, after)), _state(FULL, after)


def _runs_first(week):
    return sorted(week, key=lambda s: (DAYS.index(s["day"]), s["role"] != "brick"))


def _easy_after(week):
    return [{**s, "did": _easy(s["did"])} if s["role"] == "brick" else s for s in week]


def test_only_a_ride_and_then_a_run_with_race_effort_is_a_brick():
    assert _bricks(lambda week: week) == (3, "on_course")
    assert _bricks(_runs_first) == (0, "not_enough")
    assert _bricks(_easy_after) == (0, "not_enough")
    assert _bricks(lambda week: [s for s in week if s["role"] != "brick"])[0] == 0


def test_the_check_sees_a_brick_without_race_effort_or_the_wrong_way_round():
    found = _season(FULL)
    for week in found["weeks"]:
        for s in week["sessions"]:
            if s["template"] == "run_brick_race":
                s.update(template="run_brick", params={"minutes": s["params"]["minutes"]})
    assert "0 long bricks" in _faults(FULL, found)
    found = _season(FULL)
    _week(found, 6)["sessions"] = _runs_first(_week(found, 6)["sessions"])
    faults = _faults(FULL, found)
    assert "2 long bricks" in faults
    assert any("does not start on the bike" in f for f in faults)


def test_a_key_session_done_easy_comes_back():
    start = Start(60, 220, 16)
    whole = _season(TEN, 14, start)
    first = next(s for s in whole["weeks"][0]["sessions"] if s["role"] == "key")

    def after(part):
        def change(n, s, x):
            return part(x) if s["role"] == "key" else x

        return _season(TEN, 14, start, _done(TEN, start, whole, 1, change))

    def key(found):
        week = next(w for w in found["weeks"][1:] if w["kind"] == "load")
        return next(s for s in week["sessions"] if s["role"] == "key")

    assert key(after(_easy))["params"] == key(after(lambda x: None))["params"] == first["params"]
    assert key(after(lambda x: x)) == key(whole)
    most = {"work": 0.8, "minutes": 0.8}
    assert (
        key(after(lambda x: {k: v * most.get(k, 1) for k, v in x.items()}))["template"]
        == (key(whole)["template"])
    )


def test_a_key_session_done_easy_comes_back_in_three_sports():
    sports = {**FIT, "ride": Start(200, 400, 20), "run": Start(100, 240, 10)}
    who = Athlete(sports=sports)
    whole = _season(FULL, 28, who)

    def at(part):
        def change(n, s, x):
            return part(x) if s["role"] == "key" else x

        after = _season(FULL, 28, who, _done(FULL, who, whole, 2, change))
        return [
            (s["template"], *s["params"].values())
            for w in after["weeks"][2:]
            for s in w["sessions"]
            if s["role"] == "key" and w["phase"] == "base"
        ]

    assert at(_easy) == at(lambda x: None) != at(lambda x: x)


# --- unusual starts --------------------------------------------------------------------------


@pytest.mark.parametrize(("longest", "week"), [(95, 60), (70, 40), (150, 90), (60, 45)])
@pytest.mark.parametrize("weeks", [14, 28, 52])
def test_one_long_run_does_not_eat_the_week(longest, week, weeks):
    names = ("pyramidal", "10k", "small")
    found = _season(names, weeks, Start(longest, week))
    rows = _card(names, found)
    assert _faults(names, found) == []
    assert all(r["sessions"] >= 2 for r in rows[1:-1])
    assert all(r["strides"] for r in rows[:3])  # the introduction starts at once
    assert sum(r["key_work"] for r in rows) > 0
    if weeks > 14:
        assert _state(names, found) == "on_course"


def test_the_long_run_fits_the_goal():
    kb = _tools()[0]
    for size, weeks in (("large", 14), ("large", 28), ("middle", 10)):
        names = ("pyramidal", "10k", size)
        found = _season(names, weeks, Start(180, 300, 30))
        rows = _card(names, found)
        assert _faults(names, found) == [] and _state(names, found) == "on_course"
        top = kb["goals"]["10k"]["sizes"][size]["long_to"]
        assert max(r["longest"] for r in rows) <= top
        assert rows[-2]["longest"] <= 0.8 * top + 2.5


# --- short seasons ---------------------------------------------------------------------------


@pytest.mark.parametrize("size", ["small", "middle", "large"])
@pytest.mark.parametrize("goal", ["5k", "10k", "half", "marathon"])
def test_a_short_season_is_whole_and_says_what_it_misses(goal, size):
    kb, names = _tools()[0], ("pyramidal", goal, size)
    usual = kb["goals"][goal].get("weeks", kb["methods"]["pyramidal"]["weeks"])
    named = ("the longest session is not", "no race pace in the race week")
    for weeks in range(1, usual):
        found = _season(names, weeks)
        assert len(found["weeks"]) == weeks
        faults = _faults(names, found)
        assert all(f.startswith(named) for f in faults), (weeks, faults)
        # Who runs enough for the goal already is on course without any weeks to build.
        first = kb["goals"][goal]["sizes"][size]["week_minutes"][0]
        enough = kb["goals"][goal]["enough"]
        there = first > 2 * enough.get("minutes", enough.get("average"))
        assert weeks > 2 or there or _state(names, found) != "on_course"


def test_every_length_of_a_triathlon_gives_an_answer():
    for size in ("small", "middle", "large"):
        for weeks in (1, 2, 3, 5, 7):
            names = ("friel", "full", size)
            state = _state(names, _season(names, weeks))
            # Seven weeks are tight at the most for who starts at the largest size.
            assert state == ("tight" if (size, weeks) == ("large", 7) else "not_enough")


# --- the readiness window, a slower swimmer, a test that is not wanted -----------------------


def test_only_the_last_eight_weeks_count_for_the_long_swim():
    kb = _tools()[0]
    assert kb["rules"]["enough_weeks"] == 8
    found = _season(FULL)
    for week in found["weeks"]:  # one long swim nine weeks before the race, and one after that
        for s in week["sessions"]:
            if s["sport"] == "swim" and s["role"] == "long":
                far = week["to_race"] in (9, 5)
                s.update(template="swim_continuous", params={"hundreds": 30 if far else 20})
    said = triathlon_templates.outlook(*_tools(), found)
    assert {"code": "continuous", "reached": 1, "wanted": 2} in said["reasons"]


def test_the_replay_swims_at_the_pace_of_the_athlete():
    who = Athlete(sports=FIT, css=150.0)
    player = replay.Replay(*_tools(), FULL)
    s = {"sport": "swim", "role": "css", "template": "swim_css"}
    s["params"] = {"reps": 6, "metres": 100}
    slow, usual = (player.session(s, a)[1]["minutes"] for a in (who, Athlete()))
    assert slow == pytest.approx(38.5, abs=0.1) and usual < 32
    whole = _season(FULL, 20, who)
    for week in player.run(20, who, replay.everything):
        n = 19 - week.left
        assert [w["sessions"] for w in week.season["weeks"][n:]] == [
            w["sessions"] for w in whole["weeks"][n:]
        ]


@pytest.mark.parametrize("size", ["small", "middle", "large"])
def test_what_takes_the_place_of_a_test_is_as_long_as_its_own_sport(size):
    names = ("friel", "full", size)
    kb = _tools()[0]
    never = frozenset({"run_test", "swim_css_test", "ride_ftp_test"})
    found = _season(names, 28, Athlete(sports=FIT, never=never))
    low = kb["goals"]["full"]["sizes"][size]["easy_minutes"]
    held = [
        s
        for w in found["weeks"]
        if w["kind"] == "recovery"
        for s in w["sessions"]
        if s["day"] == "thu" and s["role"] == "easy"
    ]
    assert {s["sport"] for s in held} >= {"run", "ride"}
    for s in held:
        if s["sport"] != "swim":
            assert s["params"]["minutes"] == low[s["sport"]][0]


def test_the_plan_does_not_change_what_it_was_given():
    who = Athlete(sports=FIT)
    whole = _season(FULL, 20, who)
    done = _done(FULL, who, whole, 5, lambda n, s, x: {k: 1.3 * v for k, v in x.items()})
    kept = copy.deepcopy(done)
    assert _season(FULL, 20, who, done)["weeks"][:5]
    assert done == kept


# --- what a third review found ---------------------------------------------------------------


def _loads(names, found):
    return [r for r in _card(names, found) if r["kind"] == "load"]


@pytest.mark.parametrize("weeks", [14, 24])
@pytest.mark.parametrize(
    "now", [(20, None), (25, 6), (30, 20), (10, None), (None, 5), (15, 15), (40, 10)]
)
@pytest.mark.parametrize("days", [(), ("sat", "sun"), ("mon", "wed", "fri")])
def test_a_small_start_grows_with_more_than_one_run_a_week(weeks, now, days):
    names = ("pyramidal", "10k", "small")
    found = _season(names, weeks, Start(*now, days=days))
    rows = _loads(names, found)
    assert _faults(names, found) == []
    assert all(r["sessions"] >= 2 for r in rows)
    assert rows[0]["minutes"] <= 70  # the first steps, as for who does nothing yet
    assert max(r["minutes"] for r in rows) >= (90 if days != ("sat", "sun") else 60)


def test_the_check_sees_a_season_that_stands_still():
    names = ("pyramidal", "10k", "small")
    found = _season(names, 14, Start(30, 80))
    for week in found["weeks"]:
        week["sessions"] = [s for s in week["sessions"] if s["role"] == "long"]
        for s in week["sessions"]:
            s["params"]["minutes"] = 20
    faults = _faults(names, found)
    assert any("only 1 run" in f for f in faults)
    assert "the weeks do not grow" in faults


def test_one_missed_week_does_not_stop_the_growth():
    days = ("mon", "tue", "thu", "fri", "sat", "sun")
    start = Start(110, 226, days=days, long_day="sun", race_day="sat")
    whole = _season(TEN, 23, start)
    done = _done(TEN, start, whole, 4)
    done[3] = []
    after = _season(TEN, 23, start, done)
    most = [max(r["minutes"] for r in _loads(TEN, f)) for f in (whole, after)]
    assert _faults(TEN, after) == [] and most[1] >= 0.95 * most[0]


@pytest.mark.parametrize("minutes", [1.0, 40.0])
def test_a_little_race_pace_in_an_easy_ride_and_run_is_no_brick(minutes):
    def easy(week):
        out = []
        for s in week:
            plain = {"ride_brick": "ride_to_run", "run_brick_race": "run_brick"}
            if s["template"] in plain:
                part = {"pace": minutes, "work": minutes}
                params = {"minutes": s["params"]["minutes"]}
                s = {**s, "template": plain[s["template"]], "params": params}
                s["did"] = {**_easy(s["did"]), **part}
            out.append(s)
        return out

    assert _bricks(easy)[0] == 0


@pytest.mark.parametrize("size", ["small", "middle"])
@pytest.mark.parametrize("weeks", [16, 24])
def test_doing_more_makes_no_heavier_peak_week_in_three_sports(size, weeks):
    names = ("friel", "full", size)
    sports = {"swim": Start(50, 100, 15), "ride": Start(120, 200, 20), "run": Start(55, 110, 20)}
    who = Athlete(sports=sports)
    whole = _season(names, weeks, who)
    for count in (8, weeks - 4):
        done = _done(names, who, whole, count, lambda n, s, x: {k: 1.25 * v for k, v in x.items()})
        _not_more(names, whole, _season(names, weeks, who, done), count)


@pytest.mark.parametrize(
    ("names", "start"),
    [
        (("pyramidal", "half", "small"), Start(56, 154, days=("tue", "thu", "sun"))),
        (("pyramidal", "10k", "small"), Start(30, 80, days=("tue", "sun"))),
        (("pyramidal", "10k", "small"), Start(60, 120, 20, days=("wed", "sun"))),
        (("pyramidal", "half", "small"), Start(70, 150, 20, days=("wed", "sun"))),
    ],
)
def test_the_long_run_is_half_of_the_finished_week(names, start):
    rules = _tools()[0]["rules"]
    found = _season(names, None, start)
    assert _faults(names, found) == []
    for r in _card(names, found):
        most = rules["long_week_share"] * r["minutes"] + rules["long_week_slack_minutes"]
        assert r["long"] <= most + 1e-6


def test_the_check_sees_a_long_run_that_is_too_long():
    found = _season(TEN, None, Start(130, 400, 20))
    week = _week(found, 5)
    long = next(s for s in week["sessions"] if s["role"] == "long")
    long["params"]["minutes"] = 90  # the size asks 80
    assert any("longer than the 80 minutes" in f for f in _faults(TEN, found))
    long["params"]["minutes"] = 80
    kept = {"long", "key"}
    week["sessions"] = [s for s in week["sessions"] if s["role"] in kept]
    assert any("of the week" in f for f in _faults(TEN, found))


@pytest.mark.parametrize("names", [TEN, FULL])
@pytest.mark.parametrize("day", ["sat", "sun"])
def test_the_check_sees_a_session_on_or_after_the_race(names, day):
    start = Start(70, 260, 20, race_day="sat")
    start = Athlete(sports=FIT, race_day="sat") if names is FULL else start
    found = _season(names, 14, start)
    assert _faults(names, found) == []
    easy = {"day": day, "role": "easy", "rank": 3, "template": "run_easy", "sport": "run"}
    _week(found, 0)["sessions"].append({**easy, "params": {"minutes": 30}})
    assert any("on or after the race" in f for f in _faults(names, found))
