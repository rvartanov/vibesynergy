"""Seasons replayed with made-up athletes who miss, skip, or do more (``template_replay``)."""

from __future__ import annotations

import random
from dataclasses import replace
from functools import cache

import pytest
import template_replay as replay

from vibesynergy.query import plan_templates, triathlon_templates, workout_method
from vibesynergy.query.plan_templates import Start
from vibesynergy.query.triathlon_templates import Athlete

STARTER = (("pyramidal", "10k", "small"), 14, Start(longest=30, week=80))
RUNNER = (("pyramidal", "half", "middle"), 16, Start(longest=60, week=230, quality=15))
SPORTS = {
    "swim": Start(longest=60, week=150, quality=10),
    "ride": Start(longest=150, week=300, quality=30),
    "run": Start(longest=75, week=160, quality=20),
}
TRIATHLETE = (("friel", "full", "middle"), 28, Athlete(sports=SPORTS))
EVERYONE = [STARTER, RUNNER, TRIATHLETE]
WHO = ["starter", "runner", "triathlete"]
ORDER = ["not_enough", "tight", "on_course"]


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


def _replay(who, doing) -> list[replay.Week]:
    names, weeks, start = who
    return replay.Replay(*_tools(), names).run(weeks, start, doing)


def _planned(who) -> list[float]:
    return [w.planned for w in _replay(who, replay.everything)]


@pytest.mark.parametrize("who", EVERYONE, ids=WHO)
def test_who_does_the_plan_keeps_the_plan(who):
    """Looking again every week changes nothing when there is nothing to change."""
    found = _replay(who, replay.everything)
    whole = found[0].season["weeks"]
    for n, week in enumerate(found):
        assert week.faults == [] and week.state == "on_course"
        assert [w["sessions"] for w in week.season["weeks"][n:]] == [
            w["sessions"] for w in whole[n:]
        ]


@pytest.mark.parametrize("who", EVERYONE, ids=WHO)
@pytest.mark.parametrize("gone", [(5,), (6, 7), (5, 6, 7), (5, 6, 7, 8, 9)])
def test_after_an_illness_it_builds_up_again(who, gone):
    """Never at once back at the old weeks, never further down, and no rest week on top."""
    shares = _tools()[0]["rules"]["after_gap_shares"]
    found = {w.left: w for w in _replay(who, replay.nothing_in(*gone))}
    before = max(w.planned for left, w in found.items() if max(gone) < left <= max(gone) + 4)
    back = found[min(gone) - 1]
    assert 0 < back.planned <= before * shares[min(len(gone), 3) - 1] + 30
    assert all(w.faults == [] for w in found.values())
    after = [found[left] for left in range(min(gone) - 1, 1, -1)]
    if len(gone) > 1:
        assert all(w.season["weeks"][-1 - w.left]["kind"] != "recovery" for w in after[:2])
    assert max(w.planned for w in after) > back.planned
    # What was missed is said, and the state never gets better by missing.
    assert ORDER.index(found[min(gone) - 1].state) <= ORDER.index(found[max(gone)].state)


@pytest.mark.parametrize("who", EVERYONE, ids=WHO)
def test_who_always_skips_one_session_keeps_a_real_plan(who):
    """The plan does not shrink week after week for who does most of it."""
    found, whole = _replay(who, replay.without("key")), _planned(who)
    assert all(w.faults == [] for w in found)
    assert sum(w.planned for w in found) > 0.6 * sum(whole)


@pytest.mark.parametrize("who", EVERYONE, ids=WHO)
def test_who_does_more_gets_no_more(who):
    """More is an offer, never something the plan does by itself."""
    found, whole = _replay(who, replay.more(1.25)), _planned(who)
    assert all(w.faults == [] for w in found)
    assert sum(w.planned for w in found) <= 1.05 * sum(whole)


@pytest.mark.parametrize("who", EVERYONE, ids=WHO)
@pytest.mark.parametrize("seed", range(3))
def test_an_irregular_athlete_never_gets_a_jump(who, seed):
    found = _replay(who, replay.now_and_then(seed, (0.5, 0.7, 0.85)[seed]))
    # A triathlon week never holds less than a first week does, or a sport would leave it.
    together = _tools()[0]["rules"]["by_sport"]["together"]
    least = together["first_week_minutes"] if who is TRIATHLETE else 0
    for n, week in enumerate(found):
        assert week.faults == [], week.left
        last = found[max(n - 4, 0) : n]
        if len(last) == 4:
            did, asked = max(w.minutes for w in last), max(w.planned for w in last)
            assert week.planned <= max(did * 1.2 + 45, asked, least) + 1


def _after(who, planned_weeks: int, missed: int):
    """The season after so many weeks as planned and then so many with nothing."""
    names, weeks, start = who
    player = replay.Replay(*_tools(), names)
    whole = player.look(weeks, start, [])["weeks"][:planned_weeks]
    done = [
        [{**s, "did": player.session(s)[1]} for s in w["sessions"] if s["role"] != "strength"]
        for w in whole
    ]
    season = player.look(weeks, start, [*done, *([[]] * missed)])
    return season, player.judge(season)


HALF = [
    RUNNER,
    (("pyramidal", "half", "middle"), 20, Start(longest=60, week=230, quality=15)),
    (("pyramidal", "half", "small"), 20, Start(longest=75, week=160)),
]


@pytest.mark.parametrize("who", HALF, ids=["middle-16", "middle-20", "small-20"])
@pytest.mark.parametrize("weeks", [1, 3, 5, 7, 9, 11])
def test_missing_more_weeks_never_gives_a_better_verdict(who, weeks):
    found = [_after(who, weeks, missed)[1] for missed in range(4)]
    assert all(faults == [] for _, _, faults in found)
    states = [ORDER.index(state) for state, _, _ in found]
    assert states == sorted(states, reverse=True)
    if who[1] - weeks - 2 >= 12:
        assert found[2][0] != "not_enough"  # two weeks missed and twelve to go


def test_the_way_back_goes_on_when_the_gap_leaves_the_window():
    """Each week a step nearer to what it was, also when that is more than four weeks ago."""
    rules = _tools()[0]["rules"]
    recent = plan_templates._recent(rules, "week", 200)
    for done in (200, 200, 0, 0, 0):
        recent.add(done)
    first, step = rules["after_gap_shares"][2], rules["after_gap_step"]
    for n in range(3):
        assert recent.most() == pytest.approx(200 * (first + n * step))
        recent.add(recent.most())
    # Who does little on the way back gets no jump to what it once was.
    recent = plan_templates._recent(rules, "week", 200)
    for done in (200, 0, 0, 0, 60):
        recent.add(done)
    assert recent.most() < 100


def _as_done(who, shares):
    """The season after weeks of which these shares were done, looked at again every week."""
    names, weeks, start = who
    player = replay.Replay(*_tools(), names)
    done: list = []
    for n, share in enumerate(shares):
        week = player.look(weeks, start, done)["weeks"][n]
        runs = [s for s in week["sessions"] if s["role"] != "strength" and share]
        held = [(s, player.session(s, start)[1]) for s in runs]
        done.append([{**s, "did": {k: v * share for k, v in x.items()}} for s, x in held])
    season = player.look(weeks, start, done)
    return player, season, done


@pytest.mark.parametrize(
    ("who", "less", "more"),
    [
        (HALF[2], (*[1] * 8, 0, 1, 1), (*[1] * 7, 0, 0, 1, 1)),
        (TRIATHLETE, (*[1] * 8, 0), (*[1] * 7, 0, 0)),
        (TRIATHLETE, (*[1] * 7, 0, 1), (*[1] * 7, 0, 0)),
    ],
    ids=["small-20", "triathlete-last", "triathlete-back"],
)
def test_a_longer_way_back_makes_no_better_season(who, less, more):
    """A recovery week that keeps being a load week was a reward for missing more."""
    states = []
    for shares in (less, more):
        player, season, _ = _as_done(who, shares)
        states.append(ORDER.index(player.judge(season)[0]))
    assert states[1] <= states[0]


def test_only_the_first_two_weeks_back_have_no_recovery_week():
    rules = _tools()[0]["rules"]
    found = [200, 200, 0, 0, 0]
    rests = []
    for _ in range(4):
        rests.append(not plan_templates.rested(found, rules))
        found.append(120)
    assert rests == [False, False, True, True]


@pytest.mark.parametrize(
    ("done", "most"),
    [
        ((200, 0, 60), 100),
        ((200, 0, 0, 60), 100),
        ((200, 0, 49), 70),  # a week with a little in it is no way back yet
        ((200, 0, 0, 49), 70),
        ((200, 0, 60, 60), 100),  # the way back is over, and 200 is still not what was done
        ((200, 0, 60, 0), 85),
        ((200, 0, 60, 60, 0), 85),
        ((200, 0, 200, 0, 60, 60), 100),  # each gap by itself
    ],
)
def test_what_follows_on_a_gap_counts_from_the_weeks_since(done, most):
    rules = _tools()[0]["rules"]
    recent = plan_templates._recent(rules, "week", done[0])
    for week in done[1:]:
        recent.add(week)
    assert 60 <= recent.most() <= most
    hard = plan_templates._Hard(rules, 40)
    for week in done:
        hard.add(week / 5, week)
    since = max(hard.found[-2:] if done[-1] else [0, 12])
    assert hard.most() <= max(since + rules["hard_step_minutes"], rules["hard_first_minutes"])


def test_one_light_week_is_no_gap_to_come_back_from_at_its_own_level():
    recent = plan_templates._recent(_tools()[0]["rules"], "week", 200)
    recent.add(49)
    assert recent.most() == pytest.approx(150)


@pytest.mark.parametrize("who", [STARTER, RUNNER, HALF[2]], ids=["starter", "runner", "small-20"])
@pytest.mark.parametrize("seed", range(8))
def test_after_a_gap_nothing_grows_more_than_a_step(who, seed):
    """The week, its longest run and its hard minutes, against what was done since the gap."""
    dice, rules = random.Random(seed), _tools()[0]["rules"]
    gone = dice.randint(1, 3)
    back = [dice.choice((0.3, 0.6, 1)) for _ in range(dice.randint(1, 4))]
    shares = [1] * dice.randint(3, 6) + [0] * gone + back
    player, season, done = _as_done(who, shares)
    since = [[s["did"] for s in week] for week in done[-len(back) :]]
    now = season["weeks"][len(done)]
    held = [player.session(s)[1] for s in now["sessions"] if s["role"] != "strength"]
    asked = [w["asked"] for w in season["weeks"][len(done) - len(back) : len(done)]]
    ratio = 1 + rules["after_gap_step"] / rules["after_gap_shares"][-1]  # the way back itself

    def step(did: float, minutes: float) -> float:
        return (did + minutes) * ratio

    week = max(sum(x["minutes"] for x in w) for w in since)
    most = max(step(week, rules["week_step_minutes"]), *asked, rules["first_week_minutes"])
    assert sum(x["minutes"] for x in held) <= most
    longest = max(x["minutes"] for w in since for x in w)
    most = max(step(longest, rules["long_step_minutes"]), rules["first_long_minutes"])
    assert max(x["minutes"] for x in held) <= most
    hard = max(sum(x["work"] for x in w) for w in since)
    most = max(hard + rules["hard_step_minutes"], rules["hard_first_minutes"])
    assert sum(x["work"] for x in held) <= most


@pytest.mark.parametrize("who", [STARTER, RUNNER], ids=WHO[:2])
@pytest.mark.parametrize("seed", range(12))
def test_an_athlete_who_does_parts_of_weeks_never_gets_a_jump(who, seed):
    dice = random.Random(seed)
    parts = (0, 0.3, 0.5, 0.72, 1, 1.2)
    found = _replay(who, lambda n, left, s: dice.choice(parts))
    for n, week in enumerate(found[4:], 4):
        last = found[n - 4 : n]
        did, asked = max(w.minutes for w in last), max(w.planned for w in last)
        assert week.faults == [] and week.planned <= max(did * 1.2 + 45, asked) + 1


DAYS_OFF = [("sun",), ("tue",), ("thu",), ("fri", "sat", "sun"), ("mon", "tue", "wed")]


@pytest.mark.parametrize(
    "who",
    [STARTER, RUNNER, (HALF[2][0], 16, replace(RUNNER[2], days=("tue", "thu", "sat", "sun")))],
    ids=["starter", "runner", "four-days"],
)
@pytest.mark.parametrize("days", DAYS_OFF, ids="-".join)
def test_days_off_are_taken_out_of_a_lighter_week_once(who, days):
    """A limit in a recovery, peak, taper or race week, and everything done as planned: the
    week keeps the sessions it had in the season from the start."""
    names, weeks, start = who
    player = replay.Replay(*_tools(), names)
    kinds = {w["to_race"]: w["kind"] for w in player.look(weeks, start, [])["weeks"]}
    for left in (n for n, kind in kinds.items() if kind != "load"):
        own = replace(start, off=frozenset((left, d) for d in days))
        whole = player.look(weeks, own, [])["weeks"]
        at = weeks - 1 - left
        done = [
            [{**s, "did": player.session(s)[1]} for s in w["sessions"] if s["role"] != "strength"]
            for w in whole[:at]
        ]
        again = player.look(weeks, own, done)["weeks"]
        assert [w["sessions"] for w in again[at:]] == [w["sessions"] for w in whole[at:]], left


SOME_OFF = [("tue",), ("sat",), ("sun",), ("fri", "sat", "sun")]


@pytest.mark.parametrize("who", [*HALF[::2], STARTER, TRIATHLETE], ids=lambda who: who[0][1])
@pytest.mark.parametrize("days", SOME_OFF, ids="-".join)
def test_a_limit_makes_nothing_heavier_than_it_was(who, days):
    """Days without the sport in one week: what is left is what was planned, or less."""
    names, weeks, start = who
    player = replay.Replay(*_tools(), names)
    whole = player.look(weeks, start, [])["weeks"]
    for left in range(1, 12, 2):
        off = frozenset((left, d) for d in days)
        if player.three:
            run = replace(start.start("run"), off=off)
            own = replace(start, sports={**start.sports, "run": run})
        else:
            own = replace(start, off=off)
        at = weeks - 1 - left
        was = {(s["day"], s.get("sport")): player.session(s)[1] for s in _trainings(whole[at])}
        for s in _trainings(player.look(weeks, own, [])["weeks"][at]):
            if s["role"] == "test":
                continue  # it moves to another day
            x, y = player.session(s)[1], was[(s["day"], s.get("sport"))]
            assert x["minutes"] <= y["minutes"] + 1 and x["work"] <= y["work"] + 1e-6, (left, s)


def _trainings(week):
    return [s for s in week["sessions"] if s["role"] != "strength"]


@pytest.mark.parametrize("seed", range(6))
def test_more_done_with_days_off_makes_no_lighter_week_heavier(seed):
    dice = random.Random(seed)
    names, weeks, start = (STARTER, RUNNER)[seed % 2]
    off = frozenset((left, d) for left in range(5) for d in dice.sample(plan_templates.DAYS, 2))
    found = _replay((names, weeks, replace(start, off=off)), replay.more(1.3))
    method = replay.Replay(*_tools(), names)
    for week, first in zip(found, found[0].season["weeks"], strict=True):
        if week.season["weeks"][-1 - week.left]["kind"] != "load":
            runs = [s for s in first["sessions"] if s["role"] != "strength"]
            assert week.planned <= sum(method.session(s)[1]["minutes"] for s in runs) + 1e-6


# --- starts a review found ---------------------------------------------------------------------

FIT = {
    "swim": Start(longest=70, week=150, quality=15),
    "ride": Start(longest=200, week=400, quality=40),
    "run": Start(longest=100, week=240, quality=25),
}


def _triathlon(size: str, weeks: int, **who):
    kb, base = _tools()
    athlete = Athlete(**who)
    found = triathlon_templates.season(
        kb, base, "friel", "full", size, weeks=weeks, athlete=athlete
    )
    assert triathlon_templates.faults(kb, base, found) == []
    state = triathlon_templates.outlook(kb, base, found)["state"]
    return found, triathlon_templates.card(kb, base, found), state


@pytest.mark.parametrize("size", ["middle", "large"])
@pytest.mark.parametrize("swim", [30, 40, 50, 60, 70])
def test_the_long_swim_keeps_growing(size, swim):
    sports = {**FIT, "swim": Start(longest=swim, week=2 * swim)}
    _, rows, state = _triathlon(size, 28, sports=sports)
    assert state == "on_course"
    assert max(r["continuous"] for r in rows) >= 3000


@pytest.mark.parametrize("css", [120, 160, 190, 220, 250])
def test_a_slow_swimmer_swims_every_week(css):
    _, rows, _ = _triathlon("small", 28, css=css)
    assert all(r["sports"]["swim"]["sessions"] for r in rows)


def test_a_beginner_builds_the_long_run_from_the_start():
    _, rows, state = _triathlon("small", 34)
    assert state == "on_course"
    assert rows[8]["sports"]["run"]["longest"] >= 55


def test_hard_running_starts_with_shorter_blocks():
    sports = {**FIT, "run": Start(longest=100, week=240, quality=0)}
    found, _, _ = _triathlon("large", 28, sports=sports)
    keys = [
        w["to_race"]
        for w in found["weeks"]
        if any(s["role"] == "key" and s["sport"] == "run" for s in w["sessions"])
    ]
    assert keys[0] >= 20


@pytest.mark.parametrize("size", ["middle", "large"])
def test_own_days_for_a_sport_leave_a_day_without_training(size):
    swim = Start(longest=70, week=150, quality=15, days=("mon", "fri", "sat", "sun"))
    _triathlon(size, 28, sports={**FIT, "swim": swim})


@pytest.mark.parametrize("goal", ["10k", "half"])
@pytest.mark.parametrize(("longest", "week"), [(95, 60), (70, 40)])
def test_one_long_run_and_little_else(goal, longest, week):
    kb, base = _tools()
    start = Start(longest=longest, week=week)
    found = plan_templates.season(kb, base, "pyramidal", goal, "small", weeks=12, start=start)
    assert plan_templates.faults(kb, base, found) == []


def test_no_long_day_right_before_a_race_early_in_the_week():
    kb, base = _tools()
    start = Start(longest=60, week=220, quality=16, race_day="mon")
    found = plan_templates.season(kb, base, "pyramidal", "10k", "middle", weeks=10, start=start)
    last = {s["day"]: s["params"] for s in found["weeks"][-2]["sessions"]}
    assert last["sun"]["minutes"] <= 25
    made, _, _ = _triathlon("middle", 20, sports=FIT, race_day="mon")
    weekend = [s for s in made["weeks"][-2]["sessions"] if s["day"] in ("sat", "sun")]
    assert weekend and all(s["params"]["minutes"] <= 50 for s in weekend)
