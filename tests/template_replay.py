"""Replays a season with a made-up athlete: week by week the athlete does something with the
plan, and the season is looked at again from what was really done (docs/design/plan-templates.md,
step 5). Nothing here reads or writes a stored plan."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vibesynergy.query import plan_templates as pt
from vibesynergy.query import triathlon_templates as tt

Doing = Callable[[int, int, dict[str, Any]], float]  # (week number, weeks to race, session): share


def everything(n: int, left: int, s: dict[str, Any]) -> float:
    return 1.0


def nothing_in(*lefts: int) -> Doing:
    return lambda n, left, s: 0.0 if left in lefts else 1.0


def without(role: str, every: int = 1) -> Doing:
    return lambda n, left, s: 0.0 if s["role"] == role and n % every == 0 else 1.0


def more(share: float) -> Doing:
    return lambda n, left, s: share


def now_and_then(seed: int, chance: float) -> Doing:
    dice = random.Random(seed)
    return lambda n, left, s: 1.0 if dice.random() < chance else 0.0


@dataclass
class Week:
    left: int
    season: dict[str, Any]  # as looked at again at the start of this week
    state: str
    reasons: list[dict[str, Any]]
    faults: list[str]
    planned: float
    done: list[dict[str, Any]]

    @property
    def minutes(self) -> float:
        return sum(s["did"]["minutes"] for s in self.done if "did" in s)


class Replay:
    def __init__(self, kb: Any, base: Any, names: tuple[str, str, str]) -> None:
        self.kb, self.base, self.names = kb, base, names
        self.goal = kb["goals"][names[1]]
        self.three = self.goal["sport"] == "triathlon"
        self.sports = tt.SPORTS if self.three else (self.goal["sport"],)
        if self.three:
            self.methods = tt.methods(kb, base, self.goal["race"])
        else:
            sport, race = self.goal["sport"], self.goal["race"]
            self.methods = {sport: pt.measured(kb, base, sport, pt.FEEL, race)}

    def look(self, weeks: int, start: Any, done: pt.Past) -> dict[str, Any]:
        who = {"athlete" if self.three else "start": start}
        return (tt if self.three else pt).season(
            self.kb, self.base, *self.names, weeks=weeks, done=done, **who
        )

    def session(self, s: dict[str, Any], start: Any = None) -> tuple[str, dict[str, float]]:
        """What a session holds for this athlete: a slower swimmer needs longer for it."""
        sport = s.get("sport") or self.sports[0]
        css = getattr(start, "css", None)
        return sport, pt._session(self.methods[sport], s, css)

    def judge(self, season: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[str]]:
        module = tt if self.three else pt
        found = module.outlook(self.kb, self.base, season)
        return found["state"], found["reasons"], module.faults(self.kb, self.base, season)

    def run(self, weeks: int, start: Any, doing: Doing) -> list[Week]:
        """The whole season, looked at again at the start of every week."""
        done: list[list[dict[str, Any]]] = []
        out = []
        for n, left in enumerate(range(weeks - 1, -1, -1)):
            season = self.look(weeks, start, done)
            state, reasons, faults = self.judge(season)
            held, planned = [], 0.0
            for s in season["weeks"][n]["sessions"]:
                if s["role"] == pt.STRENGTH:
                    continue
                _, x = self.session(s, start)
                share = doing(n, left, s)
                planned += x["minutes"]
                if share:
                    held.append({**s, "did": {k: v * share for k, v in x.items()}})
                else:  # asked, and not done
                    held.append({**s, "planned": x, pt.MISSED: True})
            done.append(held)
            out.append(Week(left, season, state, reasons, faults, planned, held))
        return out
