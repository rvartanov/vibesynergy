"""Seasons replayed with made-up athletes who miss, skip, or do more (``template_replay``)."""

from __future__ import annotations

from functools import cache

import pytest
import template_replay as replay

from vibesynergy.query import plan_templates, workout_method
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
    for n, week in enumerate(found):
        assert week.faults == [], week.left
        last = found[max(n - 4, 0) : n]
        if len(last) == 4:
            did, asked = max(w.minutes for w in last), max(w.planned for w in last)
            assert week.planned <= max(did * 1.2 + 45, asked) + 1
