"""Plan templates (docs/design/plan-templates.md): a season from a method and a goal, its card,
and the same workouts by pace, heart rate, power or feel."""

from __future__ import annotations

import copy

import pytest

from vibesynergy.query import (
    garmin_endurance,
    plan_templates,
    workout_library,
    workout_method,
    workout_model,
)


@pytest.fixture(scope="module")
def kb():
    return plan_templates.load()


@pytest.fixture(scope="module")
def base():
    return workout_method.load(None)


@pytest.fixture(scope="module")
def half(kb, base):
    return plan_templates.season(kb, base, "pyramidal", "half", "middle")


def _workouts(half):
    """Every different endurance workout of the season."""
    found = {}
    for week in half["weeks"]:
        for s in week["sessions"]:
            if s["role"] != "strength":
                found[(s["template"], *sorted(s["params"].items()))] = s
    return list(found.values())


def test_the_half_marathon_breaks_no_rule(kb, base, half):
    assert plan_templates.faults(kb, base, half) == []
    rows = plan_templates.card(kb, base, half)
    assert [r["to_race"] for r in rows] == list(range(15, -1, -1))
    assert [r["to_race"] for r in rows if r["kind"] == "recovery"] == [12, 8, 4]
    assert max(r["long"] for r in rows) == 115


def test_tests_come_rested_and_race_pace_grows(half):
    tests = [w["to_race"] for w in half["weeks"] for s in w["sessions"] if s["role"] == "test"]
    assert tests == [12, 4]
    race = [
        s["params"]["reps"] * s["params"]["work_min"]
        for w in half["weeks"]
        for s in w["sessions"]
        if s["template"] == "run_long_race"
    ]
    assert race == [20, 30, 30]


@pytest.mark.parametrize("weeks", range(10, 21))
def test_other_lengths_hold_the_same_rules_or_say_what_breaks(kb, base, weeks):
    """A shorter run-up may be too short: then the card says so, it never hides it."""
    found = plan_templates.season(kb, base, "pyramidal", "half", "middle", weeks=weeks)
    assert len(found["weeks"]) == weeks
    faults = plan_templates.faults(kb, base, found)
    assert faults == [] or weeks < 16


def _more(kb, change):
    out = copy.deepcopy(kb)
    change(out)
    return out


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda k: k["methods"]["pyramidal"].update(easy_share_week=90), "easy"),
        (lambda k: k["methods"]["pyramidal"].update(hard_days_max=1), "hard days"),
        (lambda k: k["methods"]["pyramidal"]["week"].update(second="wed", easy=["sat"]), "apart"),
        (lambda k: k["goals"]["half"]["sizes"]["middle"].update(long_from=40), "longest session"),
    ],
)
def test_the_check_finds_a_template_that_breaks_a_rule(kb, base, change, said):
    broken = _more(kb, change)
    found = plan_templates.season(broken, base, "pyramidal", "half", "middle")
    assert any(said in f for f in plan_templates.faults(broken, base, found))


@pytest.mark.parametrize("measure", [*plan_templates.MEASURES, plan_templates.FEEL])
def test_every_workout_exists_in_every_measure(kb, base, half, measure):
    """The same steps and minutes; each step has a target of the measure or says how it feels,
    also after the text went to the calendar and back."""
    method = plan_templates.measured(kb, base, "run", measure, "half")
    feel = plan_templates.measured(kb, base, "run", plan_templates.FEEL, "half")
    kind = plan_templates.TARGET.get(measure)
    for s in _workouts(half):
        made = workout_library.render(s["template"], "nl", method, **s["params"])
        plain = workout_library.render(s["template"], "nl", feel, **s["params"])
        assert (made["seconds"], made["name"]) == (plain["seconds"], plain["name"])
        read = workout_model.parse_intervals(made["text"]).steps
        for step, _, _ in plan_templates._pieces(read):
            target = step.get("target") or {}
            assert target.get("type") == kind if target.get("low") else "RPE" in step["cue"]


@pytest.mark.parametrize(
    ("measure", "key"),
    [("pace", "pace.zone"), ("heart_rate", "heart.rate.zone"), ("power", "power.zone")],
)
def test_the_watch_gets_the_target(kb, base, measure, key):
    method = plan_templates.measured(kb, base, "run", measure, "half")
    text = workout_library.render("run_threshold", "nl", method, reps=3, work_min=12)["text"]
    step = workout_model.parse_intervals(text).steps[1]["steps"][0]
    values = {"lthr": 165.0, "threshold_pace": 300.0, "threshold_power": 280.0}
    found = garmin_endurance._target(step, "run", values)
    assert found["targetType"]["workoutTargetTypeKey"] == key
    assert garmin_endurance._target(step, "run", {}) == {}


def test_the_measure_follows_the_wish_then_the_method(kb):
    def choose(have, wanted=""):
        return plan_templates.choose(kb, "pyramidal", "run", have, wanted)

    every = {"lthr": 165, "threshold_pace": 300, "threshold_power": 280}
    assert choose(every) == "heart_rate"
    assert choose(every, "power") == "power"
    assert choose({"threshold_pace": 300}, "power") == "pace"
    assert choose({}) == plan_templates.FEEL


def test_the_workouts_of_the_app_do_not_change(base):
    """Without a template's measure a workout keeps the targets of the workout method."""
    text = workout_library.render("run_easy", "nl", base, minutes=40)["text"]
    assert "Z2 HR" in text


def test_an_unknown_pair_is_named(kb, base):
    with pytest.raises(plan_templates.Unknown):
        plan_templates.season(kb, base, "pyramidal", "half", "huge")
