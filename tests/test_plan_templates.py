"""Plan templates (docs/design/plan-templates.md): a season from a method and a goal, its card,
and the same workouts by pace, heart rate, power or feel."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date

import pytest
from test_recent_start import _activity

from vibesynergy.core import localisation
from vibesynergy.query import (
    garmin_endurance,
    goal_time,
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


def test_hard_days_too_close_together_are_found(kb, base, half):
    close = copy.deepcopy(half)
    week = next(w for w in close["weeks"] if w["to_race"] == 6)
    next(s for s in week["sessions"] if s["template"] == "run_vo2")["day"] = "wed"
    assert any("apart" in f for f in plan_templates.faults(kb, base, close))


@pytest.mark.parametrize("size", ["small", "middle", "large"])
def test_every_size_is_a_template_without_a_fault(kb, base, size):
    found = plan_templates.season(kb, base, "pyramidal", "half", size)
    assert plan_templates.faults(kb, base, found) == []
    assert plan_templates.outlook(kb, base, found)["state"] == "on_course"


def _more(kb, change):
    out = copy.deepcopy(kb)
    change(out)
    return out


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda k: k["methods"]["pyramidal"].update(easy_share_week=90), "easy"),
        (lambda k: k["methods"]["pyramidal"].update(hard_days_max=1), "hard days"),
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


def test_the_length_of_a_run_with_strides_is_the_knowledge_bases(kb, base):
    """A third of the week, at least so many minutes, at most so many above the shortest easy
    run: read from ``[rules] strides``, so another value there gives another run."""

    def strides(rules: dict) -> list[int]:
        start = plan_templates.Start(longest=45, week=150, quality=0)
        size = plan_templates.size_for(rules, "half", start)
        found = plan_templates.season(rules, base, "pyramidal", "half", size, weeks=12, start=start)
        return [
            s["params"]["minutes"]
            for w in found["weeks"]
            for s in w["sessions"]
            if s["template"] == "run_strides"
        ]

    assert kb["rules"]["strides"] == {
        "week_parts": 3,
        "least_minutes": 20,
        "above_easy_minutes": 10,
    }
    now = strides(kb)
    assert now and min(now) >= 20
    longer = copy.deepcopy(kb)
    longer["rules"]["strides"]["least_minutes"] = max(now) + 5
    longer["rules"]["strides"]["above_easy_minutes"] = 60
    assert min(strides(longer)) > min(now)


# --- the athlete's own start -----------------------------------------------------------------


def _own(kb, base, weeks, **start):
    start = plan_templates.Start(**start)
    size = plan_templates.size_for(kb, "half", start)
    return plan_templates.season(kb, base, "pyramidal", "half", size, weeks=weeks, start=start)


def _all_days(*weeks):
    return frozenset((left, day) for left in weeks for day in plan_templates.DAYS)


def _of(found, role):
    return [(w["to_race"], s) for w in found["weeks"] for s in w["sessions"] if s["role"] == role]


@pytest.mark.parametrize("weeks", [4, 8, 12, 20])
@pytest.mark.parametrize("now", [(20, 50, 0), (45, 150, 0), (30, 250, 20), (90, 330, 35)])
@pytest.mark.parametrize(
    "days", [(), ("tue", "thu", "sun"), ("sat", "sun"), ("tue", "wed", "thu"), plan_templates.DAYS]
)
@pytest.mark.parametrize("off", [(), (3,), (7, 6, 5, 4)])
def test_no_start_breaks_a_rule(kb, base, weeks, now, days, off):
    """Whoever starts, on whichever days and with weeks without running: it grows from what
    they did, keeps to their days and stays easy enough. Not enough time is said, not hidden."""
    longest, week, quality = now
    found = _own(
        kb,
        base,
        weeks,
        longest=longest,
        week=week,
        quality=quality,
        days=days,
        off=_all_days(*off),
    )
    assert plan_templates.faults(kb, base, found) == []
    for w in found["weeks"]:
        runs = [s for s in w["sessions"] if s["role"] != "strength"]
        assert not (runs and w["to_race"] in off)
        assert not days or {s["day"] for s in w["sessions"]} <= set(days)


def test_the_size_follows_what_the_athlete_does(kb):
    def size(**start):
        return plan_templates.size_for(kb, "half", plan_templates.Start(**start))

    assert size() == "small"
    assert size(longest=60, week=250) == "middle"
    assert size(longest=60, week=250, days=("tue", "thu", "sun")) == "small"
    assert size(longest=100, week=420) == "large"


def test_an_experienced_athlete_steps_in_later(kb, base):
    """Eight weeks are enough for who already runs far; the work starts where they are."""
    found = _own(kb, base, 8, longest=100, week=330, quality=30)
    assert plan_templates.outlook(kb, base, found)["state"] == "on_course"
    assert _of(found, "long")[0][1]["params"]["minutes"] >= 100
    base_keys = _own(kb, base, 16, longest=100, week=330, quality=30)
    reps, minutes = _of(base_keys, "key")[0][1]["params"].values()
    assert reps * minutes >= 30


def test_who_did_nothing_faster_starts_without_it(kb, base):
    found = _own(kb, base, 20, longest=45, week=150)
    assert _of(found, "key")[0][0] == 15  # three load weeks and a recovery week come first


def test_too_little_time_is_said(kb, base):
    said = plan_templates.outlook(kb, base, _own(kb, base, 8, longest=30, week=80))
    assert said["state"] == "not_enough"
    assert {r["code"] for r in said["reasons"]} >= {"long", "minutes"}


def test_after_a_month_without_running_it_starts_low(kb, base):
    """Growth from before a break does not count on: the long run starts with a share of
    what it was, a step a week, and first without hard work."""
    found = _own(kb, base, 16, longest=70, week=250, quality=20, off=_all_days(12, 11, 10, 9))
    longs = {left: s["params"]["minutes"] for left, s in _of(found, "long")}
    rules = kb["rules"]
    step = rules["after_gap_step"] * 80
    half = rules["after_break_share"] * 80  # the first week back is a recovery week here
    assert longs[13] == 80 and rules["first_long_minutes"] < longs[8] <= half < longs[7]
    assert longs[8] < longs[7] <= longs[8] + step + rules["round_minutes"]
    # Weeks with strides first; the recovery week in them stays a recovery week.
    assert next(left for left, _ in _of(found, "key") if left <= 8) <= 5
    assert plan_templates.outlook(kb, base, found)["state"] == "not_enough"


# --- wishes ----------------------------------------------------------------------------------


def test_what_the_athlete_never_wants_is_replaced(kb, base):
    never = frozenset({"run_vo2", "run_test", "run_long"})
    found = _own(kb, base, 16, longest=60, week=250, quality=16, never=never)
    used = {s["template"] for w in found["weeks"] for s in w["sessions"]}
    assert not used & {"run_vo2", "run_test"}
    assert found["kept"] == ["run_long"]  # no half marathon without it: that is said


def test_variation_keeps_the_stimulus(kb, base):
    method = kb["methods"]["pyramidal"]
    for entry in method["keys"]["run"]["middle"]["base"][1:]:
        others = plan_templates.forms(method, entry)
        assert others and entry not in others
        for _, reps, minutes in others:
            assert abs(reps * minutes / (entry[1] * entry[2]) - 1) <= 0.12
    assert ["run_threshold", 6, 5] not in plan_templates.forms(method, ["run_threshold", 2, 15])
    same = {"longest": 60, "week": 250, "quality": 16}
    one, two = (_own(kb, base, 16, **same, varied=True) for _ in range(2))
    assert one == two != _own(kb, base, 16, **same)


def test_strength_can_be_less(kb, base):
    found = _own(kb, base, 16, longest=60, week=250, strength=0)
    assert not _of(found, "strength")


@pytest.mark.parametrize(("longest", "week"), [(0, 0), (20, 60), (30, 90)])
def test_strength_nobody_asked_for_stays_beside_a_small_week(kb, base, longest, week):
    """The endurance is the same; who chose strength gets what the method gives."""
    who = plan_templates.Start(longest, week, 0, ("tue", "thu", "sun"))
    asked, left = (
        plan_templates.season(kb, base, "pyramidal", "5k", "small", weeks=13, start=start)["weeks"]
        for start in (who, replace(who, strength_open=True))
    )

    def sessions(week, strong):
        return [s for s in week["sessions"] if (s["role"] == "strength") == strong]

    assert [sessions(w, False) for w in left] == [sessions(w, False) for w in asked]
    opening = [w["kind"] == "load" and w["phase"] == "base" for w in asked]
    assert {len(sessions(w, True)) for w, x in zip(asked, opening, strict=True) if x} == {2}
    assert {len(sessions(w, True)) for w, x in zip(left, opening, strict=True) if x} == {1}


def test_who_trains_more_gets_the_methods_strength_without_asking(kb, base):
    same = {"longest": 60, "week": 250, "quality": 16}
    assert (
        _own(kb, base, 16, **same, strength_open=True)["weeks"]
        == (_own(kb, base, 16, **same)["weeks"])
    )


def test_the_race_can_be_on_saturday(kb, base):
    found = _own(kb, base, 12, longest=60, week=250, quality=16, race_day="sat")
    last = [plan_templates.DAYS.index(s["day"]) for s in found["weeks"][-1]["sessions"]]
    assert last and max(last) < 5


def test_a_limit_that_pauses_running_takes_those_days(kb, base):
    limit = {
        "id": "x",
        "text": "no running",
        "started_on": "2030-03-04",
        "reading": {"sports": ["run"], "until": "2030-03-13"},
    }
    off = plan_templates.days_off([limit], date(2030, 3, 31), 12)
    assert len(off) == 10 and (3, "mon") in off and (2, "wed") in off and (2, "thu") not in off
    assert plan_templates.days_off([limit], date(2030, 3, 31), 12, "ride") == frozenset()


def test_the_start_comes_from_what_was_done(runtime):
    engine = runtime.engine
    today = date(2030, 3, 6)  # a Wednesday
    for day, minutes in (
        ("2030-02-24", 70),
        ("2030-02-14", 50),
        ("2030-03-05", 40),
        ("2029-12-01", 200),
    ):
        _activity(runtime, date.fromisoformat(day), "running", minutes / 60)
    start = plan_templates.start_of(engine, today)
    assert (start.longest, start.week, start.quality) == (70, 30, None)
    nothing = plan_templates.start_of(engine, date(2031, 3, 6))
    assert (nothing.longest, nothing.week) == (0, 0)  # nothing done is known, not unknown


@pytest.mark.parametrize("goal", ["5k", "15k", "10mi", "half", "marathon"])
def test_a_start_from_nothing_is_not_the_first_week_of_a_template(kb, base, goal):
    """A zero is not "not given": who does not run at all begins with the first steps of the
    knowledge base, the plan grows from there without a fault, and the outlook says so."""
    rules = kb["rules"]
    zero = plan_templates.Start(longest=0, week=0, quality=0)
    size = plan_templates.size_for(kb, goal, zero)
    found = plan_templates.season(kb, base, "pyramidal", goal, size, weeks=16, start=zero)
    rows = plan_templates.card(kb, base, found)
    assert rows[0]["long"] <= plan_templates.safe(
        rules["first_long_minutes"], rules["long_growth"], rules["long_step_minutes"]
    )
    assert rows[0]["minutes"] <= plan_templates.safe(
        rules["first_week_minutes"], rules["week_growth"], rules["week_step_minutes"]
    )
    assert plan_templates.faults(kb, base, found) == []
    said = plan_templates.outlook(kb, base, found)
    assert said["state"] != "on_course"
    assert "from_nothing" in {r["code"] for r in said["reasons"]}
    given = plan_templates.Start(longest=60, week=230, quality=0)
    size = plan_templates.size_for(kb, goal, given)
    known = plan_templates.season(kb, base, "pyramidal", goal, size, weeks=16, start=given)
    assert "from_nothing" not in {
        r["code"] for r in plan_templates.outlook(kb, base, known)["reasons"]
    }


GRID = [
    (longest, week)
    for longest in (0, 10, 20, 30, 45, 60, 70, 90, 120)
    for week in (0, 15, 30, 45, 60, 90, 120, 180, 240, 300)
]


@pytest.mark.parametrize("weeks", [8, 16])
def test_every_start_gives_a_plan_without_a_fault(kb, base, weeks):
    """Whatever was done before, also one long run in a month with little else (the longest
    above the week): the long run is no longer than the week may be, and the plan holds."""
    for longest, week in GRID:
        start = plan_templates.Start(longest=longest, week=week, quality=0)
        size = plan_templates.size_for(kb, "half", start)
        found = plan_templates.season(kb, base, "pyramidal", "half", size, weeks=weeks, start=start)
        assert plan_templates.faults(kb, base, found) == [], (longest, week)


@pytest.mark.parametrize("goal", ["10k", "15k", "10mi", "half"])
def test_a_little_running_never_reads_worse_than_none(kb, base, goal):
    rank = ["not_enough", "tight", "on_course"]

    def state(minutes, weeks):
        start = plan_templates.Start(longest=minutes, week=minutes, quality=0)
        size = plan_templates.size_for(kb, goal, start)
        found = plan_templates.season(kb, base, "pyramidal", goal, size, weeks=weeks, start=start)
        return rank.index(plan_templates.outlook(kb, base, found)["state"])

    for weeks in (10, 14, 18, 24):
        found = [state(minutes, weeks) for minutes in (0, 5, 10, 20)]
        assert found == sorted(found), weeks


# --- goal time -------------------------------------------------------------------------------

TODAY, RACE = date(2030, 1, 7), date(2030, 4, 1)  # twelve weeks


def _judge(kb, goal, **more):
    tenth = {"distance_m": 10000.0, "seconds": 3000.0, "date": "2030-01-01", "kind": "race"}
    given = {"threshold_pace": 312.0, **more}
    efforts = given.pop("efforts", [tenth])
    return goal_time.assess(kb, efforts, "half", TODAY, RACE, goal, **given)


def test_a_goal_time_is_judged(kb):
    now = _judge(kb, None)["now"]["likely"]
    assert 6600 < now < 6640  # a 10 km in 50 minutes
    states = [_judge(kb, now * share)["state"] for share in (1.02, 0.98, 0.94, 0.85)]
    assert states == ["within_reach", "realistic", "ambitious", "too_far"]


def test_race_pace_follows_the_goal_but_not_past_what_is_feasible(kb):
    found = _judge(kb, None)
    slow, fast, wild = (_judge(kb, found["now"]["likely"] * s) for s in (1.04, 0.98, 0.7))
    assert slow["shift"] < fast["shift"] <= wild["shift"] <= 3
    edge = _judge(kb, found["feasible"]["normal"])
    assert wild["shift"] == edge["shift"]
    own, moved = (plan_templates.targets(kb, "run", "heart_rate", "half", s) for s in (0, 2))
    assert moved["race"]["target"]["low"] == own["race"]["target"]["low"] + 2
    assert moved["threshold"] == own["threshold"]


def test_a_goal_far_slower_than_likely_is_never_easier_than_an_easy_run(kb):
    """By heart rate the blocks at race pace stop at the easy zone of the warm-up."""
    easy = plan_templates.targets(kb, "run", "heart_rate", "half")["easy"]["target"]
    for shift in (-40, -25, -18, -5, 0):
        race = plan_templates.targets(kb, "run", "heart_rate", "half", shift)["race"]["target"]
        assert race["low"] >= easy["low"] and race["high"] >= race["low"]
    far = plan_templates.targets(kb, "run", "heart_rate", "half", -25)
    assert far["race"]["target"] == easy


def test_too_little_known_gives_no_judgement(kb):
    assert _judge(kb, 6000, efforts=[])["state"] == "unknown"
    old = {"distance_m": 1609.0, "seconds": 400.0, "date": "2029-10-01"}
    assert _judge(kb, 6000, efforts=[old])["state"] == "unknown"


@pytest.mark.parametrize(
    ("race", "metres", "goal", "state"),
    [
        ("1500m", 1500, 1080, "too_far"),  # 18:00, with 2:05 per 100 m at threshold
        ("1500m", 1500, 1900, "realistic"),
        ("1500m", 1500, 1800, "ambitious"),
        ("1500m", 1500, 2000, "within_reach"),
        ("3800m", 3800, 5300, "within_reach"),
        ("750m", 750, 600, "too_far"),
    ],
)
def test_a_swim_time_is_judged_from_css(kb, race, metres, goal, state):
    """What a swimmer can do now lies between the edges of the zone the race is swum in."""
    found = goal_time.assess_swim(kb, 125.0, race, metres, TODAY, RACE, goal)
    assert found and found["state"] == state
    now = found["now"]
    assert now["fast"] < now["likely"] < now["slow"]
    if race == "1500m":  # from threshold pace to 6% slower
        assert (round(now["fast"]), round(now["slow"])) == (1875, 1988)
    assert (found["shift"], found["pace_from"]) == (0.0, None)


def test_only_what_says_enough_now_counts(kb):
    """An old, faster effort or one from the future does not take the place of a recent one."""
    tenth = {"distance_m": 10000.0, "seconds": 3000.0, "date": "2030-01-01", "kind": "race"}
    old = {"distance_m": 15000.0, "seconds": 3600.0, "date": "2029-01-10", "kind": "threshold"}
    later = {**old, "date": "2030-02-01"}
    alone, more = _judge(kb, 6600), _judge(kb, 6600, efforts=[old, later, tenth])
    assert more == alone and alone["state"] == "realistic"


@pytest.mark.parametrize("threshold", [280.0, 300.0, 312.0, 360.0])
@pytest.mark.parametrize("goal", [None, 5000, 6000, 6400, 6600, 7200, 8000])
def test_race_pace_is_never_faster_than_what_is_feasible(kb, goal, threshold):
    found = _judge(kb, goal, threshold_pace=threshold)
    target = plan_templates.targets(kb, "run", "pace", "half", found["shift"])["race"]["target"]
    middle = threshold * 200 / (target["low"] + target["high"])  # seconds per kilometre
    assert middle >= found["feasible"]["normal"] / 21.0975 - 0.01


@pytest.mark.parametrize("threshold", [295.0, 300.0])
def test_race_pace_lies_around_a_realistic_goal_else_around_what_is_feasible(kb, base, threshold):
    """By heart rate too: then the step and the workout name the pace."""
    feasible = _judge(kb, None)["feasible"]["normal"]
    for goal, source, pace in (
        (feasible, "goal", feasible),
        (feasible + 90, "goal", feasible + 90),
        (feasible * 0.97, "feasible", feasible),
        (feasible * 0.8, "feasible", feasible),
    ):
        found = _judge(kb, goal, threshold_pace=threshold)
        target = plan_templates.targets(kb, "run", "pace", "half", found["shift"])["race"]["target"]
        slow, fast = (threshold * 100 / target[k] for k in ("low", "high"))
        assert fast < pace / 21.0975 < slow
        said = goal_time.paced(found, goal, "half")
        assert said and said["from"] == source and said["pace"] == round(pace / 21.0975, 1)
        method = plan_templates.measured(
            kb, base, "run", "heart_rate", "half", found["shift"], said
        )
        text = workout_library.render("run_race_blocks", "en", method, reps=2, work_min=8)["text"]
        seconds = round(pace / 21.0975)
        clock = f"{seconds // 60}:{seconds % 60:02d}"
        assert f"Race pace, around {clock}/km (RPE 6-7) 8m" in text
        words = "is that of your goal time" if source == "goal" else "feasible by the race"
        assert words in text.split("Warmup")[0]


@pytest.mark.parametrize("threshold", [280.0, 300.0, 330.0, None])
@pytest.mark.parametrize("measure", ["heart_rate", "pace", "feel"])
def test_what_the_workout_says_of_race_pace_is_true(kb, base, measure, threshold):
    """From a goal far too fast to one far slower than the athlete can do: a goal they can do
    is the pace, "faster than can be expected" is only said of one that is, and a pace beside
    another target fits it."""
    for goal in range(4800, 10200, 300):
        found = _judge(kb, goal, threshold_pace=threshold)
        said = goal_time.paced(found, goal, "half")
        assert said
        can = goal >= found["feasible"]["normal"]
        assert said["from"] in ({"goal", "method"} if can else {"feasible", "method"}), goal
        if threshold == 300.0:
            assert said["from"] == ("goal" if can else "feasible"), goal
        if "pace" in said:
            assert said["asked"] >= said["pace"] if can else said["asked"] < said["pace"]
        method = plan_templates.measured(kb, base, "run", measure, "half", found["shift"], said)
        done = workout_library.render("run_race_blocks", "en", method, reps=2, work_min=8)
        text = done["text"]
        assert ("faster than c" in text) == (said["from"] == "feasible")
        if "Race pace, around" in text:
            if threshold is None:  # race effort: about what the athlete can do
                assert found["feasible"]["normal"] <= said["pace"] * 21.0975 + 2
                assert said["pace"] * 21.0975 <= found["now"]["slow"] + 2
            else:
                share = 100 * threshold / said["pace"]
                moved = plan_templates.targets(kb, "run", "pace", "half", found["shift"])
                target = moved["race"]["target"]
                assert target["low"] - 1 <= share <= target["high"] + 1, goal
            slow = threshold is not None and found["shift"] < -3
            assert ("RPE 6-7) 8m" in text) != slow, goal


@pytest.mark.parametrize("goal", [6600, 5000])
def test_race_pace_is_written_in_the_athletes_own_unit(kb, base, monkeypatch, goal):
    miles = replace(localisation.region_defaults("nl"), distance="mi")
    monkeypatch.setattr(localisation, "active", lambda: miles)
    found = _judge(kb, goal, threshold_pace=300.0)
    said = goal_time.paced(found, goal, "half")
    method = plan_templates.measured(kb, base, "run", "heart_rate", "half", found["shift"], said)
    text = workout_library.render("run_race_blocks", "en", method, reps=2, work_min=8)["text"]
    seconds = round(min(goal, found["feasible"]["normal"], key=lambda s: -s) / 13.1094)
    assert text.count(f"{seconds // 60}:{seconds % 60:02d}/mi") == 2  # the line and the step
    assert "km" not in text
    parsed = workout_model.parse_intervals(text)
    again = workout_model.Workout(steps=parsed.steps, intro=parsed.intro)
    assert not parsed.unparsed and workout_model.to_intervals(again) == text


def test_a_goal_far_from_race_pace_is_said(kb):
    assert _judge(kb, 6420, threshold_pace=330.0)["pace_from"] == "method"
    assert _judge(kb, 7200, threshold_pace=300.0)["pace_from"] == "goal"
    assert _judge(kb, 6800)["pace_from"] == "goal"
    assert _judge(kb, 5000, threshold_pace=300.0)["pace_from"] == "feasible"
    assert _judge(kb, 6500, threshold_pace=None)["pace_from"] is None


def test_a_distance_without_race_pace_is_still_judged(kb):
    tenth = {"distance_m": 10000.0, "seconds": 3000.0, "date": "2030-01-01", "kind": "race"}
    run = kb["measures"]["run"]
    race = {k: v for k, v in run["race"].items() if k != "10mi"}
    without = {**kb, "measures": {**kb["measures"], "run": {**run, "race": race}}}
    found = goal_time.assess(without, [tenth], "10mi", TODAY, RACE, 4950, 300.0)
    assert found["state"] == "realistic"
    assert (found["shift"], found["pace_from"]) == (0.0, None)


# --- a break, and what the check sees --------------------------------------------------------


def test_missed_weeks_just_before_the_race_are_said(kb, base):
    fit = {"longest": 100, "week": 350, "quality": 25}
    state = {
        off: plan_templates.outlook(kb, base, _own(kb, base, 8, **fit, off=_all_days(*off)))
        for off in ((), (5,), (3, 2, 1, 0), (5, 4))
    }
    assert state[()]["state"] == state[(5,)]["state"] == "on_course"
    assert state[(5, 4)]["state"] == "tight"
    assert state[(3, 2, 1, 0)]["state"] == "not_enough"
    assert "race_day" in {r["code"] for r in state[(3, 2, 1, 0)]["reasons"]}


def test_no_session_is_longer_than_what_follows_safely(kb, base):
    """The intervals count too, not only the session that is called the long one."""
    rows = plan_templates.card(kb, base, _own(kb, base, 8, longest=30, week=100, quality=10))
    assert rows[0]["longest"] <= 35


def test_a_return_in_the_taper_has_no_race_work(kb, base):
    found = _own(kb, base, 8, longest=90, week=300, quality=25, off=_all_days(6, 5, 4, 3))
    rows = {r["to_race"]: r for r in plan_templates.card(kb, base, found)}
    assert not any(rows[left]["work"] for left in (2, 1, 0))
    assert rows[1]["minutes"] <= rows[1]["week_most"]


def test_the_long_day_is_a_day_the_athlete_has(kb, base):
    found = _own(
        kb, base, 12, longest=60, week=200, days=("tue", "thu", "sat"), long_day="sun", quality=16
    )
    assert {s["day"] for w in found["weeks"] for s in w["sessions"]} <= {"tue", "thu", "sat"}
    wished = _own(kb, base, 12, longest=60, week=200, long_day="sat", quality=16)
    assert {s["day"] for _, s in _of(wished, "long")} == {"sat"}


def _large(kb, base):
    return plan_templates.season(kb, base, "pyramidal", "half", "large")


def _row(day, role, template, **params):
    return {"day": day, "role": role, "rank": 1, "template": template, "params": params}


def test_the_check_sees_a_hard_day_beside_a_long_easy_one(kb, base):
    found = _large(kb, base)
    week = next(w for w in found["weeks"] if w["to_race"] == 9)
    week["sessions"] = [
        _row("sat", "key", "run_threshold", reps=4, work_min=8),
        _row("sun", "long", "run_long", minutes=120),
    ]
    assert any("apart" in f for f in plan_templates.faults(kb, base, found))


def test_the_check_sees_too_much_race_pace_and_too_large_a_test(kb, base):
    found = _large(kb, base)
    long = next(s for left, s in _of(found, "long") if left == 3)
    long.update(template="run_long_race", params={"minutes": 100, "reps": 3, "work_min": 18})
    assert any("for a long" in f for f in plan_templates.faults(kb, base, found))
    found = _large(kb, base)
    week = next(w for w in found["weeks"] if any(s["role"] == "test" for s in w["sessions"]))
    week["sessions"] = [s for s in week["sessions"] if s["role"] == "test"]
    assert any("for a test" in f for f in plan_templates.faults(kb, base, found))


def test_the_check_sees_threshold_work_in_the_race_week(kb, base):
    found = _large(kb, base)
    key = next(s for s in found["weeks"][-1]["sessions"] if s["template"] == "run_race_blocks")
    key.update(template="run_threshold", params={"reps": 3, "work_min": 3})
    faults = plan_templates.faults(kb, base, found)
    assert any("harder than race pace" in f for f in faults)
    assert "no race pace in the race week" in faults


def test_the_check_sees_a_day_the_athlete_does_not_have(kb, base):
    given = {"longest": 60, "week": 200, "quality": 16, "days": ("tue", "thu", "sun")}
    found = _own(kb, base, 12, **given, off=frozenset({(5, "thu")}))
    assert plan_templates.faults(kb, base, found) == []
    week = next(w for w in found["weeks"] if w["to_race"] == 5)
    week["sessions"] += [
        _row("thu", "easy", "run_easy", minutes=20),
        _row("mon", "easy", "run_easy", minutes=20),
    ]
    faults = plan_templates.faults(kb, base, found)
    assert any("mon is not a day" in f for f in faults)
    assert any("a session on thu" in f for f in faults)


# --- the 10 km -------------------------------------------------------------------------------


@pytest.mark.parametrize("size", ["small", "middle", "large"])
def test_the_ten_kilometres_break_no_rule(kb, base, size):
    found = plan_templates.season(kb, base, "pyramidal", "10k", size)
    assert plan_templates.faults(kb, base, found) == []
    assert plan_templates.outlook(kb, base, found)["state"] == "on_course"


def test_a_beginner_starts_easy_on_three_days(kb, base):
    """Half an hour to begin with, three load weeks without hard work, then a first taste."""
    found = plan_templates.season(kb, base, "pyramidal", "10k", "small")
    rows = plan_templates.card(kb, base, found)
    assert {s["day"] for w in found["weeks"] for s in w["sessions"]} == {"tue", "thu", "sun"}
    assert [r["to_race"] for r in rows if not r["work"]][:4] == [13, 12, 11, 10]
    assert rows[0]["long"] == 35 and max(r["long"] for r in rows) == 70
    assert max(r["minutes"] for r in rows) < 180


def test_race_pace_of_a_short_race_counts_as_hard_as_threshold(kb, base):
    session = {"template": "run_race_blocks", "params": {"reps": 3, "work_min": 5}}
    short, long = (
        plan_templates._session(plan_templates.measured(kb, base, "run", "pace", race), session)
        for race in ("10k", "half")
    )
    assert (short["threshold"], long["threshold"], long["race"]) == (15, 0, 15)
    assert short["load"] > long["load"] and not short["above"]


@pytest.mark.parametrize("weeks", [4, 8, 14, 20])
@pytest.mark.parametrize("now", [(10, 25, 0), (30, 80, 0), (60, 220, 16), (80, 330, 35)])
@pytest.mark.parametrize("days", [(), ("sat", "sun"), ("mon", "wed", "fri", "sat")])
@pytest.mark.parametrize("off", [(), (3,), (7, 6, 5, 4), (1, 0)])
def test_no_start_breaks_a_rule_of_the_ten_kilometres(kb, base, weeks, now, days, off):
    longest, week, quality = now
    given = {"longest": longest, "week": week, "quality": quality, "days": days}
    start = plan_templates.Start(**given, off=_all_days(*off))
    size = plan_templates.size_for(kb, "10k", start)
    found = plan_templates.season(kb, base, "pyramidal", "10k", size, weeks=weeks, start=start)
    assert plan_templates.faults(kb, base, found) == []


def test_the_ten_kilometres_are_tested_before_the_build(kb, base):
    found = plan_templates.season(kb, base, "pyramidal", "10k", "middle")
    tests = [w["to_race"] for w in found["weeks"] for s in w["sessions"] if s["role"] == "test"]
    assert tests == [8]


def test_what_is_not_known_starts_as_a_beginner(kb, base):
    found = plan_templates.season(
        kb, base, "pyramidal", "10k", "small", start=plan_templates.Start()
    )
    rows = plan_templates.card(kb, base, found)
    assert found["start"].longest and found["start"].week and rows[0]["long"] <= 25
    assert plan_templates.faults(kb, base, found) == []


def test_a_missed_key_session_comes_back(kb, base):
    def keys(off):
        start = plan_templates.Start(
            60, 220, 30, off=frozenset((off, d) for d in plan_templates.DAYS)
        )
        found = plan_templates.season(kb, base, "pyramidal", "10k", "middle", start=start)
        return [
            tuple(s["params"].values())
            for w in found["weeks"]
            if w["kind"] == "load" and w["phase"] == "base"
            for s in w["sessions"]
            if s["role"] == "key" and s["rank"] == 2
        ]

    whole = keys(99)
    missed = keys(10)
    # The week itself is gone and the recovery week after it stays one: one key session less.
    assert len(missed) == len(whole) - 1 and missed[:2] == whole[:2]
    # The first one after the missed week is a lighter form of the one it is time for.
    assert missed[2][0] < whole[2][0] and missed[2][1] == whole[2][1]
    # The way back ends where the season stood: the last one is whole again.
    assert missed[-1] == whole[-1]


def test_the_check_reads_the_steps_and_not_the_name(kb, base, half):
    found = copy.deepcopy(half)
    week = next(w for w in found["weeks"] if w["to_race"] == 9)
    key = next(s for s in week["sessions"] if s["role"] == "key")
    key.update(template="run_easy", params={"minutes": 45})
    assert any("a key without hard work" in f for f in plan_templates.faults(kb, base, found))
