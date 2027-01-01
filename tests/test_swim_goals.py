"""The swim goals with the CSS method: from somebody who never swims to an experienced
swimmer, fast and slow, on three to seven days, with 6 to 36 weeks to the race."""

from __future__ import annotations

from functools import cache
from itertools import pairwise

import pytest
import template_replay as replay
from test_run_goals import OF_THE_CALCULATION

from vibesynergy import i18n
from vibesynergy.query import (
    plan_audit,
    plan_builder,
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
WEEKS = (6, 9, 12, 20, 36)
DAYS = {
    3: ("tue", "thu", "sat"),
    4: ("tue", "thu", "sat", "sun"),
    5: ("tue", "wed", "fri", "sat", "sun"),
    7: plan_templates.DAYS,
}
# Longest swim, usual week and hard minutes in one session.
SWIMMERS = {
    "never swims": (0, 0, 0),
    "swims a little": (10, 20, 0),
    "swims weekly": (40, 100, 0),
    "trains": (60, 180, 15),
    "experienced": (120, 480, 35),
    "one long swim": (120, 60, 0),
}
# The metres without a rest that a race asks.
GOALS = {"750m": 750, "1500m": 1500, "3800m": 3000, "5k_swim": 3800}
PACES = (80, 120, 200)  # seconds per 100 m
LIMITS: dict[str, tuple[int, ...]] = {"none": (), "a week": (3,), "four weeks": (7, 6, 5, 4)}
IN_MINUTES = {"_long_reaches", "_long_reaches_max", "_long_grows"}
ORDER = ["not_enough", "tight", "on_course"]
EVERY = pytest.mark.parametrize("goal", list(GOALS))


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


@cache
def _plain(goal):
    race = _tools()[0]["goals"][goal]["race"]
    return plan_templates.measured(*_tools(), "swim", plan_templates.FEEL, race)


@cache
def _season(goal, swimmer, days, weeks, css=120, limit="none"):
    kb, base = _tools()
    longest, week, quality = SWIMMERS[swimmer]
    off = frozenset((left, d) for left in LIMITS[limit] for d in plan_templates.DAYS)
    start = Start(longest=longest, week=week, quality=quality, days=DAYS[days], off=off, css=css)
    size = plan_templates.size_for(kb, goal, start)
    return plan_templates.season(kb, base, "css", goal, size, weeks=weeks, start=start)


@cache
def _template(goal, size):
    return plan_templates.season(*_tools(), "css", goal, size)


def _state(*who) -> str:
    return plan_templates.outlook(*_tools(), _season(*who))["state"]


def _swims(week):
    return [s for s in week["sessions"] if s["role"] != "strength"]


def test_the_swim_goals_have_a_template():
    kb = _tools()[0]
    goals = [goal for goal, g in kb["goals"].items() if g["sport"] == "swim"]
    assert goals == list(GOALS)
    for goal in goals:
        found = {m for m in kb["methods"] if template_season.has_template(kb, goal, m)}
        assert found == {"css"}
    # A distance can be a race in two sports.
    for sport, goal in (("run", "5k"), ("swim", "5k_swim")):
        assert template_season._goal(kb, {"sport": sport, "distance": "5k"}) == goal
        assert template_season.has_template(kb, goal, "css") == (sport == "swim")


@EVERY
def test_every_size_is_whole_and_without_a_fault(goal):
    kb, base = _tools()
    for size in SIZES:
        found = _template(goal, size)
        assert plan_templates.faults(kb, base, found) == [], size
        assert plan_templates.outlook(kb, base, found)["state"] == "on_course", size
        rows = plan_templates.card(kb, base, found)
        assert min(r["easy_share"] for r in rows) >= kb["methods"]["css"]["easy_share_week"]
        assert max(r["continuous"] for r in rows) >= GOALS[goal], size


@EVERY
@pytest.mark.parametrize("size", SIZES)
def test_the_weeks_are_those_of_the_method(goal, size):
    """Mostly easy, the threshold in every load week of the base, race pace in the build, a
    long swim every week, and a test every 8 weeks in a recovery week."""
    kb, base = _tools()
    found = _template(goal, size)
    for phase, keys in (("base", {"swim_css"}), ("build", {"swim_css", "swim_race"})):
        weeks = [w for w in found["weeks"] if (w["kind"], w["phase"]) == ("load", phase)]
        assert weeks
        held = [plan_templates._session(_plain(goal), s) for w in weeks for s in _swims(w)]
        easy = 1 - sum(x["work"] for x in held) / sum(x["minutes"] for x in held)
        # Swim Smooth has two of three sessions near CSS; the best swimmers are 77% easy.
        assert 0.68 <= easy <= 0.9, phase
        for w in weeks:
            assert keys & {s["template"] for s in _swims(w)}, w["to_race"]
            assert sum(s["role"] == "long" for s in _swims(w)) == 1, w["to_race"]
            assert "swim_technique" in {s["template"] for s in _swims(w)}, w["to_race"]
        # The threshold never leaves the plan, and the build has the pace of the race too.
        short = goal in ("750m", "1500m") and phase == "build"  # race pace is at CSS or above
        wanted = keys - {"swim_css"} if short else keys
        assert wanted <= {s["template"] for w in weeks for s in _swims(w)}, phase
    rows = plan_templates.card(kb, base, found)
    keys = [r["key_work"] for r in rows if (r["kind"], r["phase"]) == ("load", "base")]
    assert keys == sorted(keys)
    tests = [
        w["to_race"]
        for w in found["weeks"]
        if "swim_css_test" in {s["template"] for s in _swims(w)}
    ]
    assert tests
    assert all(w["kind"] == "recovery" for w in found["weeks"] if w["to_race"] in tests)
    assert all(a - b == 8 for a, b in pairwise(tests))


@EVERY
@pytest.mark.parametrize("swimmer", list(SWIMMERS))
def test_no_start_breaks_a_rule(goal, swimmer):
    """The plan holds for whoever starts, or the outlook says that there is not enough time.
    More weeks never make the outlook worse, and a recovery week is one and no break."""
    kb, base = _tools()
    for days in (3, 4, 5):  # seven days give nearly the weeks of five: the tests below
        on = DAYS[days]
        seen = []
        for weeks in WEEKS:
            found = _season(goal, swimmer, days, weeks)
            assert plan_templates.faults(kb, base, found) == [], (days, weeks)
            assert {s["day"] for w in found["weeks"] for s in w["sessions"]} <= set(on)
            seen.append(ORDER.index(_state(goal, swimmer, days, weeks)))
            before: list[float] = []
            for r in plan_templates.card(kb, base, found):
                if r["kind"] == "load":
                    before.append(r["minutes"])
                elif r["kind"] == "recovery" and before:
                    share, most = r["minutes"] / max(before[-3:]), max(before[-3:])
                    # A week of two or three of the shortest swims has nothing smaller to give.
                    low, high = (0.55, 0.8) if most >= 150 else (0.5, 0.95)
                    assert low <= share <= high, (days, weeks, r["to_race"])
        assert seen == sorted(seen), (days, seen)


@EVERY
@pytest.mark.parametrize("css", PACES)
def test_a_fast_and_a_slow_swimmer_get_their_own_metres(goal, css):
    """The same rules at every pace. A slower swimmer swims fewer metres and no more time in
    a session than the season gives it."""
    kb, base = _tools()
    for swimmer, days, weeks in (
        ("never swims", 3, 24),
        ("swims weekly", 3, 16),
        ("trains", 4, 12),
        ("experienced", 5, 20),
    ):
        found = _season(goal, swimmer, days, weeks, css)
        assert plan_templates.faults(kb, base, found) == [], swimmer
        for s in (s for w in found["weeks"] for s in _swims(w) if "minutes" in s["params"]):
            made = plan_templates.in_metres(_plain(goal), s["template"], s["params"], css)
            assert "minutes" not in made
            held = plan_templates._session(_plain(goal), {**s, "params": made}, css)
            assert held == plan_templates._session(_plain(goal), s, css)
            shortest = 0.26 * css  # minutes: 200 m to begin, two times 200 m, 200 m to end
            assert held["minutes"] <= max(s["params"]["minutes"], shortest) + 1e-6
    params = {"minutes": 60}
    fast, slow = (plan_templates.in_metres(_plain(goal), "swim_long", params, c) for c in (80, 200))
    assert fast["reps"] * fast["metres"] > slow["reps"] * slow["metres"]


@EVERY
@pytest.mark.parametrize("limit", [x for x in LIMITS if LIMITS[x]])
def test_a_limit_takes_its_weeks_and_breaks_no_rule(goal, limit):
    kb, base = _tools()
    for swimmer in ("never swims", "trains", "experienced"):
        for days, weeks in ((3, 16), (5, 20), (7, 12)):
            found = _season(goal, swimmer, days, weeks, 120, limit)
            assert plan_templates.faults(kb, base, found) == [], (swimmer, days, weeks)
            assert not any(_swims(w) for w in found["weeks"] if w["to_race"] in LIMITS[limit])


@EVERY
def test_every_workout_works_by_pace_and_by_feel(goal):
    """Every step has a swim zone as its pace, and says how it feels."""
    kb, base = _tools()
    race = kb["goals"][goal]["race"]
    by = plan_templates.measured(kb, base, "swim", "pace", race)
    different = {
        (s["template"], *sorted(s["params"].items())): s
        for size in SIZES
        for w in _template(goal, size)["weeks"]
        for s in _swims(w)
    }
    hard = set()
    for s in different.values():
        params = plan_templates.in_metres(by, s["template"], s["params"])
        made = workout_library.render(s["template"], "en", by, **params)
        plain = workout_library.render(s["template"], "en", _plain(goal), **params)
        assert made["seconds"] == plain["seconds"]
        if s["role"] != "key":
            continue
        for step, _, _ in plan_templates._pieces(workout_model.parse_intervals(made["text"]).steps):
            if (step.get("target") or {}).get("low"):
                hard.add(s["template"])
        assert "RPE" in made["text"] or s["template"] == "swim_css_test", s["template"]
    assert hard >= {"swim_css", "swim_race"}


@EVERY
def test_what_lacks_is_said_in_metres(goal):
    """The longest swim without a rest counts, and from nothing that takes its time."""
    kb, base = _tools()
    assert _state(goal, "never swims", 4, 6) == "not_enough"
    assert _state(goal, "never swims", 4, 36) != "not_enough"
    assert _state(goal, "experienced", 5, 9) == "on_course"
    said = plan_templates.outlook(kb, base, _season(goal, "never swims", 4, 6))["reasons"]
    lack = next(r for r in said if r["code"] == "whole_swim")
    assert lack["reached"] < lack["wanted"] == GOALS[goal]
    words = plan_texts._template_lacks(said, i18n.translator("en"))
    assert f"of {GOALS[goal]} metres" in words.replace(",", "")
    assert "run" not in words.lower()


def test_the_check_sees_that_the_long_swim_is_gone():
    """No swim without a rest: the goal is not reached, however long the sets are."""
    kb, base = _tools()
    for goal in GOALS:
        found = _template(goal, "middle")
        weeks = [
            {
                **w,
                "sessions": [
                    {**s, "template": "swim_long", "params": {"minutes": s["params"]["minutes"]}}
                    if s["role"] == "long" and "minutes" in s["params"]
                    else s
                    for s in w["sessions"]
                ],
            }
            for w in found["weeks"]
        ]
        said = plan_templates.outlook(kb, base, {**found, "weeks": weeks})
        assert said["state"] == "not_enough"


@EVERY
def test_from_nothing_nothing_hard_comes_first(goal):
    calm = _tools()[0]["rules"]["easy_weeks_from_nothing"]
    for days in DAYS:
        for weeks in (12, 24, 36):
            for w in _season(goal, "never swims", days, weeks)["weeks"][:calm]:
                assert {s["template"] for s in _swims(w)} <= {"swim_technique", "swim_long"}


@EVERY
def test_a_little_swimming_never_reads_worse_than_none(goal):
    kb, base = _tools()

    def state(longest, week, weeks):
        start = Start(longest=longest, week=week, quality=0, days=DAYS[3])
        size = plan_templates.size_for(kb, goal, start)
        made = plan_templates.season(kb, base, "css", goal, size, weeks=weeks, start=start)
        return ORDER.index(plan_templates.outlook(kb, base, made)["state"])

    for weeks in (8, 12, 18, 20, 24, 36):
        none, *little = [state(*s, weeks) for s in ((0, 0), (5, 5), (10, 20), (25, 50))]
        assert min(little) >= none, (weeks, none, little)


@EVERY
@pytest.mark.parametrize("css", [95, 170])
def test_who_swims_now_and_then_gets_a_plan_that_follows(goal, css):
    """Looked at again every week, also with sessions left out: no rule breaks, and who does
    everything reaches at least what who misses a third reaches."""
    kb, base = _tools()
    start = Start(longest=60, week=180, quality=15, days=DAYS[4], css=css)
    names = ("css", goal, plan_templates.size_for(kb, goal, start))
    player = replay.Replay(kb, base, names)
    whole = player.run(16, start, replay.everything)
    assert whole[-1].state == "on_course"
    for seed in range(3):
        found = player.run(16, start, replay.now_and_then(seed, 0.67))
        assert [f for w in found for f in w.faults] == [], seed
        assert ORDER.index(found[-1].state) <= ORDER.index(whole[-1].state)
        assert sum(w.planned for w in found) <= sum(w.planned for w in whole) + 1e-6


@pytest.mark.parametrize("goal", ["1500m", "3800m", "5k_swim"])
def test_a_slow_swimmer_who_does_the_plan_keeps_the_plan(goal):
    """A swim lasts a little less than its minutes. Also where the long swim makes room for
    another one, a plan done as it was laid out stays that plan."""
    start = Start(css=180, longest=30, week=80)
    player = replay.Replay(*_tools(), ("css", goal, "middle"))
    whole = player.look(None, start, [])["weeks"]
    done = [
        [
            s if s["role"] == "strength" else {**s, "did": player.session(s, start)[1]}
            for s in w["sessions"]
        ]
        for w in whole[:4]
    ]
    weeks = player.look(None, start, done)["weeks"]
    assert [w["sessions"] for w in weeks[4:]] == [w["sessions"] for w in whole[4:]]


@pytest.mark.parametrize("much", [(80, 240, 30), (120, 480, 40)])
@pytest.mark.parametrize("days", [4, 5, 7])
@EVERY
def test_who_swims_much_gets_both_key_swims_every_week(goal, days, much):
    """The method has a second key swim from four days a week, in the base too, and about three
    quarters of the swimming easy."""
    kb, base = _tools()
    longest, week, quality = much
    start = Start(longest=longest, week=week, quality=quality, days=DAYS[days])
    size = plan_templates.size_for(kb, goal, start)
    season = plan_templates.season(kb, base, "css", goal, size, weeks=20, start=start)
    assert plan_templates.faults(kb, base, season) == []
    load = [w for w in season["weeks"] if w["kind"] == "load"]
    assert {sum(s["role"] == "key" for s in w["sessions"]) for w in load} == {2}
    rows = [r for r in plan_templates.card(kb, base, season) if r["kind"] == "load"]
    easy = sum(r["easy_share"] * r["minutes"] for r in rows) / sum(r["minutes"] for r in rows)
    assert 70 <= easy <= 85


@EVERY
@pytest.mark.parametrize("swimmer", ["never swims", "swims weekly", "trains"])
@pytest.mark.parametrize("css", [80, 170])
def test_swimming_without_a_stop_grows_to_the_first_swim_without_any(goal, swimmer, css):
    method = _plain(goal)
    for weeks in (9, 20, 36):
        longest, seen = 0.0, 0
        for week in _season(goal, swimmer, 4, weeks, css)["weeks"]:
            held = [
                (s, plan_templates._session(method, s, css)["metres"])
                for s in _swims(week)
                if s["role"] != "test"
            ]
            for s, metres in held:
                if s["template"] == "swim_continuous" and not seen:
                    seen = metres
                    assert metres <= 2.5 * longest + 1e-6, (weeks, week["to_race"], longest)
            longest = max([longest, *(metres for _, metres in held)])
        assert seen or _state(goal, swimmer, 4, weeks, css) == "not_enough", weeks


@EVERY
@pytest.mark.parametrize("css", [80, 120, 160, 200])
def test_a_set_at_the_threshold_has_a_most_in_minutes_for_a_slow_swimmer(goal, css):
    """A cap of 36 minutes, and it leaves a real set."""
    most = [
        plan_templates._session(_plain(goal), s, css)["threshold"]
        for w in _season(goal, "experienced", 4, 20, css)["weeks"]
        for s in _swims(w)
        if s["role"] == "key"
    ]
    assert 10 <= max(most) <= 36


@EVERY
def test_a_long_swim_says_it_is_easy_as_it_is_counted(goal):
    method = _plain(goal)
    for ident, params in (
        ("swim_long", {"reps": 2, "metres": 600}),
        ("swim_continuous", {"hundreds": 15}),
    ):
        assert not plan_templates._session(method, {"template": ident, "params": params})["work"]
        for language, word in (("en", "Easy"), ("nl", "Rustig")):
            text = workout_library.render(ident, language, method, **params)["text"]
            assert word in text and "RPE 3-4" in text
            assert "Moderate" not in text and "Middel" not in text


def test_race_pace_in_the_water_is_slower_for_a_longer_race():
    kb = _tools()[0]
    race = kb["measures"]["swim"]["race"]
    zones = [race[kb["goals"][g]["race"]]["pace_zone"][0] for g in GOALS]
    assert zones == sorted(zones, reverse=True)
    # Zone 4 is at the threshold, and only that counts as threshold work.
    for goal, zone in zip(GOALS, zones, strict=True):
        counts = plan_templates.effort(kb, "race", kb["goals"][goal]["race"])["counts"]
        assert (counts == "threshold") == (zone >= 4), goal


def test_the_first_key_swim_follows_on_the_minutes_of_a_fast_and_a_slow_swimmer():
    """Twelve minutes at the threshold are more metres for a fast swimmer."""
    rungs = [["swim_css", n, 100] for n in (5, 6, 7, 8, 10, 12)]
    first = [plan_templates._entry(rungs, 12, css)[0][1] for css in (80, 120, 200)]
    assert first == [10, 6, 5]


def test_more_weeks_bring_a_slow_swimmer_further():
    """The long swim makes room for a third swim by what it really takes. Counted in its
    minutes it made none, and the week stood still however many weeks there were."""
    kb, base = _tools()
    start = Start(longest=120, week=60, quality=0, days=("tue", "thu", "sun"), css=200)
    size = plan_templates.size_for(kb, "5k_swim", start)
    states = []
    for weeks in (12, 16, 20, 24):
        season = plan_templates.season(kb, base, "css", "5k_swim", size, weeks=weeks, start=start)
        states.append(plan_templates.outlook(kb, base, season)["state"])
    assert states == sorted(states, key=ORDER.index)
    assert states[2] == "on_course"


# --- in the app: the checks of the plan audit -------------------------------------------------


@pytest.fixture(scope="module")
def installed():
    with plan_audit.fresh_install() as rt:
        thresholds.set_value(
            rt.engine, sport="swim", metric="css", value=110, today=plan_audit.TODAY
        )
        yield rt
    workout_model.set_athlete_css(None)


class _Case(plan_audit.Case):
    def settings(self):
        said = {"longest": 60, "week": 180, "quality": 15}
        day = plan_audit.TODAY.isoformat()
        return {
            **super().settings(),
            "builder": "template",
            "starting_point": {"day": day, "swim": said},
        }


class _Open(_Case):
    def settings(self):
        return {**super().settings(), "type": "open_water"}


def test_a_race_in_open_water_has_the_template_too(installed, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "1")
    case = _Open(method="css", sport="swim", distance="3800m", weeks=20, hours=(2, 8), recent=True)
    season, refused, error = plan_audit.build(installed, case)
    assert season is not None, (refused, error)
    assert season[template_season.RECORD]["goal"] == "3800m"


class _Little(_Case):
    def settings(self):
        out = super().settings()
        out["starting_point"]["swim"] = {"longest": 30, "week": 90, "quality": 0}
        return out


def test_too_little_time_offers_a_shorter_swim(installed, monkeypatch):
    monkeypatch.setenv(template_season.ENV, "1")
    case = _Little(method="css", sport="swim", distance="5k", weeks=8, hours=(2, 8), recent=True)
    with (
        plan_audit.with_races(installed.engine, case),
        plan_builder.pending(case.settings()),
        pytest.raises(plan_builder.Stays) as refused,
    ):
        plan_builder.draft(installed.engine, installed.settings.data_dir, plan_audit.TODAY)
    assert "of 3,800 metres" in str(refused.value)
    assert "or 1500 m on this day" in str(refused.value)


@EVERY
def test_the_plan_audit_finds_nothing(installed, monkeypatch, goal):
    monkeypatch.setenv(template_season.ENV, "1")
    context = plan_invariants.Context.load(installed.engine)
    distance = goal.removesuffix("_swim")
    case = _Case(method="css", sport="swim", distance=distance, weeks=20, hours=(2, 8), recent=True)
    season, refused, error = plan_audit.build(installed, case)
    assert season is not None, (refused, error)
    record = season[template_season.RECORD]
    assert (record["kind"], record["goal"]) == ("template", goal)
    swims = [s for w in season["weeks"] for s in w["sessions"] if s["sport"] == "swim"]
    assert not any("minutes" in s["params"] for s in swims)
    case = context.resolved(case)
    plan = context.plan(case)
    kb = context.season_kb(plan)
    method = _plain(goal)
    easy = [
        workout_model.total_metres(plan_templates.build(method, s["template"], s["params"]))
        for w in season["weeks"]
        if w["kind"] == "load"
        for s in w["sessions"]
        if s["sport"] == "swim" and s["role"] == "easy"
    ]
    assert min(easy) >= 900  # a shorter one is hardly worth the way to the pool
    for check in plan_invariants.SEASON_CHECKS:
        # How far the long swim goes is metres here (below); those checks count minutes at 2:30.
        if check.__name__ in {*OF_THE_CALCULATION, *IN_MINUTES}:
            continue
        found = check(context, case, season, plan, kb)
        if check.__name__ == "_limits":
            # The least is a distance here (below), and a lighter week has short swims on purpose.
            found = [f for f in found if not f.seen.startswith("swim long") and ">" in f.seen]
        assert found == [], check.__name__
    longest = [s["params"]["hundreds"] * 100 for s in swims if s["template"] == "swim_continuous"]
    assert max(longest) >= GOALS[goal]
