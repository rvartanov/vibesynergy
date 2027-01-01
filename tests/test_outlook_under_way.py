"""What a plan that is under way says to somebody who does a little less of every session
(docs/design/plan-templates.md, "Outlook"): tight while the race can be done on that training,
and out of reach when it can not. The plan that is stored stays when the goal is out of reach, as
in the app. All athletes are made up."""

from __future__ import annotations

from functools import cache
from typing import Any

import pytest
from template_replay import Replay

from vibesynergy.query import plan_templates, workout_method
from vibesynergy.query.plan_templates import Start
from vibesynergy.query.triathlon_templates import Athlete

RUNNER = Start(longest=90, week=290, quality=20)
THREE = Athlete(
    sports={
        "swim": Start(longest=60, week=150, quality=10),
        "ride": Start(longest=150, week=300, quality=30),
        "run": Start(longest=75, week=160, quality=20),
    }
)


@cache
def _tools() -> tuple[Any, Any]:
    return plan_templates.load(), workout_method.load(None)


def _lives(names: tuple[str, str, str], weeks: int, start: Any, share: float) -> list[Any]:
    """The judgement at the start of every week, for who does this share of every session."""
    player = Replay(*_tools(), names)
    done: list[list[dict[str, Any]]] = []
    stored, found = None, []
    for n in range(weeks):
        season = player.look(weeks, start, done)
        state, reasons, _faults = player.judge(season)
        found.append((state, {r["code"]: r for r in reasons}))
        if state != "not_enough" or stored is None:
            stored = season
        week = []
        for s in stored["weeks"][n]["sessions"]:
            if s["role"] != plan_templates.STRENGTH:
                _sport, x = player.session(s, start)
                week.append({**s, "did": {k: v * share for k, v in x.items()}})
        done.append(week)
    return found


MARATHON = (("pyramidal", "marathon", "middle"), 18, RUNNER)
CLOSE = {
    "marathon": (*MARATHON, 0.85, "long"),
    "olympic": (("friel", "olympic_tri", "large"), 16, THREE, 0.75, "continuous"),
    "full": (("friel", "full", "small"), 28, THREE, 0.85, "bricks"),
}


@pytest.mark.parametrize("case", CLOSE)
def test_who_does_a_little_less_reads_tight_and_keeps_a_plan(case):
    *who, code = CLOSE[case]
    found = _lives(*who)
    assert "not_enough" not in [state for state, _ in found]
    state, short = found[-1]
    assert state == "tight" and code in short


@pytest.mark.parametrize("share", [0.75, 0.6])
def test_who_does_much_less_of_a_marathon_still_reads_that_it_is_out_of_reach(share):
    """Not before the longest run that can still be reached is under 120 minutes."""
    found = _lives(*MARATHON, share)
    first = next(short for state, short in found if state == "not_enough")
    assert first["long"]["reached"] < 120
    assert found[-1][0] == "not_enough"


def test_who_begins_is_held_to_the_line_of_who_begins():
    """A new marathon plan that comes to 120 minutes and not to 135 is not made."""
    kb, base = _tools()
    seen = []
    for weeks in range(12, 19):
        for longest in (55, 60, 65, 70, 75, 80):
            start = Start(longest=longest, week=240, quality=15)
            season = plan_templates.season(
                kb, base, "pyramidal", "marathon", "small", weeks=weeks, start=start
            )
            found = plan_templates.outlook(kb, base, season)
            for r in found["reasons"]:
                if r["code"] == "long" and 120 <= r["reached"] < 135:
                    seen.append(found["state"])
    assert seen and set(seen) == {"not_enough"}
