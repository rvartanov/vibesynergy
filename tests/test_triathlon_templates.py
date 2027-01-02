"""The full triathlon template (docs/design/plan-templates.md): three sports, bricks, and a start
of its own per sport."""

from __future__ import annotations

import copy
import itertools

import pytest

from vibesynergy.query import (
    garmin_endurance,
    plan_templates,
    triathlon_templates,
    workout_library,
    workout_method,
    workout_model,
)
from vibesynergy.query.plan_templates import DAYS, Start
from vibesynergy.query.triathlon_templates import SPORTS, Athlete

SIZES = ["small", "middle", "large"]


@pytest.fixture(scope="module")
def kb():
    return plan_templates.load()


@pytest.fixture(scope="module")
def base():
    return workout_method.load(None)


def _season(kb, base, size="middle", **more):
    return triathlon_templates.season(kb, base, "friel", "full", size, **more)


def _own(kb, base, weeks, athlete):
    size = triathlon_templates.size_for(kb, "full", athlete)
    return _season(kb, base, size, weeks=weeks, athlete=athlete)


def _off(*weeks):
    return frozenset((left, day) for left in weeks for day in DAYS)


def _week(found, left):
    return next(w for w in found["weeks"] if w["to_race"] == left)


def _long_ride(week):
    return next(s for s in week["sessions"] if s["sport"] == "ride" and s["role"] == "long")


FIT = {
    "swim": Start(longest=70, week=150, quality=15),
    "ride": Start(longest=200, week=400, quality=40),
    "run": Start(longest=100, week=240, quality=25),
}
CYCLIST = {
    "swim": Start(longest=40, week=80),
    "ride": Start(longest=300, week=600, quality=40),
    "run": Start(longest=30, week=60),
}


@pytest.mark.parametrize("size", SIZES)
def test_every_size_is_a_template_without_a_fault(kb, base, size):
    found = _season(kb, base, size)
    assert triathlon_templates.faults(kb, base, found) == []
    assert triathlon_templates.outlook(kb, base, found) == {"state": "on_course", "reasons": []}


def test_the_hours_fit_the_sizes(kb, base):
    most = [
        max(r["minutes"] for r in triathlon_templates.card(kb, base, _season(kb, base, s))) / 60
        for s in SIZES
    ]
    assert 10 <= most[0] <= 12 <= most[1] <= 14.5 <= most[2] <= 18


@pytest.mark.parametrize("size", SIZES)
def test_the_long_ride_and_the_long_run_take_turns(kb, base, size):
    """Never a long day on both days of a weekend, and both reach what the goal asks."""
    rules = kb["rules"]
    rows = triathlon_templates.card(kb, base, _season(kb, base, size))
    for r in rows:
        ride, run = (r["sports"][s]["longest"] for s in ("ride", "run"))
        assert ride < rules["long_day_ride_minutes"] or run < rules["long_day_run_minutes"]
        assert len(r["long_days"]) <= 1


@pytest.mark.parametrize("size", SIZES)
def test_the_last_long_rides_hold_race_pace_and_a_run(kb, base, size):
    found = _season(kb, base, size)
    rows = {r["to_race"]: r for r in triathlon_templates.card(kb, base, found)}
    assert [left for left, r in rows.items() if r["brick"]] == [9, 6, 3]
    for left in (9, 6, 3):
        ride = _long_ride(_week(found, left))["params"]
        run = next(s for s in _week(found, left)["sessions"] if s["role"] == "brick")
        assert run["template"] == "run_brick_race"
        paced = ride["reps"] * ride["work_min"] + run["params"]["block_minutes"]
        assert ride["reps"] >= 2 and rows[left]["pace"] == paced


def _tests(found):
    return {
        w["to_race"]: [s["sport"] for s in w["sessions"] if s["role"] == "test"]
        for w in found["weeks"]
        if any(s["role"] == "test" for s in w["sessions"])
    }


@pytest.mark.parametrize("size", SIZES)
def test_no_sport_waits_longer_for_a_test_than_its_own_rule(kb, base, size):
    """The swim test comes every eight weeks, a run and a ride test every twelve; two in one
    recovery week are never on the same day or the next."""
    found, limits = _season(kb, base, size), kb["methods"]["friel"]["test_weeks"]
    tests, first = _tests(found), found["weeks"][0]["to_race"]
    for sport, most in limits.items():
        weeks = [first, *(left for left, held in tests.items() if sport in held), 0]
        assert max(a - b for a, b in itertools.pairwise(weeks)) <= most, sport
    for left in tests:
        week = _week(found, left)
        days = [DAYS.index(s["day"]) for s in week["sessions"] if s["role"] == "test"]
        assert week["kind"] == "recovery" and len(days) <= 2
        assert all(b - a > 1 for a, b in itertools.pairwise(sorted(days)))


@pytest.mark.parametrize("size", SIZES)
def test_the_swimming_grows_to_the_distance_of_the_race(kb, base, size):
    """Three swims a week in the build, and 3800 m without a stop before the taper, in steps of
    at most a fifth once it is further than what is enough."""
    found, goal = _season(kb, base, size), kb["goals"]["full"]
    assert triathlon_templates.short_of_aim(kb, base, found) == {}
    rows = triathlon_templates.card(kb, base, found)
    swims = [(r["to_race"], r["continuous"]) for r in rows if r["continuous"]]
    assert next(left for left, far in swims if far >= 3800) >= goal["taper_weeks"]
    far = [x for _, x in swims if x >= goal["enough"]["continuous"][1]]
    assert all(b <= 1.2 * a for a, b in itertools.pairwise(far))


def test_a_week_without_room_holds_what_is_enough_to_swim(kb, base):
    lean = Athlete(sports=FIT, lean=frozenset(range(40)))
    found = _own(kb, base, 28, lean)
    assert triathlon_templates.short_of_aim(kb, base, found)
    assert triathlon_templates.outlook(kb, base, found)["state"] == "on_course"


@pytest.mark.parametrize("goal", ["full", "half_tri", "olympic_tri", "sprint_tri"])
@pytest.mark.parametrize("days", [4, 5, 7])
def test_more_swimming_takes_nothing_from_the_other_sports(kb, base, goal, days):
    """A week with the swimming the plan aims for holds no less riding, running or strength than
    the same week with what is enough."""
    on = {4: ("tue", "thu", "sat", "sun"), 5: ("tue", "wed", "fri", "sat", "sun"), 7: ()}[days]
    size = triathlon_templates.size_for(kb, goal, Athlete(sports=FIT))
    more, enough = (
        triathlon_templates.card(
            kb,
            base,
            triathlon_templates.season(
                kb, base, "friel", goal, size, athlete=Athlete(sports=FIT, days=on, lean=lean)
            ),
        )
        for lean in (frozenset(), frozenset(range(40)))
    )
    for sport in ("ride", "run"):
        was, now = (sum(r["sports"][sport]["minutes"] for r in rows) for rows in (enough, more))
        assert now >= 0.99 * was, sport
    assert sum(r["strength"] for r in more) >= sum(r["strength"] for r in enough)


def test_a_plan_stored_before_the_aims_keeps_one_test_a_week_in_turn(kb, base):
    old = triathlon_templates.before_aims(kb, "friel", "full")
    assert "aim" in kb["goals"]["full"] and "aim" not in old["goals"]["full"]
    tests = _tests(_season(old, base))
    assert tests == {24: ["ride"], 20: ["run"], 16: ["swim"], 12: ["ride"], 8: ["run"], 4: ["swim"]}


# --- what the check sees ---------------------------------------------------------------------


def test_the_check_sees_race_pace_that_disappeared(kb, base):
    found = _season(kb, base)
    _long_ride(_week(found, 3))["params"].update(work_min=70)  # does not fit: the plain ride
    faults = triathlon_templates.faults(kb, base, found)
    assert any("race pace of a brick is missing" in f for f in faults)
    assert "2 long bricks" in faults


def test_the_check_sees_half_a_brick(kb, base):
    found = _season(kb, base)
    week = _week(found, 6)
    week["sessions"] = [s for s in week["sessions"] if s["role"] != "brick"]
    faults = triathlon_templates.faults(kb, base, found)
    assert "6 weeks to go: half a brick" in faults


def test_the_check_sees_hard_work_spread_over_two_sports(kb, base):
    """Ten minutes in each of two sports on one day are one hard day."""
    found = _season(kb, base)
    week = _week(found, 7)
    for sport, ident in (("ride", "ride_sweetspot"), ("run", "run_threshold")):
        s = next(s for s in week["sessions"] if s["sport"] == sport and s["role"] == "easy")
        s.update(day="fri", template=ident, params={"reps": 2, "work_min": 5})
    rows = triathlon_templates.card(kb, base, found)
    assert next(r for r in rows if r["to_race"] == 7)["hard_days"] == [1, 4]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda s: s.update(day="wed"), "twice swim on wed"),
        (lambda s: s.update(day="mon"), "no day without training"),
    ],
)
def test_the_check_sees_a_day_that_is_too_full(kb, base, change, said):
    found = _season(kb, base)
    week = _week(found, 7)
    change(next(s for s in week["sessions"] if s["template"] == "swim_technique"))
    assert any(said in f for f in triathlon_templates.faults(kb, base, found))


def test_the_check_sees_values_that_do_not_add_up(kb, base):
    broken = copy.deepcopy(kb)
    broken["goals"]["full"]["sizes"]["middle"]["ride"] = [60, 315]
    broken["goals"]["full"]["taper_weeks"] = 3
    broken["methods"]["friel"]["weeks"] = 12
    found = _season(broken, base)
    assert any(f.startswith("not enough") for f in triathlon_templates.faults(broken, base, found))


# --- the athlete's own start -----------------------------------------------------------------


@pytest.mark.parametrize("sports", [{}, FIT, CYCLIST], ids=["unknown", "fit", "cyclist"])
@pytest.mark.parametrize("weeks", [8, 20, 28])
@pytest.mark.parametrize("days", [(), ("sat", "sun"), ("mon", "tue", "wed", "fri", "sun")])
@pytest.mark.parametrize(
    "off", [{}, {"run": (7, 6, 5)}, {"ride": (6, 5, 4, 3)}, dict.fromkeys(SPORTS, (5, 4, 3, 2, 1))]
)
def test_no_start_breaks_a_rule(kb, base, sports, weeks, days, off):
    given = {}
    for sport in SPORTS:
        now = sports.get(sport, Start())
        given[sport] = Start(now.longest, now.week, now.quality, off=_off(*off.get(sport, ())))
    found = _own(kb, base, weeks, Athlete(sports=given, days=days))
    assert triathlon_templates.faults(kb, base, found) == []


def test_each_sport_starts_where_the_athlete_is(kb, base):
    """A strong rider who hardly runs: late on the bike, early in running."""
    found = _own(kb, base, 28, Athlete(sports=CYCLIST))
    rows = triathlon_templates.card(kb, base, found)
    assert rows[0]["sports"]["ride"]["longest"] >= 200
    assert rows[0]["sports"]["run"]["longest"] <= 35
    assert not any(r["sports"]["run"]["work"] for r in rows[:3])
    assert triathlon_templates.outlook(kb, base, found)["state"] == "on_course"
    # With four weeks less it is the running that comes short.
    less = _own(kb, base, 24, Athlete(sports=CYCLIST))
    said = triathlon_templates.outlook(kb, base, less)
    assert [r["code"] for r in said["reasons"]] == ["run"]


def test_who_is_ready_needs_fewer_weeks(kb, base):
    states = [
        triathlon_templates.outlook(kb, base, _own(kb, base, 14, Athlete(sports=s)))["state"]
        for s in ({}, FIT)
    ]
    assert states == ["not_enough", "on_course"]


def test_missed_weeks_in_one_sport_are_said(kb, base):
    run = Start(100, 240, 25, off=_off(4, 3, 2, 1))
    found = _own(kb, base, 20, Athlete(sports={**FIT, "run": run}))
    said = triathlon_templates.outlook(kb, base, found)
    assert said["state"] == "not_enough"
    assert ("missed", "run") in {(r["code"], r.get("sport")) for r in said["reasons"]}


def test_a_limit_on_running_leaves_no_half_brick(kb, base):
    found = _own(kb, base, 20, Athlete(sports={**FIT, "run": Start(100, 240, 25, off=_off(6))}))
    week = _week(found, 6)
    assert not any(s["sport"] == "run" for s in week["sessions"])
    assert _long_ride(week)["template"] == "ride_long"
    assert week["off"]


def test_what_the_athlete_never_wants_is_replaced(kb, base):
    never = frozenset({"swim_css", "run_test", "ride_long"})
    found = _own(kb, base, 20, Athlete(sports=FIT, never=never))
    used = {s["template"] for w in found["weeks"] for s in w["sessions"]}
    assert not used & {"swim_css", "run_test"}
    assert found["kept"] == ["ride_long"]
    assert triathlon_templates.faults(kb, base, found) == []


def _made(found, week, sport):
    return [s for s in week["sessions"] if s["sport"] == sport]


@pytest.mark.parametrize("weeks", [20, 34])
def test_who_did_nothing_still_grows_in_every_sport(kb, base, weeks):
    """The long ride never pushes the swims out, and the season does not stand still."""
    nothing = {s: Start(longest=20, week=40, quality=0) for s in SPORTS}
    for sports in ({}, nothing):
        found = _own(kb, base, weeks, Athlete(sports=sports))
        assert triathlon_templates.faults(kb, base, found) == []
        for week in found["weeks"]:
            if week["kind"] in ("load", "peak"):
                assert all(_made(found, week, sport) for sport in SPORTS)
        rows = triathlon_templates.card(kb, base, found)
        assert max(r["minutes"] for r in rows) > 2 * rows[0]["minutes"]


def test_the_check_sees_a_sport_that_is_gone(kb, base):
    found = _own(kb, base, 20, Athlete(sports=FIT))
    week = _week(found, 7)
    week["sessions"] = [s for s in week["sessions"] if s["sport"] != "swim"]
    assert "7 weeks to go: no swim" in triathlon_templates.faults(kb, base, found)


def test_a_brick_stays_whole_when_the_week_must_shrink(kb, base):
    sports = {**FIT, "run": Start(longest=30, week=45, quality=0)}
    for weeks in (12, 16, 20):
        for week in _own(kb, base, weeks, Athlete(sports=sports))["weeks"]:
            ride = {s["template"] for s in _made(None, week, "ride")}
            brick = any(s["role"] == "brick" for s in week["sessions"])
            assert brick == bool(ride & {"ride_brick", "ride_to_run"})


@pytest.mark.parametrize("days", [("mon", "wed", "fri"), ("mon", "fri"), ("tue", "thu", "sat")])
def test_a_sport_on_its_own_days_leaves_a_day_without_training(kb, base, days):
    """Swimming only on certain days moves its sessions; none of them takes the last free
    day of the week. What then fits nowhere is left out and named."""
    sports = {
        "swim": Start(longest=60, week=150, quality=10, days=days),
        "ride": Start(longest=150, week=300, quality=30),
        "run": Start(longest=75, week=160, quality=20),
    }
    found = _season(kb, base, "large", athlete=Athlete(sports=sports))
    for week in found["weeks"]:
        assert len({s["day"] for s in week["sessions"]}) < 7, week["to_race"]
        assert all(s["day"] in days for s in week["sessions"] if s["sport"] == "swim")
    assert any(week["dropped"] for week in found["weeks"])
    assert triathlon_templates.faults(kb, base, found) == []


@pytest.mark.parametrize("css", [150, 180, 210, 240])
@pytest.mark.parametrize("swim", [(20, 40), (10, 10), (0, 0)])
def test_a_slow_swimmer_who_swims_little_still_swims(kb, base, css, swim):
    """The shortest technique swim fits whoever swims little and slowly, so there is a swim
    in every week to begin with and to grow from; a start from nothing is said."""
    longest, week = swim
    sports = {
        "swim": Start(longest=longest, week=week),
        "ride": Start(longest=150, week=300, quality=30),
        "run": Start(longest=75, week=160, quality=20),
    }
    found = _own(kb, base, 20, Athlete(sports=sports, css=css))
    rows = triathlon_templates.card(kb, base, found)
    assert all(r["sports"]["swim"]["sessions"] for r in rows)
    assert triathlon_templates.faults(kb, base, found) == []
    said = {
        (r["code"], r.get("sport")) for r in triathlon_templates.outlook(kb, base, found)["reasons"]
    }
    assert (("from_nothing", "swim") in said) == (longest == 0)


@pytest.mark.parametrize("css", [210, 240])
@pytest.mark.parametrize("swim", [(20, 40), (51, 51), (0, 0)])
def test_a_slow_swimmer_grows_to_two_swims(kb, base, css, swim):
    """While two swims do not fit the week, the one there is gets longer: the shortest swim
    every week would keep the plan at one swim for the whole season."""
    sports = {
        "swim": Start(longest=swim[0], week=swim[1]),
        "ride": Start(longest=150, week=300, quality=30),
        "run": Start(longest=75, week=160, quality=20),
    }
    found = _own(kb, base, 30, Athlete(sports=sports, css=css))
    assert triathlon_templates.faults(kb, base, found) == []
    rows = [r["sports"]["swim"] for r in triathlon_templates.card(kb, base, found)]
    assert all(r["sessions"] >= 2 for r in rows[14:25:2])
    assert max(r["minutes"] for r in rows) > 2 * rows[0]["minutes"]
    lacks = {r["code"] for r in triathlon_templates.outlook(kb, base, found)["reasons"]}
    assert lacks <= {"from_nothing"}


@pytest.mark.parametrize("sport", SPORTS)
def test_a_little_training_never_reads_worse_than_none(kb, base, sport):
    fit = {
        "swim": Start(longest=60, week=150, quality=10),
        "ride": Start(longest=150, week=300, quality=30),
        "run": Start(longest=75, week=160, quality=20),
    }
    rank = ["not_enough", "tight", "on_course"]

    def state(minutes, weeks, css):
        own = Start(longest=minutes, week=minutes, quality=0)
        found = _own(kb, base, weeks, Athlete(sports={**fit, sport: own}, css=css))
        return rank.index(triathlon_templates.outlook(kb, base, found)["state"])

    for weeks, css in ((16, 100), (20, 180), (30, 240)):
        found = [state(minutes, weeks, css) for minutes in (0, 10, 25)]
        assert found == sorted(found), (weeks, css)


@pytest.mark.parametrize(
    ("weeks", "sport", "less", "more"),
    [(20, "run", (60, 10), (90, 10)), (12, "ride", (90, 180), (240, 360))],
)
def test_more_training_never_reads_worse_than_less(kb, base, weeks, sport, less, more):
    """Once a long run and little else gave one run a week; a longer ride kept the run short."""
    fit = {
        "swim": Start(longest=60, week=150, quality=10),
        "ride": Start(longest=150, week=300, quality=30),
        "run": Start(longest=75, week=160, quality=20),
    }
    rank = ["not_enough", "tight", "on_course"]

    def state(own):
        found = _own(kb, base, weeks, Athlete(sports={**fit, sport: Start(*own, 0)}, css=100))
        return rank.index(triathlon_templates.outlook(kb, base, found)["state"])

    assert state(less) <= state(more)


SPARSE = {
    "run": [(lo, w) for lo in (0, 20, 45, 70, 120) for w in (0, 15, 30, 60, 120, 300)],
    "ride": [(lo, w) for lo in (0, 30, 90, 150, 240) for w in (0, 30, 60, 120, 300)],
    "swim": [(lo, w) for lo in (0, 15, 30, 60, 90) for w in (0, 15, 30, 60, 150)],
}


@pytest.mark.parametrize("sport", SPORTS)
def test_every_start_in_a_sport_gives_a_plan_without_a_fault(kb, base, sport):
    """Also a longest session above the usual week of that sport: the season holds."""
    fit = {
        "swim": Start(longest=60, week=150, quality=10),
        "ride": Start(longest=150, week=300, quality=30),
        "run": Start(longest=75, week=160, quality=20),
    }
    for longest, week in SPARSE[sport]:
        own = Start(longest=longest, week=week, quality=0)
        found = _own(kb, base, 20, Athlete(sports={**fit, sport: own}))
        assert triathlon_templates.faults(kb, base, found) == [], (longest, week)


def test_strength_counts_as_a_training(kb, base):
    for days in ((), ("tue", "thu", "sat", "sun"), ("tue", "wed", "thu"), DAYS):
        found = _own(kb, base, 20, Athlete(sports=FIT, days=days))
        for week in found["weeks"]:
            used = [s["day"] for s in week["sessions"]]
            assert max(map(used.count, used), default=0) <= 2 and len(set(used)) < 7
    found = _season(kb, base, "large")
    week = _week(found, 7)
    week["sessions"].append({**week["sessions"][-1], "sport": "", "role": "strength", "day": "wed"})
    assert any("3 sessions on wed" in f for f in triathlon_templates.faults(kb, base, found))


def test_the_first_hard_day_keeps_away_from_the_week_before(kb, base):
    days = ("mon", "tue", "wed", "fri", "sun")
    found = _own(kb, base, 20, Athlete(sports=FIT, days=days))
    long = next(s for s in _week(found, 6)["sessions"] if s["day"] == "sun" and s["sport"])
    assert long["role"] in ("long", "brick")
    assert not any(s["day"] == "mon" and s["role"] == "key" for s in _week(found, 5)["sessions"])
    assert triathlon_templates.faults(kb, base, found) == []


def test_every_sport_comes_back_after_a_break(kb, base):
    found = _own(
        kb,
        base,
        20,
        Athlete(sports={s: Start(20, 40, off=_off(*range(14, 9, -1))) for s in SPORTS}),
    )
    for left in (9, 7):
        assert {s["sport"] for s in _week(found, left)["sessions"]} >= set(SPORTS)


def test_a_slower_swimmer_gets_fewer_repeats(kb, base):
    """The same metres take longer: the threshold swim stays below a hard day."""
    reps = {}
    for css in (90.0, 105.0, 150.0):
        found = _own(kb, base, 20, Athlete(sports=FIT, css=css))
        assert triathlon_templates.faults(kb, base, found) == []
        sets = [s for w in found["weeks"] for s in w["sessions"] if s["role"] == "css"]
        reps[css] = max(s["params"]["reps"] for s in sets)
        assert reps[css] * css <= 60 * kb["rules"]["css_most_minutes"]
    assert reps[150.0] < reps[90.0]


def test_the_check_reads_the_steps_and_not_the_name(kb, base):
    found = _season(kb, base)
    key = next(s for s in _week(found, 7)["sessions"] if s["role"] == "key")
    key.update(template="ride_endurance", params={"minutes": 60})
    faults = triathlon_templates.faults(kb, base, found)
    assert "7 weeks to go: a key without hard work" in faults


def test_hard_work_grows_in_steps(kb, base):
    """Who did little hard work does not get a full key session at once."""
    sports = {**FIT, "run": Start(100, 240, quality=5), "ride": Start(200, 400, quality=5)}
    found = _own(kb, base, 20, Athlete(sports=sports))
    rows = triathlon_templates.card(kb, base, found)
    first = {
        s: next(r["sports"][s]["hard"] for r in rows if r["sports"][s]["hard"]) for s in sports
    }
    assert first["run"] <= 20 and first["ride"] <= 30
    key = next(s for s in _week(found, 7)["sessions"] if s["role"] == "key")
    key["params"].update(reps=6)
    faults = triathlon_templates.faults(kb, base, found)
    assert any("hard ride work grows" in f or "hard run work grows" in f for f in faults)


def test_an_unwanted_test_makes_room_for_its_replacement(kb, base):
    tests = {"swim_css_test", "run_test", "ride_ftp_test"}
    found = _own(kb, base, 20, Athlete(sports=FIT, never=frozenset(tests)))
    assert not any(s["role"] == "test" for w in found["weeks"] for s in w["sessions"])
    assert triathlon_templates.faults(kb, base, found) == []
    own = {**FIT, "run": Start(100, 240, 25, never=frozenset({"run_test"}))}
    found = _own(kb, base, 20, Athlete(sports=own))
    assert "run_test" not in {s["template"] for w in found["weeks"] for s in w["sessions"]}


def test_a_missed_key_session_comes_back(kb, base):
    def rides(**more):
        found = _own(kb, base, 20, Athlete(sports={**FIT, "ride": Start(200, 400, 40, **more)}))
        return [
            (s["template"], s["params"]["reps"], s["params"]["work_min"])
            for w in found["weeks"]
            if w["kind"] == "load" and w["phase"] == "build"
            for s in w["sessions"]
            if s["role"] == "key" and s["sport"] == "ride"
        ]

    whole, missed = rides(), rides(off=_off(10))
    assert len(missed) == len(whole) - 1 and missed[0][0] == whole[0][0]


def test_no_week_left_is_named(kb, base):
    for make in (
        lambda: _own(kb, base, 0, Athlete(sports=FIT)),
        lambda: plan_templates.season(kb, base, "pyramidal", "10k", "small", weeks=0),
    ):
        with pytest.raises(plan_templates.Unknown):
            make()


# --- the workouts ----------------------------------------------------------------------------


@pytest.mark.parametrize("measure", ["heart_rate", "power", "feel"])
def test_every_workout_exists_in_every_measure(kb, base, measure):
    """The same length in each measure; a ride never gets a pace, a swim keeps its own target."""
    chosen = {"run": measure, "ride": measure}
    made = triathlon_templates.methods(kb, base, "full", chosen)
    plain = triathlon_templates.methods(kb, base, "full")
    kind = plan_templates.TARGET.get(measure)
    seen = {}
    for size in SIZES:
        for week in _season(kb, base, size)["weeks"]:
            for s in week["sessions"]:
                if s["sport"]:
                    seen[(s["template"], *s["params"].values())] = s
    for s in seen.values():
        one, two = (
            workout_library.render(s["template"], "nl", m[s["sport"]], **s["params"])
            for m in (made, plain)
        )
        assert (one["seconds"], one["name"]) == (two["seconds"], two["name"])
        for step, _, _ in plan_templates._pieces(workout_model.parse_intervals(one["text"]).steps):
            target = step.get("target") or {}
            if s["sport"] == "swim":
                assert target.get("type") in (None, "pace_zone")
            else:
                assert target.get("type") == kind if target.get("low") else "RPE" in step["cue"]


def test_the_watch_gets_the_race_pace_of_the_ride(kb, base):
    params = {"minutes": 315, "reps": 3, "work_min": 40}
    for measure, key in (("power", "power.zone"), ("heart_rate", "heart.rate.zone")):
        method = triathlon_templates.methods(kb, base, "full", {"ride": measure})["ride"]
        steps = plan_templates.build(method, "ride_brick", params)
        race = next(s for s in steps if s.get("effort") == "race")
        target = garmin_endurance._target(race, "ride", {"ftp": 200.0, "lthr": 160.0})
        assert target["targetType"]["workoutTargetTypeKey"] == key


def test_the_measure_follows_the_method_per_sport(kb):
    def choose(sport, have, wanted=""):
        return plan_templates.choose(kb, "friel", sport, have, wanted)

    assert choose("ride", {"ftp": 200, "lthr": 160}) == "power"
    assert choose("ride", {"lthr": 160}, "pace") == "heart_rate"
    assert choose("run", {"ftp": 200, "lthr": 160}) == "heart_rate"
    assert choose("swim", {"lthr": 160}) == plan_templates.FEEL


def test_an_unknown_size_is_named(kb, base):
    with pytest.raises(plan_templates.Unknown):
        _season(kb, base, "huge")
