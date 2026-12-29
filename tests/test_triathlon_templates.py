"""The full triathlon template (docs/design/plan-templates.md): three sports, bricks, and a start
of its own per sport."""

from __future__ import annotations

import copy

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
        assert ride["reps"] >= 2 and rows[left]["pace"] == ride["reps"] * ride["work_min"]


def test_one_test_per_recovery_week_in_turn(kb, base):
    found = _season(kb, base)
    tests = {
        w["to_race"]: [s["sport"] for s in w["sessions"] if s["role"] == "test"]
        for w in found["weeks"]
        if w["kind"] == "recovery"
    }
    assert tests == {24: ["ride"], 20: ["run"], 16: ["swim"], 12: ["ride"], 8: ["run"], 4: ["swim"]}


# --- what the check sees ---------------------------------------------------------------------


def test_the_check_sees_race_pace_that_disappeared(kb, base):
    found = _season(kb, base)
    _long_ride(_week(found, 3))["params"].update(work_min=70)  # does not fit: the plain ride
    faults = triathlon_templates.faults(kb, base, found)
    assert any("race pace in the long ride is missing" in f for f in faults)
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
    said = triathlon_templates.outlook(kb, base, found)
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
