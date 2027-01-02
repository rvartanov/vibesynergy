"""Every running goal with every method that has a template for it: from somebody who never ran
to an experienced runner, on three to seven days, with 6 to 40 weeks to the race."""

from __future__ import annotations

import itertools
from functools import cache

import pytest

from vibesynergy.query import (
    plan_audit,
    plan_invariants,
    plan_templates,
    template_season,
    thresholds,
    workout_library,
    workout_method,
    workout_model,
)
from vibesynergy.query.plan_templates import Start

SIZES = ("small", "middle", "large")
WEEKS = (6, 8, 10, 12, 16, 20, 24, 30, 36, 40)
DAYS = {
    3: ("tue", "thu", "sun"),
    4: ("tue", "thu", "sat", "sun"),
    5: ("tue", "wed", "fri", "sat", "sun"),
    7: plan_templates.DAYS,
}
# Longest run, usual week and hard minutes in one session. The age of the athlete is no input of
# a template: a masters athlete is one who starts from what they do now.
RUNNERS = {
    "never ran": (0, 0, 0),
    "runs a little": (20, 50, 0),
    "runs weekly": (45, 150, 0),
    "masters athlete": (60, 160, 12),
    "trains": (70, 240, 20),
    "experienced": (150, 550, 40),
}
LIMITS: dict[str, tuple[int, ...]] = {"none": (), "a week": (3,), "four weeks": (7, 6, 5, 4)}


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


def _pairs():
    kb = _tools()[0]
    return [
        (method, goal)
        for goal, g in kb["goals"].items()
        for method, m in kb["methods"].items()
        if g["sport"] == "run"
        and (goal in m.get("keys", {}) or (plan_templates.keys_for(m, goal, g) and "keys_of" in g))
    ]


PAIRS = _pairs()
NEW = [p for p in PAIRS if p not in {("pyramidal", "10k"), ("pyramidal", "half")}]
IDS = ["-".join(p) for p in NEW]


@cache
def _season(method, goal, runner, days, weeks, limit="none"):
    kb, base = _tools()
    longest, week, quality = RUNNERS[runner]
    off = frozenset((left, d) for left in LIMITS[limit] for d in plan_templates.DAYS)
    start = Start(longest=longest, week=week, quality=quality, days=DAYS[days], off=off)
    size = plan_templates.size_for(kb, goal, start)
    return plan_templates.season(kb, base, method, goal, size, weeks=weeks, start=start)


def _state(*who) -> str:
    return plan_templates.outlook(*_tools(), _season(*who))["state"]


def _rows(*who):
    return plan_templates.card(*_tools(), _season(*who))


def test_the_running_goals_have_a_template():
    goals = ("5k", "10k", "15k", "10mi", "half", "marathon")
    wanted = {(m, g) for m in ("pyramidal", "polarised", "8020") for g in goals}
    assert set(PAIRS) == wanted - {("pyramidal", "half")}  # that one has the keys of any run


def _efforts(method, goal, size):
    """Per kind of week the minutes of each effort of the runs, warm-up and rest included."""
    kb, base = _tools()
    plain = plan_templates.measured(kb, base, "run", plan_templates.FEEL, goal)
    for w in plan_templates.season(kb, base, method, goal, size)["weeks"]:
        found: dict[str, float] = {}
        for s in w["sessions"]:
            if s["role"] == "strength":
                continue
            steps = plan_templates.build(plain, s["template"], s["params"])
            for step, seconds, times in plan_templates._pieces(steps):
                name = step.get(plan_templates.EFFORT)
                found[name] = found.get(name, 0.0) + seconds * times / 60
        yield w, found


# The lowest target of work that counts as hard for the method, in % of threshold pace, and how
# much of the hard minutes may lie between easy and that: race pace of a long race. That of 15 km
# lies on the threshold, where 80/20 is hard already.
HARD_FROM = {"polarised": 101, "8020": 97}
BETWEEN = {
    ("polarised", "15k"): 0.2,
    ("polarised", "10mi"): 0.2,
    ("8020", "10mi"): 0.3,
    ("polarised", "half"): 0.2,
    ("polarised", "marathon"): 0.4,
    ("8020", "half"): 0.3,
    ("8020", "marathon"): 0.5,
}


@pytest.mark.parametrize("goal", ["5k", "10k", "15k", "10mi", "half", "marathon"])
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("method", list(HARD_FROM))
def test_each_method_trains_as_it_says(method, goal, size):
    """Polarised is easy or above threshold, 80/20 easy or from threshold on: measured by the
    targets of the work, not by its names. Only race pace of a long race lies between, for a
    part of the hard work, and in the last weeks."""
    paces = _tools()[0]["measures"]["run"]
    top = paces["easy"]["pace"][1]
    hard, between, minutes = 0.0, 0.0, 0.0
    for w, found in _efforts(method, goal, size):
        minutes += sum(found.values())
        for effort, held in found.items():
            target = paces["race"][goal] if effort == "race" else paces.get(effort, {})
            low, high = target.get("pace", (0, 0))  # by feel: strides and the test
            if w["kind"] == "race" or high <= top:
                continue
            hard += held
            if low < HARD_FROM[method]:
                between += held
                assert (method, goal) in BETWEEN and w["to_race"] <= 7, (w["to_race"], effort)
    assert hard > 0.04 * minutes
    assert between <= BETWEEN.get((method, goal), 0) * hard
    if (method, goal) in BETWEEN:
        assert between  # without any race pace the preparation is not whole


@pytest.mark.parametrize("size", SIZES)
def test_two_methods_give_two_plans_for_a_marathon(size):
    """Recovery, taper and race pace are the distance's own; the hard work is the method's."""
    weeks = {}
    for method in ("pyramidal", "8020", "polarised"):
        found = plan_templates.season(*_tools(), method, "marathon", size)
        weeks[method] = [
            {(s["day"], s["template"], str(s["params"])) for s in w["sessions"]}
            for w in found["weeks"]
            if w["kind"] in ("load", "peak")
        ]
    for one, other in itertools.combinations(weeks.values(), 2):
        same = sum(a == b for a, b in zip(one, other, strict=True))
        assert same <= 0.4 * len(one)


@pytest.mark.parametrize(("method", "goal"), NEW, ids=IDS)
def test_every_size_is_whole_and_without_a_fault(method, goal):
    kb, base = _tools()
    for size in SIZES:
        found = plan_templates.season(kb, base, method, goal, size)
        assert plan_templates.faults(kb, base, found) == [], size
        assert plan_templates.outlook(kb, base, found)["state"] == "on_course", size
        rows = plan_templates.card(kb, base, found)
        easy = kb["methods"][method]["easy_share_week"]
        assert min(r["easy_share"] for r in rows) >= easy, size
        strong = [w for w in found["weeks"] if any(s["role"] == "strength" for s in w["sessions"])]
        assert len(strong) >= len(rows) - kb["goals"][goal]["taper_weeks"], size


@pytest.mark.parametrize(("method", "goal"), NEW, ids=IDS)
@pytest.mark.parametrize("runner", list(RUNNERS))
def test_no_start_breaks_a_rule(method, goal, runner):
    """The plan holds for whoever starts, or the outlook says that there is not enough time.
    More weeks never make the outlook worse."""
    kb, base = _tools()
    order = ["not_enough", "tight", "on_course"]
    for days, on in DAYS.items():
        seen = []
        for weeks in WEEKS:
            found = _season(method, goal, runner, days, weeks)
            assert plan_templates.faults(kb, base, found) == [], (days, weeks)
            assert {s["day"] for w in found["weeks"] for s in w["sessions"]} <= set(on)
            seen.append(order.index(_state(method, goal, runner, days, weeks)))
        assert seen == sorted(seen), (days, seen)


@pytest.mark.parametrize(("method", "goal"), NEW, ids=IDS)
@pytest.mark.parametrize("limit", [x for x in LIMITS if LIMITS[x]])
def test_a_limit_takes_its_weeks_and_breaks_no_rule(method, goal, limit):
    kb, base = _tools()
    for runner in ("never ran", "trains", "experienced"):
        for days, weeks in ((3, 16), (5, 20), (7, 12)):
            found = _season(method, goal, runner, days, weeks, limit)
            assert plan_templates.faults(kb, base, found) == [], (runner, days, weeks)
            for w in found["weeks"]:
                if w["to_race"] in LIMITS[limit]:
                    assert all(s["role"] == "strength" for s in w["sessions"])


@pytest.mark.parametrize(("method", "goal"), NEW, ids=IDS)
@pytest.mark.parametrize("measure", [*plan_templates.MEASURES, plan_templates.FEEL])
def test_every_workout_works_by_every_measure(method, goal, measure):
    """By pace, heart rate and power, and by feel without a threshold: the same workout, with
    a target of the measure or in words how it feels."""
    kb, base = _tools()
    race = kb["goals"][goal]["race"]
    by, feel = (
        plan_templates.measured(kb, base, "run", x, race) for x in (measure, plan_templates.FEEL)
    )
    different = {
        (s["template"], *sorted(s["params"].items())): s
        for size in SIZES
        for w in plan_templates.season(kb, base, method, goal, size)["weeks"]
        for s in w["sessions"]
        if s["role"] != "strength"
    }
    for s in different.values():
        made = workout_library.render(s["template"], "en", by, **s["params"])
        plain = workout_library.render(s["template"], "en", feel, **s["params"])
        assert (made["seconds"], made["name"]) == (plain["seconds"], plain["name"])
        for step, _, _ in plan_templates._pieces(workout_model.parse_intervals(made["text"]).steps):
            target = step.get("target") or {}
            if target.get("low"):
                assert target["type"] == plan_templates.TARGET[measure]
            else:
                assert "RPE" in step["cue"]


# --- the marathon ----------------------------------------------------------------------------

MARATHONS = [p for p in NEW if p[1] == "marathon"]


@pytest.mark.parametrize(("method", "goal"), MARATHONS, ids=[p[0] for p in MARATHONS])
def test_the_longest_run_of_a_marathon_has_a_limit_in_time(method, goal):
    """Also for a slow runner: at most two and a half hours, at least that near the goal, and
    never more than a tenth or five minutes longer than the longest of the month before."""
    for days in (4, 5, 7):
        rows = _rows(method, goal, "trains", days, 24)
        longs = [r["long"] for r in rows]
        assert max(longs) == 150
        for n in range(1, len(longs)):
            before = max(longs[max(n - 4, 0) : n])
            assert longs[n] <= max(before * 1.1, before + 5) + 1e-6
        taper = [r["minutes"] for r in rows if r["kind"] in ("peak", "taper", "race")]
        assert len(taper) == 4 and taper == sorted(taper, reverse=True)


@pytest.mark.parametrize(("method", "goal"), MARATHONS, ids=[p[0] for p in MARATHONS])
def test_a_marathon_asks_time(method, goal):
    """From nothing it takes most of a year and stays tight; on three days it is not enough;
    under twelve weeks nobody gets a plan, whatever they run now."""
    kb, base = _tools()
    for days in (3, 4, 5, 7):
        assert _state(method, goal, "never ran", days, 24) == "not_enough"
        assert _state(method, goal, "never ran", days, 30) == "not_enough"
        assert _state(method, goal, "experienced", days, 10) == "not_enough"
    assert _state(method, goal, "never ran", 3, 40) == "not_enough"
    assert _state(method, goal, "never ran", 4, 36) == "tight"
    short = plan_templates.outlook(kb, base, _season(method, goal, "experienced", 5, 10))
    assert {"code": "weeks", "reached": 10, "wanted": 12} in short["reasons"]
    assert "weeks" not in {
        r["code"]
        for r in plan_templates.outlook(kb, base, _season(method, goal, "experienced", 5, 12))[
            "reasons"
        ]
    }


def test_who_never_ran_can_do_the_five_kilometres():
    kb, base = _tools()
    for method, goal in NEW:
        if goal != "5k":
            continue
        assert _state(method, goal, "never ran", 3, 8) == "not_enough"
        said = plan_templates.outlook(kb, base, _season(method, goal, "never ran", 3, 12))
        assert said["state"] == "tight" and [r["code"] for r in said["reasons"]] == ["from_nothing"]
        assert _state(method, goal, "runs a little", 3, 12) == "on_course"


@pytest.mark.parametrize(("method", "goal"), MARATHONS, ids=[p[0] for p in MARATHONS])
def test_the_taper_of_a_marathon_goes_down_by_its_own_shares(method, goal):
    """The two weeks before the race week each have their own share of a full week."""
    kb, base = _tools()
    shares = kb["goals"][goal]["week_shares"]
    seasons = [plan_templates.season(kb, base, method, goal, size) for size in SIZES]
    seasons += [_season(method, goal, "trains", days, 24) for days in (4, 5, 7)]
    for found in seasons:
        rows = {r["to_race"]: r["minutes"] for r in plan_templates.card(kb, base, found)}
        full = max(rows.values())
        for left in (2, 1):
            assert rows[left] / full == pytest.approx(shares[f"taper_{left}"], abs=0.12)
        assert rows[1] <= 0.9 * rows[2]


@pytest.mark.parametrize(("method", "goal"), MARATHONS, ids=[p[0] for p in MARATHONS])
def test_the_last_test_before_a_marathon_leaves_room(method, goal):
    for days in (3, 4, 5, 7):
        for weeks in (12, 18, 24, 36):
            found = _season(method, goal, "trains", days, weeks)
            tests = [
                w["to_race"] for w in found["weeks"] for s in w["sessions"] if s["role"] == "test"
            ]
            assert min(tests, default=8) >= 8


def test_enough_for_a_marathon_is_an_average_week():
    """The source speaks of an average over a month, with the easier week in it. One full week
    does not make up for the others."""
    kb, base = _tools()
    found = plan_templates.season(kb, base, "pyramidal", "marathon", "small")
    rows = {r["to_race"]: r["minutes"] for r in plan_templates.card(kb, base, found)}
    wanted = kb["goals"]["marathon"]["enough"]["average"]
    assert sum(rows[n] for n in (6, 5, 4, 3)) / 4 >= wanted
    assert wanted == 40 * 6  # 40 km at 6:00 per km
    half = {**kb["goals"]["marathon"], "enough": {"long": 150, "average": max(rows.values())}}
    asks = {**kb, "goals": {**kb["goals"], "marathon": half}}
    said = plan_templates.outlook(asks, base, found)
    assert [r["code"] for r in said["reasons"]] == ["average"]


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_the_hard_work_builds_up(method, goal):
    """In the base every key session holds at least what the one before it held; where race
    pace comes into the long run, key session and long run together do."""
    kb, base = _tools()
    for size in SIZES:
        found = plan_templates.season(kb, base, method, goal, size)
        rows = plan_templates.card(kb, base, found)
        keys = [r["key_work"] for r in rows if (r["kind"], r["phase"]) == ("load", "base")]
        assert keys == sorted(keys), size
        with_race = [
            r["work"]
            for w, r in zip(found["weeks"], rows, strict=True)
            if r["kind"] == "load" and any(s["template"] == "run_long_race" for s in w["sessions"])
        ]
        assert with_race == sorted(with_race), size


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_a_recovery_week_is_a_recovery_week_and_no_break(method, goal):
    """Also for who runs much on few days: around the method's share of the weeks before it."""
    kb, base = _tools()
    much = ((150, 550), (110, 420), (90, 300), (60, 180))
    for longest, week in much:
        for days in DAYS.values():
            start = Start(longest=longest, week=week, quality=20, days=days)
            size = plan_templates.size_for(kb, goal, start)
            found = plan_templates.season(kb, base, method, goal, size, weeks=20, start=start)
            before: list[float] = []
            for r in plan_templates.card(kb, base, found):
                if r["kind"] == "load":
                    before.append(r["minutes"])
                elif r["kind"] == "recovery" and before:
                    assert 0.55 <= r["minutes"] / max(before[-3:]) <= 0.8, (
                        week,
                        days,
                        r["to_race"],
                    )


def test_the_check_sees_what_is_taken_out_of_a_template():
    """Race pace out of the long runs, strength at once a week, a taper by the method's own
    share: each is a fault of the template."""
    kb, base = _tools()
    m, g = kb["methods"]["pyramidal"], kb["goals"]["marathon"]
    once = {k: min(n, 1) for k, n in m["strength"].items()}
    flat = {k: v for k, v in g["week_shares"].items() if not k.startswith("taper")}
    sizes = {k: {x: v for x, v in z.items() if x != "long_race"} for k, z in g["sizes"].items()}
    without = {
        "a long run without its race pace": {
            "goals": {"marathon": {**g, "sizes": sizes, "long_race": []}}
        },
        "times strength": {"methods": {"pyramidal": {**m, "strength": once}}},
        "of a full week": {"goals": {"marathon": {**g, "week_shares": flat}}},
    }
    for size in SIZES:
        for words, change in without.items():
            if (size, words) == ("small", "of a full week"):
                continue  # rounded to five minutes both tapers of the small size are the same
            other = {**kb, **{k: {**kb[k], **v} for k, v in change.items()}}
            made = plan_templates.season(other, base, "pyramidal", "marathon", size)
            assert any(words in f for f in plan_templates.faults(kb, base, made)), (size, words)


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_from_nothing_nothing_fast_comes_first(method, goal):
    kb, base = _tools()
    calm = kb["rules"]["easy_weeks_from_nothing"]
    assert calm == 4
    for days in DAYS:
        for weeks in (12, 20, 36):
            found = _season(method, goal, "never ran", days, weeks)
            for w in found["weeks"][:calm]:
                kinds = {s["template"] for s in w["sessions"] if s["role"] != "strength"}
                assert kinds == {"run_easy", "run_long"}
                runs = [s for s in w["sessions"] if s["role"] != "strength"]
                long = next(s for s in runs if s["role"] == "long")["params"]["minutes"]
                least = kb["methods"][method]["easy_minutes"][w["kind"]][0]
                assert all(s["params"]["minutes"] <= max(long, least) for s in runs)
            fast = {s["template"] for w in found["weeks"][calm:] for s in w["sessions"]}
            assert "run_strides" in fast
    # An article of the athlete's own from before this rule still gives a plan.
    older = {k: v for k, v in kb["rules"].items() if k != "easy_weeks_from_nothing"}
    start = Start(longest=0, week=0, quality=0, days=DAYS[3])
    made = plan_templates.season({**kb, "rules": older}, base, method, goal, "small", start=start)
    assert plan_templates.faults({**kb, "rules": older}, base, made) == []
    # A plan with strides in those weeks has a fault.
    rushed = {**kb, "rules": {**kb["rules"], "easy_weeks_from_nothing": 0}}
    start = Start(longest=0, week=0, quality=0, days=DAYS[3])
    made = plan_templates.season(rushed, base, method, goal, "small", weeks=20, start=start)
    assert any("from nothing" in f for f in plan_templates.faults(kb, base, made))


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_a_little_running_never_reads_worse_than_none(method, goal):
    """The easy weeks are for who runs nothing at all, and win no time over who runs a little."""
    kb, base = _tools()
    rank = ["not_enough", "tight", "on_course"]

    def state(longest, week, days, weeks):
        start = Start(longest=longest, week=week, quality=0, days=DAYS[days])
        size = plan_templates.size_for(kb, goal, start)
        made = plan_templates.season(kb, base, method, goal, size, weeks=weeks, start=start)
        return rank.index(plan_templates.outlook(kb, base, made)["state"])

    for weeks in (8, 10, 12, 18, 24, 36):
        none, *little = [state(*r, 3, weeks) for r in ((0, 0), (5, 5), (10, 20), (20, 50))]
        assert min(little) >= none, (weeks, none, little)


@pytest.mark.parametrize(("method", "goal"), PAIRS, ids=["-".join(p) for p in PAIRS])
def test_a_plan_from_nothing_stays_one_after_its_first_week(method, goal):
    """The start in the plan's record counts: a week of running makes nobody a runner, and a
    marathon that asked thirty weeks still does."""
    kb, base = _tools()
    for weeks in (16, 36):
        whole = _season(method, goal, "never ran", 5, weeks)
        zero = Start(longest=0, week=0, quality=0, days=DAYS[5])
        run = plan_templates.measured(kb, base, "run", plan_templates.FEEL, goal)
        done = [
            [
                {**s, "did": plan_templates._session(run, s)}
                for s in w["sessions"]
                if s["role"] != "strength"
            ]
            for w in whole["weeks"][:2]
        ]
        later = plan_templates.season(
            kb, base, method, goal, whole["size"], weeks=weeks, start=zero, done=done
        )
        before, after = (plan_templates.outlook(kb, base, x) for x in (whole, later))
        assert before == after
        assert "from_nothing" in {r["code"] for r in after["reasons"]}
        assert plan_templates.faults(kb, base, later) == []


# --- in the app: the checks of the plan audit -------------------------------------------------

# These read the phases and session table of a method article, or the minutes that the week
# calculation keeps per week. A template has its own, and the tests named here hold those.
OF_THE_CALCULATION = {
    "_phase_weeks": "the phases are the template's",
    "_taper": "test_the_taper_of_a_marathon_goes_down_by_its_own_shares",
    "_hours": "_the_hours_follow_the_sessions: strength is in the title, not in a sport",
    "_hours_fields": "the same; the shortest and longest it reads are not the template's",
    "_complete": "the sessions per week are the template's (plan_templates.faults)",
    "_strength_dose": "_strength_as_the_method_asks",
    "_strength_after_key": "strength is on the day of the key session itself",
    "_hard": "plan_templates.faults",
    "_progression": "test_the_hard_work_builds_up",
    "_race_practice": "_race_pace_in_the_last_long_runs: it is in run_long_race, not run_mp",
    "_pacing_consistent": "it reads the easy part of run_long_race as its hard work; see "
    "test_easy_running_is_never_as_hard_as_race_pace",
}


def _the_hours_follow_the_sessions(season) -> None:
    for w in season["weeks"]:
        minutes = {
            sport: sum(s["minutes"] for s in w["sessions"] if (s["sport"] == "strength") is strong)
            for sport, strong in (("run", False), ("strength", True))
        }
        assert w["sports"]["run"] == round(minutes["run"] / 60, 2)
        assert w["hours"] == round(sum(minutes.values()) / 60, 2)
        assert w["hours_detail"]["counted_min"] == sum(minutes.values())


def _strength_as_the_method_asks(kb, method, season) -> None:
    asked = kb["methods"][method]["strength"]
    for w in season["weeks"]:
        kind = f"load_{w['phase']}" if w["phase"] in ("base", "build") else w["phase"]
        kind = w["kind"] if w["kind"] in ("recovery", "taper", "race") else kind
        held = sum(s["sport"] == "strength" for s in w["sessions"])
        assert held == asked[kind], (w["start"], w["phase"], w["kind"])


def _race_pace_in_the_last_long_runs(kb, method, goal, season) -> None:
    loads = [w for w in season["weeks"] if w["kind"] == "load"]  # the peak week too
    asked = plan_templates._long_race(kb, method, goal, "middle")  # as many for every size
    for w in loads[len(loads) - len(asked) :]:
        assert "run_long_race" in {s["template"] for s in w["sessions"]}, w["start"]


@pytest.fixture(scope="module")
def installed():
    with plan_audit.fresh_install() as rt:
        for metric, value in (("lthr", 165), ("threshold_pace", 300)):
            thresholds.set_value(
                rt.engine, sport="run", metric=metric, value=value, today=plan_audit.TODAY
            )
        yield rt


class _Case(plan_audit.Case):
    def settings(self):
        said = {"longest": 75, "week": 240, "quality": 20}
        day = plan_audit.TODAY.isoformat()
        return {
            **super().settings(),
            "builder": "template",
            "starting_point": {"day": day, "run": said},
        }


@pytest.mark.parametrize(("method", "goal"), NEW, ids=IDS)
def test_the_plan_audit_finds_nothing(installed, monkeypatch, method, goal):
    monkeypatch.setenv(template_season.ENV, "1")
    context = plan_invariants.Context.load(installed.engine)
    km = {"15k": 15.0, "10mi": 16.1}.get(goal)  # stored as a custom distance
    case = _Case(
        method=method,
        sport="run",
        distance="custom" if km else goal,
        weeks=24,
        hours=(3, 12),
        recent=True,
        run_km=km,
    )
    season, refused, error = plan_audit.build(installed, case)
    assert season is not None, (refused, error)
    assert season[template_season.RECORD]["kind"] == "template"
    case = context.resolved(case)
    plan = context.plan(case)
    kb = context.season_kb(plan)
    checks = {f.__name__: f for f in plan_invariants.SEASON_CHECKS}
    assert set(OF_THE_CALCULATION) <= set(checks)
    for name, check in checks.items():
        if name in OF_THE_CALCULATION:
            continue
        found = check(context, case, season, plan, kb)
        if name == "_limits":  # the short easy runs of the race week are the template's
            week = season["weeks"][-1]["start"]
            found = [f for f in found if not (f.where >= week and "run easy 20 min" in f.seen)]
        if name == "_long_grows":  # the peak week is shorter on purpose (``peak_share``)
            peak = {w["start"] for w in season["weeks"] if w["phase"] == "peak"}
            found = [f for f in found if f.where not in peak]
        assert found == [], name
    own = _tools()[0]
    _the_hours_follow_the_sessions(season)
    _strength_as_the_method_asks(own, method, season)
    _race_pace_in_the_last_long_runs(own, method, goal, season)


@pytest.mark.parametrize("goal", sorted({goal for _, goal in PAIRS}))
@pytest.mark.parametrize("measure", plan_templates.MEASURES)
def test_easy_running_is_never_as_hard_as_race_pace(goal, measure):
    table = plan_templates.targets(_tools()[0], "run", measure, goal)
    top = table["easy"]["target"]["high"]
    if goal == "5k" and measure == "heart_rate":
        assert "target" not in table["race"]  # too short for a heart rate: by feel
    else:
        assert table["race"]["target"]["low"] >= top
