"""What follows safely on what an athlete really did (``plan_templates._Level``): the rule by
itself, and whole seasons of made-up athletes who miss training in every possible way."""

from __future__ import annotations

import hashlib
import json
import random
from functools import cache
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


def _after(done: tuple[float, ...], asked: float = 200) -> plan_templates._Level:
    """A level of 200 after weeks that each asked the same and held ``done``."""
    level = _level()
    for week in done:
        level.add(week, level.asks(asked))
    return level


def test_a_missed_week_leaves_the_share_of_the_knowledge_base():
    rules = _rules()
    shares = [*rules["after_gap_shares"], rules["after_break_share"]]
    assert shares == sorted(shares, reverse=True)
    for missed in range(1, 7):
        share = shares[min(missed, len(shares)) - 1]
        assert _after((200, *[0] * missed)).most() == pytest.approx(200 * share)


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
    assert not skipped.rested


def test_a_lighter_week_done_holds_what_the_weeks_before_reached():
    level = _after((200, 200))
    level.add(120, level.asks(120))  # a recovery week, done as it was asked
    assert level.level == pytest.approx(200) and not level.rested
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
    assert found[6] == pytest.approx(share * 105)
    assert found[8] == pytest.approx((share + step) * 105)
    assert found[10] >= 105 and found[12] >= 115
    assert all(found[n] == found[n + 1] for n in (1, 5, 7))  # the ride's weekends between


@pytest.mark.parametrize(("missed", "weeks"), [(1, 2), (2, 3), (3, 3), (6, 4)])
def test_on_the_way_back_there_is_no_recovery_week(missed, weeks):
    """As long as the week may not hold what the season stands at, the gap was the rest."""
    level, rests = _after((200, 200, *[0] * missed)), []
    for _ in range(6):
        rests.append(not level.rested)
        level.add(level.most() or 0, level.asks(200))
    assert rests == [False] * weeks + [True] * (6 - weeks)
    assert not _after((200, 200, 200)).rested and not _after((200, 150)).rested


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
    the season from the start stood at, and what that week of it asked."""
    hard = what == "hard"
    growth = 0.0 if hard else rules[f"{what}_growth"]
    step = rules["hard_step_minutes" if hard else f"{what}_step_minutes"]
    first = rules["hard_first_minutes" if hard else f"first_{what}_minutes"]
    left = [*rules["after_gap_shares"], rules["after_break_share"]]
    good, shown, stands = [float(start)], float(start), float(start)

    def most() -> float:
        top = max(good)
        grown = max(shown * (1 + growth), shown + step)
        held = max(stands * (1 + growth), stands + step)
        back = min(top, shown + rules["after_gap_step"] * top)
        return max(grown, min(held, max(back, good[-1])), first if hard else min(first, top))

    for done, at, laid in weeks:
        if not laid:
            stands, shown = at, min(shown, at)
            continue
        worth, room = done * at / laid, most()
        again = min(good[-1], at, worth / rules["held_share"])  # most of it done: once more
        kept = max(left[min(n, len(left) - 1)] * x for n, x in enumerate(reversed(good)))
        shown = min(worth, room)
        good.append(max(shown, again, kept))
        stands = at
    return most()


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
    """The sessions of ``week`` with this share of each done; nothing of a share of 0."""
    runs = [s for s in week["sessions"] if s["role"] != "strength"]
    out = []
    for s, share in zip(runs, shares, strict=False):
        if share:
            held = player.session(s, start)[1]
            out.append({**s, "did": {k: v * share for k, v in held.items()}})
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


@pytest.mark.parametrize(("name", "seed"), CASES)
def test_no_week_after_a_gap_is_above_what_the_rule_allows(name, seed):
    player, season, done = _replayed(name, seed)
    assert player.judge(season)[2] == []  # the builder's own check of every week to come
    first, at = _first(name), len(done)
    now = [player.session(s, WHO[name][2]) for s in season["weeks"][at]["sessions"]]
    now = [
        (sport, x)
        for (sport, x), s in zip(now, season["weeks"][at]["sessions"], strict=True)
        if s["role"] != "strength"
    ]
    if name == "full":
        _full_week_is_allowed(first, done, now)
        return
    rules, start = _rules(), WHO[name][2]
    lengths = {
        "week": (start.week, lambda xs: sum(x["minutes"] for x in xs)),
        "long": (start.longest, lambda xs: max((x["minutes"] for x in xs), default=0.0)),
        "hard": (start.quality or 0, lambda xs: sum(x["work"] for x in xs)),
    }
    for what, (begin, size) in lengths.items():
        weeks = [
            (size([s["did"] for s in week]), *first["weeks"][n]["asked"][what])
            for n, week in enumerate(done)
        ]
        most = _most(rules, what, begin, weeks)
        assert size([x for _, x in now]) <= most + 1e-6, (what, most)


def _full_week_is_allowed(first: dict[str, Any], done: list, now: list) -> None:
    """The week of all sports together, and the week and the longest session of the run."""
    kb = _tools()[0]
    together = triathlon_templates._rules(kb, "together")
    weeks = [
        (sum(s["did"]["minutes"] for s in week), *first["weeks"][n]["asked"]["together"])
        for n, week in enumerate(done)
    ]
    total = sum(x.week or 0 for x in SPORTS.values())
    assert sum(x["minutes"] for _, x in now) <= _most(together, "week", total, weeks) + 1e-6
    rules = triathlon_templates._rules(kb, "run")
    for what, begin in (("week", SPORTS["run"].week), ("long", SPORTS["run"].longest)):
        size = sum if what == "week" else lambda xs: max(xs, default=0.0)
        weeks = [
            (
                size([s["did"]["minutes"] for s in week if s["sport"] == "run"]),
                *first["weeks"][n]["asked"]["run"][what],
            )
            for n, week in enumerate(done)
        ]
        mine = size([x["minutes"] for sport, x in now if sport == "run"])
        assert mine <= _most(rules, what, float(begin or 0), weeks) + 1e-6, what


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
# weeks is not this rule's business.
BEFORE = {
    "run": (
        "c32199434f b56d35c415 21ae1f5f89 9b1d8f23f5 fe19aed0c2 a5a56e3566 a9c7fea34e 64ea9c7133 "
        "240863647b bd05b716da 51a1867a3f 762010cae3 228220c76f dbac667f3f 52a0ce2ff6 3497cf58d1 "
        "4d7c8901c9 6cde2aaf74 7d11a4b49d f716621646 64a8e4da30 c8f6f28661 64b57d4a76 63693d5ba9 "
        "ca96d7436c bc6c387c18 a33e122047 58c26afc26 3c29d1496e 780c01a670 97464536a1 25ddb6ae66 "
        "270b59abac cc8347c426 35a89b6bdf 5e96e51c09 9787b6a652 5faaed0a5d 52d0adea21 de26add517 "
        "0ff53ea1fa 0d8ede99f1 8677403a24 2718da5475 f51ca77c8d dda50092da 26a965bdc1 0454917fd3 "
        "fc6766a241 a273466748 6514bd2be8 a1876b8367 cf65b642e2 72997384ef d7b5d72a0e 9b93909f67 "
        "0c00bdcaa5 25eb244ca2 f526543997 f656fd4f8f"
    ),
    "full": (
        "1f78c28a85 587c1a23e6 d8f45c38d2 9450371f04 86ca3c9b45 f005bf9e35 55a81fdb8e 00a380cc75 "
        "1dffc8fa5e 23e32a8ec4 bd3c297258 f1ec9efcc4"
    ),
}


@pytest.mark.parametrize("kind", list(BEFORE))
def test_seasons_from_the_start_are_what_they_were(kind):
    dice, found = random.Random(f"before-{kind}"), []
    for _ in range(60 if kind == "run" else 12):
        names, weeks, start = (_runner if kind == "run" else _triathlete)(dice)
        found.append(_digest(replay.Replay(*_tools(), names).look(weeks, start, [])))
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
