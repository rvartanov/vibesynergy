"""The sprint, the Olympic distance and the half triathlon (docs/design/plan-templates.md): the
technique of the full distance with the values of each distance."""

from __future__ import annotations

import pytest

from vibesynergy.query import (
    plan_templates,
    triathlon_templates,
    workout_library,
    workout_method,
    workout_model,
)
from vibesynergy.query.plan_templates import DAYS, STRENGTH, Start
from vibesynergy.query.triathlon_templates import SPORTS, Athlete

GOALS = ["sprint_tri", "olympic_tri", "half_tri"]
SIZES = ["small", "middle", "large"]
RANK = ["not_enough", "tight", "on_course"]

# From nothing to experienced.
STARTS = {
    "nothing": {s: Start(longest=0, week=0) for s in SPORTS},
    "little": {
        "swim": Start(longest=20, week=20),
        "ride": Start(longest=45, week=45),
        "run": Start(longest=20, week=40),
    },
    "runner": {
        "swim": Start(longest=0, week=0),
        "ride": Start(longest=30, week=30),
        "run": Start(longest=90, week=200, quality=20),
    },
    "regular": {
        "swim": Start(longest=45, week=80, quality=10),
        "ride": Start(longest=90, week=180, quality=20),
        "run": Start(longest=50, week=110, quality=15),
    },
    "experienced": {
        "swim": Start(longest=70, week=170, quality=20),
        "ride": Start(longest=200, week=420, quality=50),
        "run": Start(longest=100, week=240, quality=35),
    },
}
WEEK = {
    3: ("tue", "thu", "sat"),
    4: ("tue", "thu", "sat", "sun"),
    5: ("mon", "wed", "thu", "sat", "sun"),
    7: DAYS,
}


@pytest.fixture(scope="module")
def kb():
    return plan_templates.load()


@pytest.fixture(scope="module")
def base():
    return workout_method.load(None)


@pytest.fixture(scope="module")
def seasons(kb, base):
    """The nine templates and their cards."""
    out = {}
    for goal in GOALS:
        for size in SIZES:
            found = triathlon_templates.season(kb, base, "friel", goal, size)
            out[goal, size] = (found, triathlon_templates.card(kb, base, found))
    return out


def _own(kb, base, goal, weeks, athlete):
    size = triathlon_templates.size_for(kb, goal, athlete)
    return triathlon_templates.season(kb, base, "friel", goal, size, weeks=weeks, athlete=athlete)


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("size", SIZES)
def test_every_size_is_whole_and_without_a_fault(kb, base, seasons, goal, size):
    found, _ = seasons[goal, size]
    assert triathlon_templates.faults(kb, base, found) == []
    assert triathlon_templates.outlook(kb, base, found) == {"state": "on_course", "reasons": []}


def test_the_hours_follow_the_distance_and_the_size(seasons):
    """The hours of the highest week; those of the Olympic distance and the half lie around what
    recreational triathletes in the studies of the article did."""
    most = {k: max(r["minutes"] for r in rows) / 60 for k, (_, rows) in seasons.items()}
    for size in SIZES:
        assert most["sprint_tri", size] < most["olympic_tri", size] < most["half_tri", size]
    for goal, low, high in (("sprint_tri", 4, 9), ("olympic_tri", 5, 10.5), ("half_tri", 7.5, 13)):
        hours = [most[goal, size] for size in SIZES]
        assert low <= hours[0] < hours[1] < hours[2] <= high, goal


def test_the_work_fits_the_distance(seasons):
    """Short repeats for the sprint, longer ones for a longer race, and more bricks."""
    longest = {
        goal: max(
            s["params"].get("work_min", 0)
            for size in SIZES
            for week in seasons[goal, size][0]["weeks"]
            for s in week["sessions"]
            if s["role"] == "key"
        )
        for goal in GOALS
    }
    assert longest["sprint_tri"] < longest["olympic_tri"] < longest["half_tri"]
    for (goal, _), (_, rows) in seasons.items():
        assert sum(r["brick"] for r in rows) >= 2, goal
        assert rows[-1]["above"] == 0 and rows[-1]["pace"] > 0  # race week: race pace only


def test_race_pace_counts_as_hard_work(kb, base, seasons):
    """It lies around the threshold here, so it may only grow slowly; that of the full distance
    is close to easy and does not count."""
    _, rows = seasons["olympic_tri", "middle"]
    assert all(
        sum(x["hard"] for x in r["sports"].values()) == pytest.approx(r["work"]) for r in rows
    )
    full = triathlon_templates.season(kb, base, "friel", "full", "middle")
    rows = triathlon_templates.card(kb, base, full)
    assert any(sum(x["hard"] for x in r["sports"].values()) < r["work"] - 1 for r in rows)


@pytest.mark.parametrize(
    ("sport", "measure"),
    [("run", "pace"), *((s, m) for s in ("ride", "run") for m in ("heart_rate", "power", "feel"))],
)
def test_a_shorter_race_is_harder_in_every_measure(kb, sport, measure):
    key = "rpe" if measure == "feel" else measure
    race = kb["measures"][sport]["race"]
    values = [race[x][key] for x in ("full", "middle", "olympic", "sprint")]
    assert values == sorted(values) and values[0] < values[-1]


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("measure", ["pace", "heart_rate", "power", "feel"])
def test_every_workout_exists_in_every_measure(kb, base, seasons, goal, measure):
    race = kb["goals"][goal]["race"]
    chosen = {"run": measure, "ride": "feel" if measure == "pace" else measure}
    made = triathlon_templates.methods(kb, base, race, chosen)
    plain = triathlon_templates.methods(kb, base, race)
    seen = {
        (s["template"], *s["params"].values()): s
        for size in SIZES
        for week in seasons[goal, size][0]["weeks"]
        for s in week["sessions"]
        if s["role"] != STRENGTH
    }
    for s in seen.values():
        one, two = (
            workout_library.render(s["template"], "nl", m[s["sport"]], **s["params"])
            for m in (made, plain)
        )
        assert (one["seconds"], one["name"]) == (two["seconds"], two["name"])
        if s["sport"] == "swim":
            continue
        kind = plan_templates.TARGET.get(chosen[s["sport"]])
        for step, _, _ in plan_templates._pieces(workout_model.parse_intervals(one["text"]).steps):
            target = step.get("target") or {}
            assert target.get("type") == kind if target.get("low") else "RPE" in step["cue"]


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("weeks", [6, 9, 13, 20, 28, 40])
def test_every_start_gives_a_plan_without_a_fault(kb, base, goal, weeks):
    """From nothing to experienced and on three to seven days: no rule is broken, and a plan
    that is not on course says what it lacks."""
    for name, sports in STARTS.items():
        for n, days in WEEK.items():
            found = _own(kb, base, goal, weeks, Athlete(sports=sports, days=days, css=130))
            assert triathlon_templates.faults(kb, base, found) == [], (name, n)
            said = triathlon_templates.outlook(kb, base, found)
            assert (said["state"] == "on_course") == (said["reasons"] == []), (name, n)


@pytest.mark.parametrize("goal", GOALS)
def test_who_trains_already_is_on_course_in_the_weeks_of_the_template(kb, base, goal):
    weeks = triathlon_templates.method_for(kb, "friel", goal)["weeks"]
    for name in ("regular", "experienced"):
        found = _own(kb, base, goal, weeks, Athlete(sports=STARTS[name], css=110))
        assert triathlon_templates.outlook(kb, base, found)["state"] == "on_course", name


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("sport", SPORTS)
def test_a_little_training_never_reads_worse_than_none(kb, base, goal, sport):
    def state(minutes, weeks, css):
        own = {**STARTS["regular"], sport: Start(longest=minutes, week=minutes)}
        found = _own(kb, base, goal, weeks, Athlete(sports=own, css=css))
        return RANK.index(triathlon_templates.outlook(kb, base, found)["state"])

    for weeks, css in ((10, 100), (16, 180), (24, 240)):
        found = [state(minutes, weeks, css) for minutes in (0, 10, 25)]
        assert found == sorted(found), (weeks, css)


@pytest.mark.parametrize(("weeks", "more"), [(8, (60, 120)), (16, (60, 10)), (16, (60, 60))])
def test_more_running_never_reads_worse_than_less(kb, base, weeks, more):
    def state(own):
        sports = {
            "swim": Start(longest=60, week=150, quality=10),
            "ride": Start(longest=150, week=300, quality=30),
            "run": Start(*own, 0),
        }
        found = _own(kb, base, "half_tri", weeks, Athlete(sports=sports, css=100))
        return RANK.index(triathlon_templates.outlook(kb, base, found)["state"])

    assert state((45, 10)) <= state(more)


@pytest.mark.parametrize("goal", GOALS)
def test_a_masters_athlete_keeps_the_room_and_the_strength(kb, base, goal):
    """Over 40: two days between hard days, and strength twice a week in the base
    (evidence-masters-athletes, MAST-1 and MAST-2)."""
    assert kb["rules"]["hours_between"] >= 48  # held by `faults`, for every start above
    found = _own(kb, base, goal, 20, Athlete(sports=STARTS["regular"], css=130))
    assert triathlon_templates.faults(kb, base, found) == []
    base_weeks = [w for w in found["weeks"] if (w["kind"], w["phase"]) == ("load", "base")]
    assert base_weeks
    for week in base_weeks:
        assert sum(s["role"] == STRENGTH for s in week["sessions"]) == 2


def test_the_size_follows_where_the_athlete_is(kb):
    for goal in GOALS:
        found = [
            triathlon_templates.size_for(kb, goal, Athlete(sports=STARTS[x]))
            for x in ("nothing", "regular", "experienced")
        ]
        assert found[0] == "small" and found[2] == "large"
        assert [SIZES.index(x) for x in found] == sorted(SIZES.index(x) for x in found)


@pytest.mark.parametrize("goal", GOALS)
def test_the_brick_stays_when_the_week_must_be_lighter(kb, base, goal):
    """Somebody who runs little: the key session gets shorter before the brick loses its run."""
    sports = {**STARTS["regular"], "run": Start(longest=50, week=60)}
    weeks = triathlon_templates.method_for(kb, "friel", goal)["weeks"]
    found = _own(kb, base, goal, weeks, Athlete(sports=sports, css=110))
    rows = triathlon_templates.card(kb, base, found)
    assert triathlon_templates.faults(kb, base, found) == []
    assert sum(r["brick"] for r in rows) == 2
