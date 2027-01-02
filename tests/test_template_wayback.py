"""What follows safely on what an athlete really did (``plan_templates._Level``): the rule by
itself, and whole seasons of made-up athletes who miss training in every possible way."""

from __future__ import annotations

import hashlib
import json
import random
from functools import cache
from itertools import pairwise
from typing import Any

import pytest
import template_replay as replay

from vibesynergy.query import plan_templates, triathlon_templates, workout_method
from vibesynergy.query.plan_templates import Start
from vibesynergy.query.triathlon_templates import Athlete

HALF = (("pyramidal", "half", "middle"), 20, Start(longest=60, week=230, quality=15))
STARTER = (("pyramidal", "10k", "small"), 14, Start(longest=30, week=80))
SPORTS = {
    "swim": Start(longest=60, week=150, quality=10),
    "ride": Start(longest=150, week=300, quality=30),
    "run": Start(longest=75, week=160, quality=20),
}
FULL = (("friel", "full", "middle"), 28, Athlete(sports=SPORTS))
WHO = {"half": HALF, "starter": STARTER, "full": FULL}
ORDER = ["not_enough", "tight", "on_course"]
SEEDS = {"half": 24, "starter": 24, "full": 10}
CASES = [(name, seed) for name, n in SEEDS.items() for seed in range(n)]


@cache
def _tools():
    return plan_templates.load(), workout_method.load(None)


def _rules() -> dict[str, Any]:
    return _tools()[0]["rules"]


# --- the rule by itself -----------------------------------------------------------------------


def _level(start: float = 200, what: str = "week") -> plan_templates._Level:
    return plan_templates._recent(_rules(), what, start)


def _share(rules: dict[str, Any], missed: int) -> float:
    """What so many missed weeks leave: the shares, half after a month and so on per month."""
    first = rules["after_gap_shares"]
    if missed <= len(first):
        return first[missed - 1]
    return rules["after_break_share"] ** (missed / rules["long_window_weeks"])


def _after(done: tuple[float, ...], asked: float = 200) -> plan_templates._Level:
    """A level of 200 after weeks that each asked the same and held ``done``."""
    level = _level()
    for week in done:
        level.add(week, level.asks(asked))
    return level


def test_a_missed_week_leaves_the_share_of_the_knowledge_base():
    """After a month it is half, after two a quarter: what was held long ago says less and
    less, and never less than the first steps."""
    rules = _rules()
    shares = [_share(rules, missed) for missed in range(1, 13)]
    assert shares == sorted(shares, reverse=True) and shares[7] == pytest.approx(0.25)
    assert shares[: len(rules["after_gap_shares"]) + 1] == [
        *rules["after_gap_shares"],
        rules["after_break_share"],
    ]
    for missed, share in enumerate(shares, 1):
        left = max(200 * share, rules["first_week_minutes"])
        assert _after((200, *[0] * missed)).most() == pytest.approx(left)


def test_a_little_for_weeks_does_not_live_on_a_start_of_long_ago():
    """Six weeks of a fifth of a big week: the next one is no half of that big week."""
    level = _level(400)
    for _ in range(6):
        level.add(80, level.asks(400), 400)
    step = _rules()["after_gap_step"] * 400
    long_ago = _share(_rules(), 6) * 400  # what six missed weeks would leave
    assert level.most() == pytest.approx(max(80 + step, long_ago)) and level.most() < 200


def test_the_way_back_is_a_step_a_week():
    rules = _rules()
    level = _after((200, 200, 0, 0, 0))
    first, step = rules["after_gap_shares"][2], rules["after_gap_step"]
    for n in range(3):
        assert level.most() == pytest.approx(200 * (first + n * step))
        level.add(level.most(), level.asks(200))
    assert level.most() == pytest.approx(200)  # and never past what it was in one go
    level.add(200, level.asks(200))
    assert level.most() == pytest.approx(plan_templates.safe(200, level.growth, level.step))


@pytest.mark.parametrize("missed", [1, 2, 3, 5])
def test_a_little_is_never_worse_than_nothing(missed):
    """Whatever is done in the week of return, the week after may hold at least as much as
    after one more empty week."""
    nothing = _after((200, *[0] * (missed + 1))).most()
    found = [_after((200, *[0] * missed, some)).most() for some in range(0, 260, 5)]
    assert found[0] == pytest.approx(nothing)
    assert found == sorted(found)
    assert found[-1] <= plan_templates.safe(200, _level().growth, _level().step) + 1e-9


def test_a_week_that_does_not_ask_says_nothing():
    """No hard work in the plan of a week, or no long run in a weekend that is the ride's."""
    held, skipped = _after((200, 200)), _after((200, 200))
    skipped.add(0, skipped.asks(0))
    assert skipped.most() == held.most() and skipped.level == held.level


def test_a_lighter_week_done_holds_what_the_weeks_before_reached():
    level = _after((200, 200))
    level.add(120, level.asks(120))  # a recovery week, done as it was asked
    assert level.level == pytest.approx(200)
    assert level.most() == pytest.approx(plan_templates.safe(200, level.growth, level.step))
    half = _after((200, 200))
    half.add(60, half.asks(120))  # half of it: as half a load week
    assert half.shown == pytest.approx(100) and half.level == pytest.approx(150)
    most = _after((200, 200))
    most.add(150, most.asks(200))  # most of a week: that week again, and no more than that
    assert most.most() == pytest.approx(200)


def test_one_missed_session_of_many_weighs_little():
    """The long run of every other week, one of them skipped: the next is a share of what it
    was, the one after it a step more, and then the season is at its own length again."""
    rules = _rules()
    plan = [100, 0, 105, 0, 110, 0, 115, 0, 120, 0, 125, 0, 130]
    level, found = _level(100, "long"), {}
    for n, asked in enumerate(plan):
        found[n] = level.most() or 0.0
        level.add(0 if n == 4 else min(asked, found[n]), level.asks(asked))
    share, step = rules["after_gap_shares"][0], rules["after_gap_step"]
    left = plan_templates._round(share * 105, rules["round_minutes"])  # to the nearest
    assert found[6] == pytest.approx(left)
    assert found[8] == pytest.approx(left + step * 105)
    assert found[10] >= 105 and found[12] >= 115
    assert all(found[n] == found[n + 1] for n in (1, 5, 7))  # the ride's weekends between


@pytest.mark.parametrize("share", [0.9, 0.95, 0.97, 0.98, 1.0])
def test_nearly_all_of_a_week_is_all_of_it(share):
    """Nobody trains to the minute: from ``done_share`` on a session counts as asked."""
    rules = _rules()
    assert plan_templates.counted(rules, share * 200, 200) == pytest.approx(200)
    whole, nearly = _level(), _level()
    for asked in (200, 210, 220, 150, 230):
        for level, part in ((whole, 1.0), (nearly, share)):
            done = plan_templates.counted(rules, asked * part, asked)
            level.add(done, level.asks(asked), asked)
        assert nearly.most() == pytest.approx(whole.most())
        assert nearly.level == pytest.approx(whole.level)


def _steady(share: float, weeks: int = 12, what: str = "long") -> list[float]:
    """What a season that grows a step a week asks of who does ``share`` of every week."""
    rules, level, found = _rules(), _level(35, what), []
    for n in range(weeks):
        season = 35 + 5 * n
        ask = min(season, level.most() or 0.0)
        found.append(ask)
        level.add(plan_templates.counted(rules, share * ask, ask), level.asks(season), ask)
    return found


def test_most_of_a_week_lies_evenly_between_mostly_and_all():
    """No cliff under ``done_share``: between it and ``held_share`` what may follow goes
    evenly from what the rule gives for what was done to the season's own week."""
    rules = _rules()
    low, high = rules["held_share"], rules["done_share"]
    ends = {share: _steady(share)[-1] for share in (low, 0.75, 0.8, 0.85, high, 1.0)}
    assert ends[high] == ends[1.0] == 35 + 5 * 11  # the season itself
    assert list(ends.values()) == sorted(ends.values())
    assert ends[low] < ends[0.75] < ends[0.8] < ends[0.85] <= ends[high]
    # One week by itself: halfway between the two lines is halfway between the two answers.
    asked, answers = 200.0, {}
    for share in (low, (low + high) / 2, high):
        level = _level()
        level.add(plan_templates.counted(rules, share * asked, asked), level.asks(asked), asked)
        answers[share] = level.most()
    below, between, above = answers.values()
    assert below < between < above
    assert between == pytest.approx((below + above) / 2, rel=0.03)
    # Under the line nothing is lifted: it is the rule for what was done.
    plain = plan_templates._Level(200, 0.1, 5, rules, twin=False)
    plain.add(low * asked, plain.asks(asked))
    assert below == pytest.approx(plain.most())


def test_what_follows_is_bound_by_what_the_plan_laid_out():
    """The season asks 80 by now, the athlete's own plan laid out far less and most of that
    was done: what follows is a step above what the plan laid out, not above the season."""
    rules = _rules()
    level, plans = _level(60, "long"), [55.0, 60.0, 45.0, 60.0]
    for n, (plan, share) in enumerate(zip(plans, (0.75, 0.85, 0.8, 0.85), strict=True)):
        asked = level.asks(65 + 5 * n)
        assert asked[1] >= plan  # the plan was within what the season allowed
        level.add(plan_templates.counted(rules, share * plan, plan), asked, plan)
    assert level.meant[-4:] == plans
    step = plan_templates.safe(max(plans), level.growth, level.step)
    assert level.most() <= step < 80
    # A week that was missed altogether keeps its place in the window and counts for nothing.
    before = list(level.meant)
    level.add(0, level.asks(85), 70)
    assert level.meant == [*before, 0.0]
    assert level.most() <= step
    for _ in range(3):
        level.add(0, level.asks(85), 70)
    assert max(level.meant[-rules["long_window_weeks"] :]) == 0


def test_what_a_gap_leaves_is_rounded_to_the_nearest():
    rules = _rules()
    share, to = rules["after_gap_shares"][0], rules["round_minutes"]
    level = _level(45, "long")
    level.add(0, level.asks(50), 50)
    assert share * 45 % to and level.most() == plan_templates._round(share * 45, to)
    week = _level(200, "week")  # only a longest session is laid out on that grid
    week.add(0, week.asks(203), 203)
    assert week.most() == pytest.approx(share * 200)


@pytest.mark.parametrize("little", [0, 5, 20, 40])
def test_a_month_away_leaves_a_share_of_the_longest_session(little):
    """Not the first steps again: who ran 100 minutes goes on from a share of that, and a
    little in that month is never worse than nothing."""
    rules = _rules()
    level, nothing = _level(100, "long"), _level(100, "long")
    for _ in range(rules["long_window_weeks"] + 1):
        level.add(little, level.asks(100), 100)
        nothing.add(0, nothing.asks(100), 100)
    left = _share(rules, rules["long_window_weeks"] + 1) * 100
    assert nothing.most() == pytest.approx(
        plan_templates._round(left, rules["round_minutes"]), abs=3
    )
    assert level.most() >= nothing.most()


def test_what_counts_of_a_week_rises_evenly():
    """No cliff at the line: a minute more is never worth less, and never worth a jump."""
    rules = _rules()
    low, high = rules["held_share"], rules["done_share"]
    assert low < high < 1
    found = [plan_templates.counted(rules, minutes, 200) for minutes in range(0, 261)]
    assert found == sorted(found)
    assert max(b - a for a, b in pairwise(found)) <= (1 - low) / (high - low) + 1e-9
    assert found[: int(200 * low) + 1] == list(range(int(200 * low) + 1))  # below it: as it is
    assert found[200:] == list(range(200, 261))  # more than asked: as it is
    assert plan_templates.counted(rules, 50, 0) == 50  # besides the plan


@pytest.mark.parametrize("what", ["long", "week"])
def test_a_length_follows_on_what_was_really_done(what):
    """The long run of every other weekend, never done, and the shorter one of the weekends
    between always: the shorter ones do not make the long one safe. The coming one is no more
    than a step above the longest of the last weeks. A week is held to the same."""
    rules = _rules()
    level = _level(100, what)
    for n in range(4):
        asked = 50 if n % 2 else 100
        level.add(50 if n % 2 else 0, level.asks(asked), asked)
    step = max(
        plan_templates.safe(50, level.growth, level.step), 50 + rules["after_gap_step"] * 100
    )
    assert level.most() == pytest.approx(step)
    level.add(step, level.asks(100), step)
    assert step < level.most() <= step + rules["after_gap_step"] * 100 + 1e-9


@pytest.mark.parametrize("share", [0.5, 0.75, 0.88])
def test_a_lighter_week_that_was_done_is_no_full_week(share):
    """After three weeks done for a share, a recovery week done as it was asked holds what
    the season reached; but the week after it is no more than a step above what was really
    done. Who did everything goes on with the season."""
    rules, now, all_done = _rules(), _level(400), _level(400)
    for asked in (400, 440, 480, 260):
        now.add(asked if asked == 260 else share * asked, now.asks(asked), asked)
        all_done.add(asked, all_done.asks(asked), asked)
    did = max(share * 480, 260)
    top = max(now.levels)
    step = max(plan_templates.safe(did, now.growth, now.step), did + rules["after_gap_step"] * top)
    assert now.most() <= step + 1e-9
    assert all_done.most() == pytest.approx(480 * (1 + rules["week_growth"]))


def test_a_month_without_it_starts_again():
    weeks = _rules()["long_window_weeks"]
    assert not _after((200, *[0] * (weeks - 1))).broken
    assert _after((200, *[0] * weeks)).broken
    assert not _after((200, *[0] * weeks, 50)).broken


@pytest.mark.parametrize("what", ["week", "long", "hard"])
@pytest.mark.parametrize("seed", range(40))
def test_doing_more_never_gives_less(what, seed):
    """Two athletes in the same season, one of whom did at least as much in every week."""
    dice, rules = random.Random(seed), _rules()
    start = dice.choice([40, 90, 200, 320])
    make = plan_templates._hard_work if what == "hard" else None
    more, less, ref = (
        make(rules, start) if make else plan_templates._recent(rules, what, start) for _ in range(3)
    )
    plan = start
    for _ in range(dice.randint(4, 30)):
        plan = dice.choice([plan, plan, plan * 1.08, plan * 0.6, 0, start * 0.7])
        asked = ref.asks(plan)
        ref.add(plan, asked)
        b = dice.choice([0, 0, 0.1, 0.3, 0.5, 0.71, 1, 1, 1, 1.3]) * plan
        a = b + dice.choice([0, 0, 0.05, 0.3, 1]) * plan
        more.add(a, asked)
        less.add(b, asked)
        assert more.most() >= less.most() - 1e-9
        assert more.level >= less.level - 1e-9
        assert more.most() <= plan_templates.safe(max(more.levels), more.growth, more.step) + 1e-9


# --- the rule written out once more, to hold the seasons against ------------------------------


def _most(rules: dict[str, Any], what: str, start: float, weeks: list[tuple[float, ...]]) -> float:
    """The most the week after ``weeks`` may hold of ``what``. Per week: what was done, what
    the season from the start stood at, what that week of it asked, and what the athlete was
    to do in it. Two athletes are followed: the one who did this, and the one who did all
    that was asked in every week that was mostly done."""
    hard, long = what == "hard", what == "long"
    growth = 0.0 if hard else rules[f"{what}_growth"]
    step = rules["hard_step_minutes" if hard else f"{what}_step_minutes"]
    first = rules["hard_first_minutes" if hard else f"first_{what}_minutes"]
    window = rules["long_window_weeks"]
    grid = rules["round_minutes"] if long else 0
    low = rules["held_share"]

    def new() -> dict[str, Any]:
        return {
            "good": [float(start)],
            "shown": float(start),
            "stands": float(start),
            "real": [float(start)],
        }

    def most(t: dict[str, Any]) -> float:
        top, shown, stands = max(t["good"]), t["shown"], t["stands"]
        grown = max(shown * (1 + growth), shown + step)
        held = max(stands * (1 + growth), stands + step)
        back = min(top, shown + rules["after_gap_step"] * top)
        found = max(grown, min(held, max(back, t["good"][-1])))
        return max(min(found, close(t)), first if hard else min(first, top))

    def close(t: dict[str, Any]) -> float:
        """What follows on the week or the longest session that was really done."""
        if hard:
            return float("inf")
        top, last = max(t["good"]), max(t["real"][-rules["long_window_weeks"] :])
        near = max(last * (1 + growth), last + step, last + rules["after_gap_step"] * top)
        old = list(reversed(t["real"]))[window:]
        return max([near, *(_share(rules, n) * x for n, x in enumerate(old, window))])

    def add(t: dict[str, Any], done: float, at: float, laid: float, room: float) -> None:
        t["real"].append(done)
        if not laid:
            t["stands"], t["shown"] = at, min(t["shown"], at)
            return
        worth, good = done * at / laid, t["good"]
        again = min(good[-1], at, worth / low)  # most of it done: once more
        kept = [_share(rules, n) * x for n, x in enumerate(reversed(good), 1)]
        if grid:
            kept = [int(x / grid + 0.5) * grid for x in kept]
        t["shown"] = min(worth, room)
        good.append(max(t["shown"], again, *kept))
        t["stands"] = at

    own, twin, lift, plans = new(), new(), 0.0, [float(start)]

    def both() -> float:
        mine = most(own)
        if not lift:
            return mine
        last = max(plans[-rules["long_window_weeks"] :])  # no jump: a step above what was asked
        jump = max(last * (1 + growth), last + step)
        return max(mine, min(mine + lift * (most(twin) - mine), jump, close(own)))

    def whole(x: float) -> float:
        return int((x + 1e-6) / grid) * grid if grid else x

    for done, at, laid, meant in weeks:
        room, other = both(), most(twin)
        now = min(max(((done / meant if meant else 0.0) - low) / (1 - low), 0.0), 1.0)
        add(twin, max(done, min(laid, whole(other))) if now else done, at, laid, other)
        add(own, done, at, laid, room)
        # What the plan laid out; a week missed altogether keeps its place and counts for nothing.
        plans.append(min(laid, whole(room), max(done, meant)) if done else 0.0)
        lift = now
    return both()


def test_hard_work_besides_the_plan_makes_its_day_a_hard_one():
    """What a recording showed above easy in training besides the plan counts for the room
    around that day, and is no work that was done."""
    rules = _rules()
    easy = dict.fromkeys(("work", "strides", "metres", "threshold", "race", "above", "pace"), 0.0)
    easy |= {"minutes": 40.0, "load": 20.0}
    enough = float(rules["hard_threshold_minutes"])
    assert not plan_templates._demanding(rules, easy)
    assert not plan_templates._demanding(rules, {**easy, plan_templates.SHOWN: enough - 1})
    assert plan_templates._demanding(rules, {**easy, plan_templates.SHOWN: enough})
    # On top of the work that counts: a short block and what the recording showed besides.
    some = {**easy, "threshold": enough - 5, "work": enough - 5}
    assert not plan_templates._demanding(rules, some)
    assert plan_templates._demanding(rules, {**some, plan_templates.SHOWN: 5.0})
    for sport, hard in (("run", {0}), ("ride", {0}), ("swim", set())):
        row = ({"sport": sport, "day": "mon"}, {**easy, plan_templates.SHOWN: enough})
        assert triathlon_templates._heavy(rules, [row])[0] == hard


# --- whole seasons ----------------------------------------------------------------------------


def _player(who) -> replay.Replay:
    return replay.Replay(*_tools(), who[0])


@cache
def _first(name: str) -> dict[str, Any]:
    who = WHO[name]
    return _player(who).look(who[1], who[2], [])


def _did(player, week: dict[str, Any], start: Any, shares: list[float]) -> list[dict[str, Any]]:
    """The sessions of ``week`` with this share of each done; one with a share of 0 was
    skipped."""
    runs = [s for s in week["sessions"] if s["role"] != "strength"]
    out = []
    for s, share in zip(runs, shares, strict=False):
        held = player.session(s, start)[1]
        if share:
            out.append({**s, "did": {k: v * share for k, v in held.items()}})
        else:
            out.append({**s, "planned": held, plan_templates.MISSED: True})
    return out


def _shares(dice: random.Random, weeks: int) -> list[list[float]]:
    """Per week and session the share that was done: whole weeks, weeks with a little, weeks
    without the long or the hard session, and gaps of one to four weeks."""
    out: list[list[float]] = []
    while len(out) < weeks:
        kind = dice.choice(["held", "held", "held", "gap", "little", "some", "skips"])
        if kind == "gap":
            out += [[0.0] * 12 for _ in range(dice.randint(1, 4))]
        elif kind == "little":
            out.append([dice.choice([0.1, 0.2, 0.24, 0.3])] * 12)
        elif kind == "some":
            out.append([dice.choice([0.5, 0.69, 0.71, 0.9])] * 12)
        elif kind == "skips":
            out.append([dice.choice([0.0, 0.5, 1.0, 1.0]) for _ in range(12)])
        else:
            out.append([1.0] * 12)
    return out[:weeks]


def _ceilings(name: str, season: dict[str, Any], at: int) -> dict[str, float]:
    """The most week ``at`` may hold, in every length the rule keeps."""
    kb, base = _tools()
    if name != "full":
        row = plan_templates.card(kb, base, season)[at]
        return {k: row[k] for k in ("week_most", "long_most", "work_most")}
    row = triathlon_templates.card(kb, base, season)[at]
    out = {"week_most": row["week_most"]}
    for sport, own in row["sports"].items():
        out |= {f"{sport}_{k}": own[k] for k in ("week_most", "long_most", "hard_most")}
    return out


def _histories(name: str, seed: int) -> tuple[list, list]:
    """Two histories of the same season: in the second every session of every week was done
    for at least as much as in the first, and nothing else differs."""
    who, dice = WHO[name], random.Random(f"{name}-{seed}")
    player, first = _player(who), _first(name)
    weeks = dice.randint(3, who[1] - 3)
    less = _shares(dice, weeks)
    more = [
        [min(max(x, dice.choice([x, x, 0.3, 0.71, 1.0])), 1.0) for x in week]
        if dice.random() < 0.5
        else list(week)
        for week in less
    ]
    return tuple(
        [_did(player, first["weeks"][n], who[2], week) for n, week in enumerate(shares)]
        for shares in (less, more)
    )  # pyright: ignore[reportReturnType]


@pytest.mark.parametrize(("name", "seed"), CASES)
def test_who_did_more_gets_no_less_and_no_worse_verdict(name, seed):
    who = WHO[name]
    player = _player(who)
    less, more = (player.look(who[1], who[2], done) for done in _histories(name, seed))
    at = sum(week["past"] for week in less["weeks"])
    low, high = _ceilings(name, less, at), _ceilings(name, more, at)
    assert all(high[k] >= low[k] - 1e-6 for k in low), (low, high)
    states = [ORDER.index(player.judge(season)[0]) for season in (less, more)]
    assert states[1] >= states[0], (player.judge(less)[:2], player.judge(more)[:2])


def _replayed(name: str, seed: int) -> tuple[Any, dict[str, Any], list]:
    """A season looked at again every week, by an athlete who does a share of what it then
    asks; with a gap in it."""
    who, dice = WHO[name], random.Random(f"{name}-again-{seed}")
    player = _player(who)
    held = dice.randint(2, who[1] - 8)
    shares = [[1.0] * 12] * held + [[0.0] * 12] * dice.randint(1, 4)
    shares += _shares(dice, dice.randint(1, 4))
    done: list = []
    for n, week in enumerate(shares):
        season = player.look(who[1], who[2], done)
        done.append(_did(player, season["weeks"][n], who[2], week))
    return player, player.look(who[1], who[2], done), done


def _held(week: dict[str, Any], sport: str | None = None) -> list[dict[str, float]]:
    """What the sessions of a week behind the athlete held, as the season counts it."""
    return [
        s["did"]
        for s in week["sessions"]
        if s["role"] != "strength" and sport in (None, s.get("sport"))
    ]


def _sizes(player, week: dict[str, Any], start: Any) -> dict[str, float]:
    """Every length of a week that the season from the start limits: the week, and per
    sport the week, the longest session and the hard minutes."""
    found = [(s, *player.session(s, start)) for s in week["sessions"] if s["role"] != "strength"]
    out = {"minutes": sum(x["minutes"] for _, _, x in found)}
    for sport in player.sports:
        mine = [x for _, own, x in found if own == sport]
        out[f"{sport} week"] = sum(x["minutes"] for x in mine)
        out[f"{sport} longest"] = max((x["minutes"] for x in mine), default=0.0)
        out[f"{sport} hard"] = sum(x["work"] - (x["pace"] if player.three else 0) for x in mine)
        if player.three:
            out[f"{sport} race pace"] = sum(x["pace"] for x in mine)
    return out


def _within_the_first(name: str, season: dict[str, Any], at: int) -> None:
    """From week ``at`` on: every week keeps its kind and holds no more than the same week of
    the season from the start, in any length."""
    who, first = WHO[name], _first(name)
    player = _player(who)
    for n in range(at, who[1]):
        now, was = season["weeks"][n], first["weeks"][n]
        assert now["kind"] == was["kind"], n
        mine, most = _sizes(player, now, who[2]), _sizes(player, was, who[2])
        assert all(mine[k] <= most[k] + 1e-6 for k in mine), (n, mine, most)


@pytest.mark.parametrize(("name", "seed"), CASES)
def test_no_week_after_a_gap_is_above_what_the_rule_allows(name, seed):
    player, season, done = _replayed(name, seed)
    assert player.judge(season)[2] == []  # the builder's own check of every week to come
    first, at = _first(name), len(done)
    _within_the_first(name, season, at)
    behind = season["weeks"][:at]
    now = [player.session(s, WHO[name][2]) for s in season["weeks"][at]["sessions"]]
    now = [
        (sport, x)
        for (sport, x), s in zip(now, season["weeks"][at]["sessions"], strict=True)
        if s["role"] != "strength"
    ]
    if name == "full":
        _full_week_is_allowed(first, behind, now)
        return
    rules, start = _rules(), WHO[name][2]
    begin = {"week": start.week, "long": start.longest, "hard": start.quality or 0}
    for what, level in begin.items():
        weeks = [
            (
                plan_templates._length(what, _held(week)),
                *first["weeks"][n]["asked"][what],
                week["meant"][what],
            )
            for n, week in enumerate(behind)
        ]
        most = _most(rules, what, level, weeks)
        assert plan_templates._length(what, [x for _, x in now]) <= most + 1e-6, (what, most)


def _full_week_is_allowed(first: dict[str, Any], behind: list, now: list) -> None:
    """The week of all sports together, and the week and the longest session of the run."""
    kb = _tools()[0]
    together = triathlon_templates._rules(kb, "together")
    weeks = [
        (
            sum(x["minutes"] for x in _held(week)),
            *first["weeks"][n]["asked"]["together"],
            week["meant"]["together"],
        )
        for n, week in enumerate(behind)
    ]
    total = sum(x.week or 0 for x in SPORTS.values())
    assert sum(x["minutes"] for _, x in now) <= _most(together, "week", total, weeks) + 1e-6
    rules = triathlon_templates._rules(kb, "run")
    for what, begin in (("week", SPORTS["run"].week), ("long", SPORTS["run"].longest)):
        weeks = [
            (
                plan_templates._length(what, _held(week, "run")),
                *first["weeks"][n]["asked"]["run"][what],
                week["meant"]["run"][what],
            )
            for n, week in enumerate(behind)
        ]
        mine = plan_templates._length(what, [x for sport, x in now if sport == "run"])
        assert mine <= _most(rules, what, float(begin or 0), weeks) + 1e-6, what


@pytest.mark.parametrize("name", list(WHO))
@pytest.mark.parametrize("share", [0.9, 0.95, 0.97, 0.98])
def test_who_does_nearly_all_of_it_keeps_the_plan(name, share):
    """Nobody trains to the minute: with 90% and more of every session the season stays the
    season from the start, session for session, to its last week, and so does its outlook."""
    who = WHO[name]
    player, first, done = _player(who), _first(name), []
    for n in range(who[1]):
        if n % 3 == 0 or n == who[1] - 1:
            season = player.look(who[1], who[2], done)
            assert [w["sessions"] for w in season["weeks"][n:]] == [
                w["sessions"] for w in first["weeks"][n:]
            ], n
            assert player.judge(season) == player.judge(first), n
        done.append(_did(player, first["weeks"][n], who[2], [share] * 12))


def _ends(name: str, share: float) -> tuple[int, dict[str, float]]:
    """A season in which ``share`` of every session is done: the verdict at the end, and the
    most every length of a week to come ever asked."""
    who = WHO[name]
    player = _player(who)
    found = player.run(who[1], who[2], replay.more(share))
    most: dict[str, float] = {}
    for n, week in enumerate(found):
        for key, value in _sizes(player, week.season["weeks"][n], who[2]).items():
            most[key] = max(most.get(key, 0.0), value)
    return ORDER.index(found[-1].state), most


@pytest.mark.parametrize("name", list(WHO))
def test_a_share_of_every_session_gives_evenly_more(name):
    """No cliff under ``done_share``: from most of every session to nearly all of it the
    season asks more with every step, and no step gives less or a worse verdict."""
    shares = (0.7, 0.8, 0.9) if name == "full" else (0.7, 0.75, 0.8, 0.85, 0.9)
    found = [_ends(name, share) for share in shares]
    whole = _ends(name, 1.0) if name != "full" else found[-1]
    assert found[-1] == whole and found[-1][0] == ORDER.index("on_course")
    for (low, less), (high, more) in pairwise(found):
        assert high >= low
        assert all(more[key] >= less[key] - 1e-6 for key in less), (less, more)
    longest = [most[f"{'ride' if name == 'full' else 'run'} longest"] for _, most in found]
    # A longest session is bound by what was really done as well: 80% of every one of them
    # holds it where it was, and from there on it grows with every share.
    assert longest == sorted(longest) and longest[0] < longest[-2] < longest[-1], longest


@pytest.mark.parametrize("left", [8, 7, 6])
def test_one_missed_week_late_in_a_first_10_km_is_tight(left):
    """What the missed week leaves is not rounded down, so it costs no round step more."""
    who = WHO["starter"]
    found = _player(who).run(who[1], who[2], replay.nothing_in(left))
    assert found[-1].state == "tight", found[-1].reasons


@pytest.mark.parametrize("name", ["half", "full"])
def test_a_month_away_does_not_start_with_the_first_steps(name):
    """The longest session of the first load week back is a share of what it was."""
    who, rules = WHO[name], _rules()
    player, first = _player(who), _first(name)
    at = who[1] // 2
    done = [_did(player, week, who[2], [1.0] * 12) for week in first["weeks"][:at]]
    season = player.look(who[1], who[2], [*done, *[[]] * rules["long_window_weeks"]])
    back = next(
        w for w in season["weeks"][at + rules["long_window_weeks"] :] if w["kind"] == "load"
    )
    gap = season["weeks"].index(back) - at  # with a recovery week in between a little longer

    def sizes(key):
        held = [_sizes(player, week, who[2])[key] for week in first["weeks"][:at]]
        left = max(_share(rules, gap + ago) * x for ago, x in enumerate(reversed(held)))
        return max(held), left, _sizes(player, back, who[2])[key]

    _, left, now = sizes("minutes")
    week_is_full = now >= 0.88 * left  # then a longest session may have to give way to the week
    for sport in player.sports:
        was, left, now = sizes(f"{sport} longest")
        most = rules["after_break_share"] * was
        assert now <= most + rules["round_minutes"], (sport, was, now)
        near = 4 if week_is_full else 2
        assert now >= left - near * rules["round_minutes"], (sport, left, now)


@pytest.mark.parametrize("name", list(WHO))
@pytest.mark.parametrize("missed", [1, 2])
def test_a_missed_week_or_two_at_every_moment(name, missed):
    """Ill for one week or two, whenever: the weeks after are within the rule and within the
    season from the start, every week keeps its kind, and missing two is never better than
    missing one."""
    who = WHO[name]
    player, first = _player(who), _first(name)
    for at in range(1, who[1] - missed - 1):
        done = [_did(player, week, who[2], [1.0] * 12) for week in first["weeks"][:at]]
        states = []
        for gone in (missed - 1, missed):
            season = player.look(who[1], who[2], [*done, *[[]] * gone])
            state, _, faults = player.judge(season)
            assert faults == [], (at, gone, faults[:3])
            _within_the_first(name, season, at + gone)
            states.append(ORDER.index(state))
        assert states[1] <= states[0], (at, states)
        before = _sizes(player, first["weeks"][at - 1], who[2])["minutes"]
        back = _sizes(player, season["weeks"][at + missed], who[2])["minutes"]
        assert back <= max(before, _sizes(player, first["weeks"][at + missed], who[2])["minutes"])


@pytest.mark.parametrize("name", list(WHO))
def test_a_recovery_week_after_a_gap_is_one_and_counts_as_done(name):
    """The recovery week that follows on missed weeks, done as it was planned then: it is
    still a recovery week, and it does not count as a week that was mostly missed."""
    who = WHO[name]
    player, first = _player(who), _first(name)
    rests = [n for n, w in enumerate(first["weeks"]) if w["kind"] == "recovery" and n > 4]
    for rest in rests[:3]:
        for missed in (1, 2):
            done = [_did(player, w, who[2], [1.0] * 12) for w in first["weeks"][: rest - missed]]
            done += [[]] * missed
            season = player.look(who[1], who[2], done)
            week = season["weeks"][rest]
            assert week["kind"] == "recovery"
            ahead = _ceilings(name, season, rest)
            done.append(_did(player, week, who[2], [1.0] * 12))
            after = player.look(who[1], who[2], done)
            assert after["weeks"][rest]["kind"] == "recovery" and after["weeks"][rest]["past"]
            found = _ceilings(name, after, rest + 1)
            # Hard work waits when the test of that week did not fit in it yet.
            kept = [k for k in ahead if "work" not in k and "hard" not in k]
            assert all(found[k] >= ahead[k] - 1e-6 for k in kept), (rest, missed, ahead, found)
            _within_the_first(name, after, rest + 1)


@pytest.mark.parametrize("name", list(WHO))
@pytest.mark.parametrize("role", ["long", "key", "easy"])
def test_skipping_one_kind_of_session_gives_no_more_of_another(name, role):
    who = WHO[name]
    for n, week in enumerate(_player(who).run(who[1], who[2], replay.without(role))):
        assert week.faults == [], (n, week.faults[:3])
        if n % 2 == 0:
            _within_the_first(name, week.season, n)


def _excess(name: str, doing: replay.Doing) -> dict[str, float]:
    """Per sport the most a longest session to come was above what follows on the longest one
    that counts as done in the weeks before it: a step, the room after a gap, the share a
    break leaves, or the first steps."""
    who, (kb, _) = WHO[name], _tools()
    player, first = _player(who), _first(name)
    done: list[list[dict[str, Any]]] = []
    worst = dict.fromkeys(player.sports, 0.0)

    def longest(sessions: list[dict[str, Any]], sport: str) -> float:
        runs = [s for s in sessions if s["role"] != "strength"]
        runs = [s for s in runs if s.get("sport", sport) == sport and not s.get("missed")]
        return max((player.session(s, who[2])[1]["minutes"] for s in runs), default=0.0)

    for n in range(who[1]):
        season = player.look(who[1], who[2], done)
        now = season["weeks"][n]["sessions"]
        for sport in player.sports:
            rules = triathlon_templates._rules(kb, sport) if name == "full" else kb["rules"]
            window = rules["long_window_weeks"]
            if n < window:
                continue
            held = max(longest(w["sessions"], sport) for w in season["weeks"][n - window : n])
            start = SPORTS[sport] if name == "full" else who[2]
            weeks = first["weeks"][: n + 1]
            top = max(start.longest, *(longest(week["sessions"], sport) for week in weeks))
            follows = max(
                plan_templates.safe(held, rules["long_growth"], rules["long_step_minutes"]),
                held + rules["after_gap_step"] * top,
                rules["after_break_share"] * top,
                min(rules["first_long_minutes"], top),
            )
            worst[sport] = max(worst[sport], longest(now, sport) - follows)
        shares = [doing(n, who[1] - 1 - n, s) for s in now if s["role"] != "strength"]
        done.append(_did(player, season["weeks"][n], who[2], shares))
    return worst


def _wobbly(seed: int) -> replay.Doing:
    """Every session done for most of it, each for another share."""
    dice = random.Random(seed)
    return lambda n, left, s: dice.choice([0.7, 0.75, 0.8, 0.85, 0.89, 1.0])


@pytest.mark.parametrize("name", list(WHO))
def test_the_longest_session_follows_on_what_was_done(name):
    """In every sport, whatever was done: steady shares, a share per session, skipped long
    sessions and gaps. The lift between ``held_share`` and ``done_share`` counts what was
    asked and not what was done, so it stays within this bound too."""
    weeks, few = WHO[name][1], name == "full"
    doings = [replay.more(share) for share in ((0.8, 0.85) if few else (0.72, 0.75, 0.8, 0.85))]
    doings += [_wobbly(seed) for seed in ((1,) if few else (1, 2, 40, 42))]
    doings += [replay.without("long", every) for every in ((3,) if few else (2, 3))]
    if not few:
        doings += [replay.nothing_in(left, left - 1) for left in range(weeks - 3, 4, -4)]
    for doing in doings:
        found = _excess(name, doing)
        assert all(over <= 1e-6 for over in found.values()), found


@pytest.mark.parametrize(("gap", "most"), [((7, 6), [175, 95, 210]), ((23, 22, 21), [50, 50, 80])])
def test_the_long_ride_after_a_gap_follows_on_what_was_done(gap, most):
    """Everything done but the weeks of the gap, with so many weeks to go: the long ride of
    the first weeks back is a step above the ride before it, not above the season."""
    who = WHO["full"]
    player, done, rides = _player(who), [], []
    back = who[1] - min(gap)
    for n in range(back + len(most)):
        week = player.look(who[1], who[2], done)["weeks"][n]
        if n >= back:
            rides.append(_sizes(player, week, who[2])["ride longest"])
        share = 0.0 if who[1] - 1 - n in gap else 1.0
        done.append(_did(player, week, who[2], [share] * len(week["sessions"])))
    assert all(ride <= top for ride, top in zip(rides, most, strict=True)), rides
    assert rides[-1] > rides[0]


def test_most_of_one_week_holds_and_most_of_every_week_shrinks():
    """What ``held_share`` gives: one such week keeps what was reached, every week at that
    share is laid out a little smaller each time, and the goal gets out of reach."""
    rules = _rules()
    share = rules["held_share"]
    for what, top in (("week", 200.0), ("long", 100.0)):
        level = _level(top, what)
        for _ in range(3):
            level.add(top, level.asks(top), top)
        level.add(plan_templates.counted(rules, share * top, top), level.asks(top), top)
        assert level.most() >= top, what
    who = WHO["starter"]
    player = _player(who)
    found = player.run(who[1], who[2], replay.more(share))
    sizes = [_sizes(player, week.season["weeks"][n], who[2]) for n, week in enumerate(found)]
    weeks, longs = [x["minutes"] for x in sizes], [x["run longest"] for x in sizes]
    assert max(weeks) == weeks[0] and max(longs) == longs[0]
    assert weeks[10] < weeks[2] < weeks[0] and longs[10] < longs[2] < longs[0]
    assert found[-1].state == "not_enough"


def test_everything_for_longer_keeps_a_full_triathlon_on_course():
    """A brick whose run was longer than one is laid out for is a brick done."""
    who = WHO["full"]
    found = _player(who).run(who[1], who[2], replay.more(1.3))
    assert [week.state for week in found if week.state != "on_course"] == []
    assert found[-1].faults == []


@pytest.mark.parametrize("sport", ["swim", "run"])
def test_a_skipped_sport_gives_no_more_race_pace(sport):
    """Without its swims or runs a week has room: not for more race pace in the long ride
    than the same week of the season from the start."""
    who = WHO["full"]

    def doing(n: int, left: int, s: dict[str, Any]) -> float:
        return 0.0 if s["sport"] == sport else 1.0

    for n, week in enumerate(_player(who).run(who[1], who[2], doing)):
        if n % 3 == 0 or week.left <= 4:
            _within_the_first("full", week.season, n)


@pytest.mark.parametrize("name", list(WHO))
def test_a_season_held_as_planned_stays_the_season(name):
    who = WHO[name]
    player, first = _player(who), _first(name)
    for held in (1, who[1] // 3, who[1] // 2, who[1] - 2):
        done = [_did(player, week, who[2], [1.0] * 12) for week in first["weeks"][:held]]
        season = player.look(who[1], who[2], done)
        for n in range(held, who[1]):
            assert season["weeks"][n]["sessions"] == first["weeks"][n]["sessions"], (held, n)
        assert player.judge(season)[:2] == player.judge(first)[:2]


def _digest(season: dict[str, Any]) -> str:
    text = json.dumps([w["sessions"] for w in season["weeks"]], sort_keys=True, default=str)
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def _runner(dice: random.Random) -> tuple[tuple[str, str, str], int, Start]:
    """A runner as they come: so often a week, a longest run that fits that, days or none."""
    kb = _tools()[0]
    goal = dice.choice(["10k", "half"])
    week = dice.choice(range(40, 500, 10))
    often = max(2, min(6, round(week / dice.choice([35, 45, 55, 70]))))
    longest = min(5 * round(week / often * dice.uniform(1.0, 1.9) / 5), 150)
    days = () if dice.random() < 0.5 else dice.sample(plan_templates.DAYS, often)
    start = Start(
        longest=longest,
        week=week,
        quality=dice.choice([None, 0, 10, 15, 20, 30]),
        days=tuple(sorted(days, key=plan_templates.DAYS.index)),
        long_day=dice.choice(["", "", "sat", "sun"]),
    )
    size = plan_templates.size_for(kb, goal, start)
    return ("pyramidal", goal, size), dice.randint(8, 26), start


def _triathlete(dice: random.Random) -> tuple[tuple[str, str, str], int, Athlete]:
    kb, sports = _tools()[0], {}
    for sport, (low, high, often) in {
        "swim": (40, 240, 2.5),
        "ride": (90, 520, 2.5),
        "run": (40, 320, 3),
    }.items():
        week = dice.choice(range(low, high, 10))
        longest = 5 * round(week / often * dice.uniform(1.0, 1.8) / 5)
        sports[sport] = Start(longest=longest, week=week, quality=dice.choice([None, 0, 20, 40]))
    athlete = Athlete(sports=sports, css=dice.choice([None, None, 110, 150, 200]))
    size = triathlon_templates.size_for(kb, "full", athlete)
    return ("friel", "full", size), dice.randint(16, 34), athlete


# The seasons of these athletes as the rule before this one built them: growth in ordinary
# weeks is not this rule's business. Eight of them changed on purpose since (#1182): who does less
# than the first steps starts with those, and a long session leaves room for a second one.
# For running with the recovery weeks as they are for who runs much or on few days (#1189), and
# with four days as the usual week of a small half marathon plan.
# Two more (#1189): the first recovery week of who once rode far longer than the season goes is
# a share of the season. And in the full distance the brick with race pace and a long ride or run
# that is still short go before the key session (#1182). One more: a threshold swim is swum at CSS
# pace, so it takes a little less time (#1217). And a runner who wishes the long run on Saturday
# gets it there, and no longer on the Sunday of the smallest size (#1209).
BEFORE = {
    "run": (
        "41ba20af5d 0032409621 5b0109035c debf85b48b 9e0fa92908 d27c4114d8 a9c7fea34e 64ea9c7133 "
        "5764702fe8 bd05b716da 51a1867a3f 762010cae3 228220c76f d4e26d29be e6c2939f1b 014fd6f44b "
        "39b2c907be 381fc8a12a 7d11a4b49d a10045bd44 64a8e4da30 9eb862199e a6f7c4ac5b 63693d5ba9 "
        "ca96d7436c 5bab465372 a33e122047 baea4a28ba 3d61f20ef9 780c01a670 06b11502ef c2975b1696 "
        "270b59abac f85ed3e4d2 3636a515d1 5e96e51c09 897bb5943a 41463302cc 7f0a1e8191 2ff99ec931 "
        "3419865e3c c1531836ef 8677403a24 2718da5475 8d6371b200 dda50092da fafde0ae7f 2e6f1b013d "
        "fc6766a241 e428646272 6514bd2be8 a1876b8367 cf65b642e2 72997384ef 013dfe1805 77f4ffa771 "
        "b114be9fe2 25eb244ca2 c2bd13c237 de2fe5386f"
    ),
    "full": (
        "af1b3f4b6e 587c1a23e6 6730dd7334 c77bd70118 86ca3c9b45 b80e045d8c d2b64a9bec 00a380cc75 "
        "2ea129346d 23e32a8ec4 80601ec5a0 f1ec9efcc4"
    ),
}


@pytest.mark.parametrize("kind", list(BEFORE))
def test_seasons_from_the_start_are_what_they_were(kind):
    dice, found = random.Random(f"before-{kind}"), []
    for _ in range(60 if kind == "run" else 12):
        names, weeks, start = (_runner if kind == "run" else _triathlete)(dice)
        kb, base = _tools()
        if kind == "full":  # as a plan is made again that was stored before the aims (#1245)
            kb = triathlon_templates.before_aims(kb, *names[:2])
        found.append(_digest(replay.Replay(kb, base, names).look(weeks, start, [])))
    assert " ".join(found) == BEFORE[kind]


@pytest.mark.parametrize("name", list(WHO))
def test_the_same_history_gives_the_same_season(name):
    who = WHO[name]
    less, more = _histories(name, 3)
    for done in (less, more):
        again = json.loads(json.dumps(done))  # another copy of the same
        one, two = (_player(who).look(who[1], who[2], x) for x in (done, again))
        assert _digest(one) == _digest(two)
        assert _player(who).judge(one) == _player(who).judge(two)
        assert _ceilings(name, one, len(done)) == _ceilings(name, two, len(done))
