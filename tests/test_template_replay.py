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
MARATHONER = (("pyramidal", "marathon", "middle"), 20, Start(longest=90, week=290, quality=20))
OLYMPIC = (("friel", "olympic_tri", "middle"), 16, Athlete(sports=SPORTS))
RIDER = (("coggan", "gran_fondo", "middle"), 20, Start(longest=150, week=400, quality=30))
SWIMMER = (("css", "1500m", "middle"), 16, Start(longest=50, week=160, quality=15))
EVERYONE = [STARTER, RUNNER, TRIATHLETE, OLYMPIC, MARATHONER, RIDER, SWIMMER]
WHO = ["starter", "runner", "triathlete", "olympic", "marathoner", "rider", "swimmer"]
ORDER = ["not_enough", "tight", "on_course"]


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


def _replay(who, doing) -> list[replay.Week]:
    names, weeks, start = who
    return replay.Replay(*_tools(), names).run(weeks, start, doing)


_PLANNED: dict[int, list[float]] = {}


def _planned(who) -> list[float]:
    """Per week what the season asks of who does all of it; the same every time."""
    if id(who) not in _PLANNED:
        _PLANNED[id(who)] = [w.planned for w in _replay(who, replay.everything)]
    return _PLANNED[id(who)]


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
    """Not at once back at the old weeks, no further down, and every week keeps its kind."""
    shares = _tools()[0]["rules"]["after_gap_shares"]
    found = {w.left: w for w in _replay(who, replay.nothing_in(*gone))}
    before = max(w.planned for left, w in found.items() if max(gone) < left <= max(gone) + 4)
    back = found[min(gone) - 1]
    assert 0 < back.planned <= before * shares[min(len(gone), 3) - 1] + 30
    assert all(w.faults == [] for w in found.values())
    after = [found[left] for left in range(min(gone) - 1, 1, -1)]
    kinds = [w["kind"] for w in _replay(who, replay.everything)[0].season["weeks"]]
    assert all([w["kind"] for w in x.season["weeks"]] == kinds for x in after)
    to_come = {w["to_race"]: w["kind"] for w in back.season["weeks"] if w["to_race"] < back.left}
    if "load" in to_come.values():  # else only the taper follows: nothing is left to build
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
    whole = _planned(who)
    # A triathlon week never holds less than a first week does, or a sport would leave it.
    rules = _tools()[0]["rules"]
    together = rules["by_sport"]["together"]
    three = who in (TRIATHLETE, OLYMPIC)
    least = together["first_week_minutes"] if three else 0
    rules = {**rules, **together} if three else rules
    for n, week in enumerate(found):
        assert week.faults == [], week.left
        last = found[max(n - 4, 0) : n]
        if len(last) == 4:
            did, asked = max(w.minutes for w in last), max(w.planned for w in last)
            # A lighter week that was done counts as the load weeks before it, in the share
            # the season has it: a step on top of that follows, or on what the plan asked.
            lighter = [
                w.minutes * max(whole[max(i - 3, 0) : i + 1]) / whole[i]
                for i, w in enumerate(last, n - 4)
                if w.season["weeks"][i]["kind"] == "recovery" and w.minutes >= w.planned - 1e-6
            ]
            worth = max(lighter, default=0.0)
            step = plan_templates.safe(
                max(asked, worth), rules["week_growth"], rules["week_step_minutes"]
            )
            most = max(did * 1.2 + 45, step, least, _left(whole, n))
            assert week.planned <= most + 1


@pytest.mark.parametrize("who", EVERYONE, ids=WHO)
@pytest.mark.parametrize("seed", range(3))
def test_a_week_follows_on_what_was_really_done(who, seed):
    """However the weeks before are read, the coming one is no more than a step above the most
    that counts as done in the last four, or than what a gap leaves of the weeks before."""
    names, _, start = who
    player, three = replay.Replay(*_tools(), names), who in (TRIATHLETE, OLYMPIC)
    rules = _tools()[0]["rules"]
    rules = {**rules, **(rules["by_sport"]["together"] if three else {})}
    begin = sum(x.week or 0 for x in start.sports.values()) if three else start.week or 0
    whole = _planned(who)

    def held(week):
        """The minutes of a week behind, with nearly all of a session counted as all of it."""
        mine = [s for s in week["sessions"] if s["role"] != "strength" and not s.get("missed")]
        return sum(player.session(s, start)[1]["minutes"] for s in mine)

    for n, week in enumerate(_replay(who, replay.now_and_then(seed, (0.5, 0.7, 0.85)[seed]))):
        if n < 4:
            continue
        behind = [begin, *(held(w) for w in week.season["weeks"][:n])]
        did = max(behind[-4:])
        month = rules["long_window_weeks"]
        left = [
            rules["after_break_share"] ** (ago / month) * x
            for ago, x in enumerate(reversed(behind[:-month]), month)
        ]
        top = max(begin, *whole[: n + 1])
        most = max(
            plan_templates.safe(did, rules["week_growth"], rules["week_step_minutes"]),
            did + rules["after_gap_step"] * top,
            *left,
            rules["first_week_minutes"],
        )
        assert week.planned <= most + 1, (week.left, did)


def _left(whole: list[float], n: int) -> float:
    """What a missed week leaves of the most the season from the start (``whole``) asked
    before week ``n``: nothing the athlete does in between makes the week lighter than that."""
    share = _tools()[0]["rules"]["after_gap_shares"][0]
    return share * max(whole[:n], default=0.0)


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


@pytest.mark.parametrize("who", [RUNNER, TRIATHLETE], ids=["runner", "triathlete"])
def test_strength_in_the_weeks_behind_stays_as_it_is(who):
    """Weeks behind the athlete may hold their strength sessions, done or as planned: the rows
    stay as they are and only the endurance is counted, so what follows is the same."""
    names, weeks, start = who
    player = replay.Replay(*_tools(), names)
    whole = player.look(weeks, start, [])["weeks"][:3]

    def done(strength):
        return [
            [
                {**s, **strength} if s["role"] == "strength" else {**s, "did": player.session(s)[1]}
                for s in w["sessions"]
                if strength is not None or s["role"] != "strength"
            ]
            for w in whole
        ]

    assert any(s["role"] == "strength" for w in whole for s in w["sessions"])
    without = player.look(weeks, start, done(None))
    for strength in ({}, {"did": {}}, {"did": {"minutes": 30.0}}):
        season = player.look(weeks, start, done(strength))
        for week, was, given in zip(season["weeks"], whole, done(strength), strict=False):
            rows = [s for s in week["sessions"] if s["role"] == "strength"]
            assert rows == [s for s in given if s["role"] == "strength"], was["to_race"]
        assert [w["meant"] for w in season["weeks"]] == [w["meant"] for w in without["weeks"]]
        assert season["weeks"][3:] == without["weeks"][3:]
        assert player.judge(season) == player.judge(without)


def _templates():
    kb = _tools()[0]
    for goal, g in kb["goals"].items():
        for method in kb["methods"]:
            m = plan_templates.method_of(kb, method, g["sport"])
            for size in g["sizes"]:
                three = g["sport"] == "triathlon"
                keys = m["keys"] if three else m["keys"].get(goal, m["keys"].get(g["sport"], {}))
                if size in keys and three == isinstance(m["basis"], dict):
                    yield method, goal, size


def _shown(week):
    return [(s["day"], s["role"], s["template"], s["params"]) for s in week["sessions"]]


@pytest.mark.parametrize("names", sorted(_templates()), ids="-".join)
@pytest.mark.parametrize("who", ["template", "athlete"])
def test_a_plan_done_as_laid_out_stays_the_plan(names, who):
    """Any template, done for some weeks exactly as it was laid out, gives the same plan for
    the weeks to come: and given back as it came out, it comes out the same once more."""
    three = _tools()[0]["goals"][names[1]]["sport"] == "triathlon"
    start = None if who == "template" else Athlete() if three else Start()
    player = replay.Replay(*_tools(), names)
    whole = player.look(None, start, [])
    for behind in (1, 4, 9):
        done = [
            [
                s if s["role"] == "strength" else {**s, "did": player.session(s)[1]}
                for s in w["sessions"]
            ]
            for w in whole["weeks"][:behind]
        ]
        season = player.look(None, start, done)
        after = [(w["to_race"], _shown(w)) for w in season["weeks"][behind:]]
        assert after == [(w["to_race"], _shown(w)) for w in whole["weeks"][behind:]], behind
        back = [w["sessions"] for w in season["weeks"][:behind]]
        again = player.look(None, start, back)
        assert again["weeks"] == season["weeks"], behind


@pytest.mark.parametrize("who", EVERYONE, ids=WHO)
@pytest.mark.parametrize("share", [0.5, 0.8, 0.9, 1.2])
@pytest.mark.parametrize("missed", ["none", "long", "some"])
def test_a_season_given_back_as_done_changes_nothing(who, share, missed):
    """The weeks behind the athlete come out with what counts of what was done, with their
    strength as it was and with what was missed kept apart. Given back as ``done`` they say
    the same again: counted from what was really done, and what was missed still missed."""
    names, weeks, start = who
    player = replay.Replay(*_tools(), names)
    whole = player.look(weeks, start, [])["weeks"][:5]

    def went(n, i, s):
        if s["role"] == "strength":
            return s
        gone = (missed == "long" and n == 0 and s["role"] == "long") or (
            missed == "some" and (n + i) % 3 == 0
        )
        if gone:
            return {**s, plan_templates.MISSED: True}
        return {**s, "did": {k: v * share for k, v in player.session(s)[1].items()}}

    done = [[went(n, i, s) for i, s in enumerate(w["sessions"])] for n, w in enumerate(whole)]
    once = player.look(weeks, start, done)
    back = once["weeks"][:5]
    for given, out in zip(done, back, strict=True):
        raw = [s[plan_templates.AS_DONE] for s in out["sessions"] if s["role"] != "strength"]
        assert sorted(map(str, raw)) == sorted(str(s["did"]) for s in given if "did" in s)
        assert not any(s.get(plan_templates.MISSED) for s in out["sessions"])
        gone = [s for s in given if s.get(plan_templates.MISSED)]
        assert sorted(map(str, out[plan_templates.MISSED])) == sorted(map(str, gone))
    twice = player.look(weeks, start, back)
    assert twice["weeks"] == once["weeks"]
    thrice = player.look(weeks, start, twice["weeks"][:5])
    assert thrice["weeks"] == once["weeks"]
    # A value that was changed since is the new truth, not the one kept from before.
    was = next(s for w in back for s in w["sessions"] if "did" in s)
    changed = {**was, "did": {k: v / 2 for k, v in was["did"].items()}}
    method = player.methods[was.get("sport") or player.sports[0]]
    counted = plan_templates.as_counted(_tools()[0]["rules"], method, changed)
    assert counted[plan_templates.AS_DONE] == changed["did"]


def test_a_start_from_nothing_is_said_until_the_sport_is_done():
    """Who does not swim at all hears so in the outlook, until the first swim of the season
    is done: from then on they swim."""
    zero = Athlete(sports={**SPORTS, "swim": Start(longest=0, week=0)})
    player = replay.Replay(*_tools(), ("friel", "full", "small"))
    whole = player.look(28, zero, [])
    codes = [(r["code"], r.get("sport")) for r in player.judge(whole)[1]]
    assert ("from_nothing", "swim") in codes
    first = [
        {**s, "did": player.session(s)[1]} for s in whole["weeks"][0]["sessions"] if s["sport"]
    ]
    for done, said in (([[s for s in first if s["sport"] != "swim"]], True), ([first], False)):
        codes = [(r["code"], r.get("sport")) for r in player.judge(player.look(28, zero, done))[1]]
        assert (("from_nothing", "swim") in codes) is said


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


@pytest.mark.parametrize("who", [STARTER, RUNNER], ids=WHO[:2])
@pytest.mark.parametrize("seed", range(12))
def test_an_athlete_who_does_parts_of_weeks_never_gets_a_jump(who, seed):
    dice = random.Random(seed)
    parts = (0, 0.3, 0.5, 0.72, 1, 1.2)
    found = _replay(who, lambda n, left, s: dice.choice(parts))
    whole = _planned(who)
    for n, week in enumerate(found[4:], 4):
        last = found[n - 4 : n]
        did, asked = max(w.minutes for w in last), max(w.planned for w in last)
        assert week.faults == []
        assert week.planned <= max(did * 1.2 + 45, asked, _left(whole, n)) + 1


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
