"""Every ride goal with every method that has a template for it: from somebody who never rides
to an experienced rider, on three to seven days, with 6 to 36 weeks to the race."""

from __future__ import annotations

import itertools
from dataclasses import replace
from functools import cache
from itertools import pairwise

import pytest
from test_run_goals import OF_THE_CALCULATION

from vibesynergy import i18n
from vibesynergy.query import (
    plan_audit,
    plan_invariants,
    plan_templates,
    plan_texts,
    template_season,
    thresholds,
    workout_library,
    workout_method,
    workout_model,
)
from vibesynergy.query.plan_templates import Start

SIZES = ("small", "middle", "large")
WEEKS = (6, 9, 12, 16, 24, 36)
DAYS = {
    3: ("tue", "thu", "sat"),
    4: ("tue", "thu", "sat", "sun"),
    5: ("tue", "wed", "fri", "sat", "sun"),
    7: plan_templates.DAYS,
}
# Longest ride, usual week and hard minutes in one session.
RIDERS = {
    "never rides": (0, 0, 0),
    "rides a little": (30, 60, 0),
    "rides weekly": (60, 150, 0),
    "trains": (120, 330, 25),
    "experienced": (240, 720, 60),
    "one long ride": (300, 120, 0),
}
PAIRS = [
    ("coggan", "time_trial"),
    ("coggan", "road_race"),
    ("coggan", "gran_fondo"),
    ("pyramidal", "gran_fondo"),
    ("friel", "gran_fondo"),
]
IDS = ["-".join(p) for p in PAIRS]
LIMITS: dict[str, tuple[int, ...]] = {"none": (), "a week": (3,), "four weeks": (7, 6, 5, 4)}
ORDER = ["not_enough", "tight", "on_course"]
EVERY = pytest.mark.parametrize(("method", "goal"), PAIRS, ids=IDS)


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


@cache
def _season(method, goal, rider, days, weeks, limit="none"):
    kb, base = _tools()
    longest, week, quality = RIDERS[rider]
    off = frozenset((left, d) for left in LIMITS[limit] for d in plan_templates.DAYS)
    start = Start(longest=longest, week=week, quality=quality, days=DAYS[days], off=off)
    size = plan_templates.size_for(kb, goal, start)
    return plan_templates.season(kb, base, method, goal, size, weeks=weeks, start=start)


@cache
def _template(method, goal, size):
    return plan_templates.season(*_tools(), method, goal, size)


def _state(*who) -> str:
    return plan_templates.outlook(*_tools(), _season(*who))["state"]


def _rides(week):
    return [s for s in week["sessions"] if s["role"] != "strength"]


def test_the_ride_goals_have_a_template():
    kb = _tools()[0]
    goals = [goal for goal, g in kb["goals"].items() if g["sport"] == "ride"]
    found = {(m, g) for g in goals for m in kb["methods"] if template_season.has_template(kb, g, m)}
    assert found == set(PAIRS)
    # What a method has for riding makes it no method for running.
    assert not template_season.has_template(kb, "10k", "friel")
    assert not template_season.has_template(kb, "10k", "coggan")


@EVERY
def test_every_size_is_whole_and_without_a_fault(method, goal):
    kb, base = _tools()
    share = plan_templates.method_of(kb, method, "ride")["easy_share_week"]
    for size in SIZES:
        found = _template(method, goal, size)
        assert plan_templates.faults(kb, base, found) == [], size
        assert plan_templates.outlook(kb, base, found)["state"] == "on_course", size
        rows = plan_templates.card(kb, base, found)
        assert min(r["easy_share"] for r in rows) >= share, size
        strong = [w for w in found["weeks"] if len(_rides(w)) < len(w["sessions"])]
        assert len(strong) >= len(rows) - kb["goals"][goal]["taper_weeks"], size


def _zones(method, goal, size, phase):
    """The minutes of the load weeks of a phase: easy, tempo with sweet spot, and from
    threshold on, by the targets of the work."""
    kb, base = _tools()
    plain = plan_templates.measured(kb, base, "ride", plan_templates.FEEL, goal)
    power = kb["measures"]["ride"]
    held = {"easy": 0.0, "between": 0.0, "hard": 0.0}
    for w in _template(method, goal, size)["weeks"]:
        if (w["kind"], w["phase"]) != ("load", phase):
            continue
        for s in _rides(w):
            steps = plan_templates.build(plain, s["template"], s["params"])
            for step, seconds, times in plan_templates._pieces(steps):
                name = step.get(plan_templates.EFFORT)
                target = power["race"][goal] if name == "race" else power.get(name, {})
                low, high = target.get("power", (0, 0))
                zone = "easy" if high <= 75 else "between" if low < 91 else "hard"
                held[zone] += seconds * times / 60
    total = sum(held.values())
    return {k: v / total for k, v in held.items()}, total


@pytest.mark.parametrize("size", SIZES)
@EVERY
def test_each_method_trains_as_it_says(method, goal, size):
    """Coggan: a fifth of the base between tempo and threshold, and in the build the work from
    threshold on. Pyramidal and Friel: at least 80% easy, and less the harder it is."""
    base, _ = _zones(method, goal, size, "base")
    build, _ = _zones(method, goal, size, "build")
    if method == "coggan":
        assert 0.15 <= base["between"] <= 0.26 and base["hard"] <= 0.02
        assert 0.07 <= build["hard"] <= 0.2
        assert base["easy"] >= 0.74
        assert build["hard"] > base["hard"] and build["between"] < base["between"]
    else:
        assert min(base["easy"], build["easy"]) >= 0.8
        assert build["hard"] <= 0.12
    if method == "friel":
        assert base["hard"] <= 0.02  # force and tempo first, threshold in the build


def test_much_riding_with_coggan_is_at_least_eighty_percent_easy():
    kb, base = _tools()
    for goal in ("time_trial", "road_race", "gran_fondo"):
        found = _template("coggan", goal, "large")
        rows = [r for r in plan_templates.card(kb, base, found) if r["minutes"] > 480]
        assert rows
        assert sum(r["easy_share"] * r["minutes"] for r in rows) >= 80 * sum(
            r["minutes"] for r in rows
        )


@pytest.mark.parametrize("much", [(150, 360, 40), (200, 540, 50), (240, 720, 60)])
@pytest.mark.parametrize(("days", "weeks"), [(4, 16), (4, 24), (5, 16), (6, 24), (7, 16)])
@pytest.mark.parametrize("goal", ["time_trial", "road_race", "gran_fondo"])
def test_who_rides_much_gets_the_hard_days_of_the_method(goal, days, weeks, much):
    """Coggan asks two hard days a week, one of which can be the race pace in the long ride.
    Who rides six to twelve hours gets them within five load weeks and keeps them, and no more
    of the riding is easy than the method says."""
    kb, base = _tools()
    longest, week, quality = much
    on = {5: ("tue", "wed", "fri", "sat", "sun"), 6: ("tue", "wed", "thu", "fri", "sat", "sun")}
    start = Start(longest=longest, week=week, quality=quality, days=on.get(days, DAYS.get(days)))
    size = plan_templates.size_for(kb, goal, start)
    season = plan_templates.season(kb, base, "coggan", goal, size, weeks=weeks, start=start)
    assert plan_templates.faults(kb, base, season) == []
    hard = [
        sum(
            s["role"] == "key" or (s["role"] == "long" and "reps" in s["params"])
            for s in w["sessions"]
        )
        for w in season["weeks"]
        if w["kind"] == "load"
    ]
    assert set(hard) <= {1, 2}
    assert hard[4:] == [2] * len(hard[4:])
    rows = [r for r in plan_templates.card(kb, base, season) if r["kind"] == "load"]
    easy = sum(r["easy_share"] * r["minutes"] for r in rows) / sum(r["minutes"] for r in rows)
    assert 75 <= easy <= 89


def test_second_sessions_of_the_base_alone_move_the_long_ride_too():
    """The small gran fondo of Coggan has them in the base only. On these days a long ride on
    Saturday leaves no room for one, and on Sunday it does."""
    kb, base = _tools()
    names = ("coggan", "gran_fondo", "small")
    keys = kb["methods"]["coggan"]["keys"]["gran_fondo"]["small"]
    assert keys["second_base"] and not keys["second"]
    start = Start(longest=90, week=240, quality=30, days=("tue", "wed", "fri", "sat", "sun"))
    assert plan_templates.size_for(kb, "gran_fondo", start) == "small"
    season = plan_templates.season(kb, base, *names, weeks=20, start=start)
    assert plan_templates.faults(kb, base, season) == []
    rides = [
        (w["phase"], s["role"], s["rank"], s["day"]) for w in season["weeks"] for s in _rides(w)
    ]
    assert {day for _, role, _, day in rides if role == "long"} == {"sun"}
    assert sum(phase == "base" and rank == 4 for phase, _, rank, _ in rides) >= 6
    # A long day the athlete chose stays where it is.
    chosen = replace(start, long_day="sat")
    season = plan_templates.season(kb, base, *names, weeks=20, start=chosen)
    assert {s["day"] for w in season["weeks"] for s in _rides(w) if s["role"] == "long"} == {"sat"}


def test_three_rides_a_week_give_no_less_to_who_rides_more():
    """The second key session took the place of the only easy ride, and the week fell to two
    thirds of what somebody rode already."""
    kb, base = _tools()
    means = []
    for week in range(240, 481, 30):
        start = Start(longest=120, week=week, quality=25, days=DAYS[3])
        found = plan_templates.season(
            kb, base, "coggan", "time_trial", "small", weeks=16, start=start
        )
        rows = plan_templates.card(kb, base, found)
        load = [r["minutes"] for r in rows if r["kind"] == "load"]
        means.append(sum(load) / len(load))
        assert week > 360 or min(load) >= 0.7 * week, week
    assert all(a <= b <= 1.1 * a for a, b in pairwise(means)), means


@pytest.mark.parametrize("goal", ["time_trial", "road_race"])
@pytest.mark.parametrize("weeks", [8, 12, 16])
def test_from_nothing_the_first_hard_rides_are_tempo_or_sweet_spot(goal, weeks):
    """Also when the weeks without hard work take up the whole base of a short season."""
    season = _season("coggan", goal, "never rides", 4, weeks)
    keys = [s["template"] for w in season["weeks"] for s in w["sessions"] if s["role"] == "key"]
    assert set(keys[:1]) <= {"ride_sweetspot", "ride_tempo"}
    if weeks > 8:
        assert set(keys[:3]) <= {"ride_sweetspot", "ride_tempo"}


def test_fast_repeats_stay_within_what_can_be_done():
    """No more than 25 minutes of fast work in one ride, and the small time trial has some."""
    for goal in ("time_trial", "road_race", "gran_fondo"):
        for size in SIZES:
            rides = [s for w in _template("coggan", goal, size)["weeks"] for s in w["sessions"]]
            fast = [s["params"] for s in rides if s["template"] == "ride_vo2"]
            assert all(p["reps"] * p["work_min"] <= 25 for p in fast), (goal, size)
            assert fast, (goal, size)
    small = [w["sessions"] for w in _template("coggan", "time_trial", "small")["weeks"]]
    assert sum(any(s["template"] == "ride_vo2" for s in w) for w in small) >= 3


@EVERY
def test_a_ride_test_has_six_weeks_before_the_next(method, goal):
    for size in SIZES:
        found = _template(method, goal, size)["weeks"]
        tests = [w["to_race"] for w in found if any(s["role"] == "test" for s in w["sessions"])]
        assert tests and all(a - b >= 6 for a, b in pairwise(tests)), (size, tests)


def test_race_pace_is_lower_for_a_longer_race_by_every_measure():
    told = _tools()[0]["measures"]["ride"]
    for measure in ("heart_rate", "power", "rpe"):
        ranges = [told["race"][g][measure] for g in ("gran_fondo", "road_race", "time_trial")]
        for (low, high), (low_next, high_next) in pairwise(ranges):
            assert low < low_next and high < high_next, measure
    # Heart rate says the same as power: a long day is well under the threshold.
    assert told["race"]["gran_fondo"]["heart_rate"][1] < 90


def test_much_riding_asks_more_of_it_easy_and_a_long_ride_is_a_day_of_its_own():
    kb, _ = _tools()
    coggan = plan_templates.method_of(kb, "coggan", "ride")
    rules = plan_templates.rules_of(kb, "gran_fondo")
    share = coggan["easy_share_week"]
    assert plan_templates._easy_share(coggan, share, 479) == share
    assert plan_templates._easy_share(coggan, share, 481) == coggan["easy_share_over"]["share"]
    easy = {"threshold": 0.0, "race": 0.0, "above": 0.0, "work": 0.0}
    long = rules["long_day_ride_minutes"]
    assert plan_templates._demanding(rules, {**easy, "minutes": long}, "ride")
    assert not plan_templates._demanding(rules, {**easy, "minutes": long - 1}, "ride")


@pytest.mark.parametrize("size", SIZES)
def test_three_methods_give_three_plans_for_a_gran_fondo(size):
    weeks = {}
    for method in ("coggan", "pyramidal", "friel"):
        weeks[method] = [
            {(s["day"], s["template"], str(s["params"])) for s in w["sessions"]}
            for w in _template(method, "gran_fondo", size)["weeks"]
            if w["kind"] in ("load", "peak")
        ]
    for one, other in itertools.combinations(weeks.values(), 2):
        same = sum(a == b for a, b in zip(one, other, strict=True))
        assert same <= 0.4 * len(one)


@EVERY
@pytest.mark.parametrize("rider", list(RIDERS))
def test_no_start_breaks_a_rule(method, goal, rider):
    """The plan holds for whoever starts, or the outlook says that there is not enough time.
    More weeks never make the outlook worse, and a recovery week is one and no break."""
    kb, base = _tools()
    for days, on in DAYS.items():
        seen = []
        for weeks in WEEKS:
            found = _season(method, goal, rider, days, weeks)
            assert plan_templates.faults(kb, base, found) == [], (days, weeks)
            assert {s["day"] for w in found["weeks"] for s in w["sessions"]} <= set(on)
            seen.append(ORDER.index(_state(method, goal, rider, days, weeks)))
            before: list[float] = []
            for r in plan_templates.card(kb, base, found):
                if r["kind"] == "load":
                    before.append(r["minutes"])
                elif r["kind"] == "recovery" and before:
                    share = r["minutes"] / max(before[-3:])
                    assert 0.55 <= share <= 0.8, (days, weeks, r["to_race"])
        assert seen == sorted(seen), (days, seen)


@EVERY
@pytest.mark.parametrize("limit", [x for x in LIMITS if LIMITS[x]])
def test_a_limit_takes_its_weeks_and_breaks_no_rule(method, goal, limit):
    kb, base = _tools()
    for rider in ("never rides", "trains", "experienced"):
        for days, weeks in ((3, 16), (5, 20), (7, 12)):
            found = _season(method, goal, rider, days, weeks, limit)
            assert plan_templates.faults(kb, base, found) == [], (rider, days, weeks)
            assert not any(_rides(w) for w in found["weeks"] if w["to_race"] in LIMITS[limit])


@EVERY
@pytest.mark.parametrize("measure", ["power", "heart_rate"])
def test_every_workout_works_by_every_measure(method, goal, measure):
    """By power, by heart rate, and by feel without a threshold: the same workout, with a
    target of the measure or in words how it feels."""
    kb, base = _tools()
    by, feel = (
        plan_templates.measured(kb, base, "ride", x, goal) for x in (measure, plan_templates.FEEL)
    )
    different = {
        (s["template"], *sorted(s["params"].items())): s
        for size in SIZES
        for w in _template(method, goal, size)["weeks"]
        for s in _rides(w)
    }
    aimed = 0
    for s in different.values():
        made = workout_library.render(s["template"], "en", by, **s["params"])
        plain = workout_library.render(s["template"], "en", feel, **s["params"])
        assert (made["seconds"], made["name"]) == (plain["seconds"], plain["name"])
        for step, _, _ in plan_templates._pieces(workout_model.parse_intervals(made["text"]).steps):
            target = step.get("target") or {}
            if target.get("low"):
                assert target["type"] == plan_templates.TARGET[measure]
                aimed += 1
            else:
                assert "RPE" in step["cue"]
    assert aimed > len(different)


@pytest.mark.parametrize("measure", ["power", "heart_rate"])
def test_easy_riding_is_never_as_hard_as_race_pace(measure):
    for goal in ("time_trial", "road_race", "gran_fondo"):
        table = plan_templates.targets(_tools()[0], "ride", measure, goal)
        assert table["race"]["target"]["low"] >= table["easy"]["target"]["high"] - 3


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize(("method", "goal"), [*PAIRS, ("pyramidal", "10k"), ("8020", "marathon")])
def test_any_day_for_the_long_session_keeps_the_hard_work(method, goal, size):
    """Who can train on every day: the wish counts, and the other days move along with it."""
    kb, base = _tools()
    keys = {}
    for day in ("", *plan_templates.DAYS):
        start = Start(longest=90, week=240, quality=15, long_day=day)
        found = plan_templates.season(kb, base, method, goal, size, weeks=16, start=start)
        assert not plan_templates.faults(kb, base, found), day
        sessions = [s for w in found["weeks"] for s in w["sessions"]]
        longs = {s["day"] for s in sessions if s["role"] == "long"}
        assert longs == {day} if day else len(longs) == 1
        keys[day] = sum(s["role"] == "key" for s in sessions)
    assert min(keys.values()) >= keys[""] - 1, keys


@EVERY
def test_the_hard_work_builds_up(method, goal):
    """In the base every key session holds at least what the one before it held."""
    kb, base = _tools()
    for size in SIZES:
        rows = plan_templates.card(kb, base, _template(method, goal, size))
        keys = [r["key_work"] for r in rows if (r["kind"], r["phase"]) == ("load", "base")]
        assert keys == sorted(keys), size


def test_the_check_sees_what_is_taken_out_of_a_template():
    """Race pace out of the long rides, strength at once a week: each is a fault."""
    kb, base = _tools()
    m, g = kb["methods"]["coggan"], kb["goals"]["gran_fondo"]
    once = {k: min(n, 1) for k, n in m["strength"].items()}
    sizes = {k: {x: v for x, v in z.items() if x != "long_race"} for k, z in g["sizes"].items()}
    without = {
        "without its race pace": {"goals": {"gran_fondo": {**g, "sizes": sizes, "long_race": []}}},
        "times strength": {"methods": {"coggan": {**m, "strength": once}}},
    }
    for size in SIZES:
        for words, change in without.items():
            other = {**kb, **{k: {**kb[k], **v} for k, v in change.items()}}
            made = plan_templates.season(other, base, "coggan", "gran_fondo", size)
            assert any(words in f for f in plan_templates.faults(kb, base, made)), (size, words)


def test_a_gran_fondo_asks_a_day_in_the_saddle():
    """Four hours in the longest ride; from nothing that takes months and stays tight.
    What lacks is said in words of riding."""
    kb, base = _tools()
    for method, goal in PAIRS:
        if goal != "gran_fondo":
            continue
        assert _state(method, goal, "never rides", 4, 12) == "not_enough"
        assert _state(method, goal, "never rides", 4, 24) == "tight"
        assert _state(method, goal, "experienced", 5, 8) == "on_course"
        said = plan_templates.outlook(kb, base, _season(method, goal, "never rides", 4, 12))
        assert {"ride", "from_nothing"} <= {r["code"] for r in said["reasons"]}
        for r in said["reasons"]:
            words = plan_texts._template_lacks([r], i18n.translator("en"))
            assert "run" not in words.lower(), words


@EVERY
@pytest.mark.parametrize("rider", ["trains", "experienced"])
def test_no_load_week_falls_far_below_the_ones_before(method, goal, rider):
    """A second hard session on few days never costs the week its riding."""
    kb, base = _tools()
    for days in DAYS:
        for weeks in (16, 24):
            most = 0.0
            for r in plan_templates.card(kb, base, _season(method, goal, rider, days, weeks)):
                if (r["kind"], r["phase"]) in {("load", "base"), ("load", "build")}:
                    assert r["minutes"] >= 0.8 * most, (days, weeks, r["to_race"])
                    most = max(most, r["minutes"])


@EVERY
def test_from_nothing_nothing_hard_comes_first(method, goal):
    kb, _ = _tools()
    calm = kb["rules"]["easy_weeks_from_nothing"]
    for days in DAYS:
        for weeks in (12, 20, 36):
            found = _season(method, goal, "never rides", days, weeks)
            for w in found["weeks"][:calm]:
                assert {s["template"] for s in _rides(w)} == {"ride_endurance", "ride_long"}


@EVERY
def test_a_little_riding_never_reads_worse_than_none(method, goal):
    kb, base = _tools()

    def state(longest, week, weeks):
        start = Start(longest=longest, week=week, quality=0, days=DAYS[3])
        size = plan_templates.size_for(kb, goal, start)
        made = plan_templates.season(kb, base, method, goal, size, weeks=weeks, start=start)
        return ORDER.index(plan_templates.outlook(kb, base, made)["state"])

    for weeks in (8, 10, 12, 18, 24, 36):
        none, *little = [state(*r, weeks) for r in ((0, 0), (5, 5), (15, 30), (30, 60))]
        assert min(little) >= none, (weeks, none, little)


# --- in the app: the checks of the plan audit -------------------------------------------------


@pytest.fixture(scope="module")
def installed():
    with plan_audit.fresh_install() as rt:
        for metric, value in (("ftp", 240), ("lthr", 165)):
            thresholds.set_value(
                rt.engine, sport="bike", metric=metric, value=value, today=plan_audit.TODAY
            )
        yield rt


class _Case(plan_audit.Case):
    def settings(self):
        said = {"longest": 120, "week": 330, "quality": 25}
        day = plan_audit.TODAY.isoformat()
        return {
            **super().settings(),
            "builder": "template",
            "starting_point": {"day": day, "ride": said},
        }


@EVERY
def test_the_plan_audit_finds_nothing(installed, monkeypatch, method, goal):
    monkeypatch.setenv(template_season.ENV, "1")
    context = plan_invariants.Context.load(installed.engine)
    case = _Case(method=method, sport="ride", distance=goal, weeks=24, hours=(3, 12), recent=True)
    season, refused, error = plan_audit.build(installed, case)
    assert season is not None, (refused, error)
    assert season[template_season.RECORD]["kind"] == "template"
    case = context.resolved(case)
    plan = context.plan(case)
    kb = context.season_kb(plan)
    for check in plan_invariants.SEASON_CHECKS:
        if check.__name__ in OF_THE_CALCULATION:
            continue
        found = check(context, case, season, plan, kb)
        if check.__name__ == "_limits":
            # The longest ride per phase and the short easy ones of a lighter week are the
            # template's own.
            full = {
                s["date"] for w in season["weeks"] if w["kind"] == "load" for s in w["sessions"]
            }
            found = [
                f
                for f in found
                if not f.seen.startswith("ride long")
                and (f.where in full or not (f.seen.startswith("ride easy") and "< min" in f.seen))
            ]
        if check.__name__ == "_long_grows":  # the peak week is shorter on purpose
            peak = {w["start"] for w in season["weeks"] if w["phase"] == "peak"}
            found = [f for f in found if f.where not in peak]
        assert found == [], check.__name__
    for w in season["weeks"]:
        assert w["sports"]["ride"] == round(
            sum(s["minutes"] for s in w["sessions"] if s["sport"] == "ride") / 60, 2
        )
