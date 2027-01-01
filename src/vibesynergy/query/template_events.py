"""Events and fixed moments in the season of a plan template (docs/design/plan-templates.md,
"Events and fixed moments").

An event without training (a holiday, a trip, a day away) takes its days out of the season: a
key session or a long one moves to a free day of that week, and what has no place is gone, so
the weeks after it build up from what is left. A fixed moment (a club training, a class) is a
training of its week: it takes the place of a session of its own kind, and the rest of the week
is laid around it.

:class:`Events` holds them for a season, a day counted from the Monday of the goal's week as in
``template_races``; :func:`week` gives what they and the races mean for one week. Which days
an event takes, and what a moment weighs, is read by the week calculation's own functions
(``template_life.events``).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from typing import Any, Protocol

from vibesynergy.query import template_races
from vibesynergy.query.template_races import DAYS, WEEK, Moment, Race, Week

FIXED = "fixed"  # the role of a moment in a week


@dataclass(frozen=True)
class Events:
    """The events and moments of a season."""

    off: frozenset[int] = frozenset()  # days without any training
    quiet: frozenset[int] = frozenset()  # days without a key session or a test
    hard: frozenset[int] = frozenset()  # days an event makes hard, without a session of the plan
    moments: tuple[Moment, ...] = ()
    room: int = 2  # the days between two hard days
    lent: tuple[tuple[int, float], ...] = ()  # per week to the race, minutes for a race block
    behind: tuple[tuple[int, bool], ...] = ()  # per week behind, whether it was a recovery week

    @property
    def heavy(self) -> frozenset[int]:
        """The hard days that are no session of the template."""
        return self.hard | {m.day for m in self.moments if m.heavy}


NONE = Events()


class Who(Protocol):
    """An athlete (``plan_templates.Start``, ``triathlon_templates.Athlete``)."""

    @property
    def races(self) -> tuple[Race, ...]: ...

    @property
    def events(self) -> Events: ...

    @property
    def days(self) -> tuple[str, ...]: ...


Kinds = list[tuple[int, str, str]]  # per week: weeks to the race, its kind, its phase


def rests(who: Who) -> frozenset[int]:
    """The weeks, in weeks to the race, without one day to train: a week off."""
    off, own = who.events.off, [n for n, d in enumerate(DAYS) if not who.days or d in who.days]
    weeks = {-(day // WEEK) for day in off}
    return frozenset(w for w in weeks if w >= 0 and all(n - WEEK * w in off for n in own))


def rhythm(
    kinds: Kinds, who: Who, m: dict[str, Any], tests: Collection[int]
) -> tuple[Kinds, Collection[int]]:
    """The weeks of a season and those with a test, with what its long races and weeks off do to
    the rhythm.

    A week off takes the place of the recovery week right before or after it, which trains on.
    One that comes after fewer load weeks than the method has comes a week later, but not as
    the last week before the peak, which would leave the load nothing to build to. The weeks
    nearer to the race keep their place, and the weeks behind what they were. The test of a
    recovery week that moved goes along, or to the next one."""
    every, behind = m["recovery_every"], dict(who.events.behind)
    was = template_races.rhythm(kinds, who.races, every)
    away, fixed = rests(who), {left for r in who.races for left in template_races.eased(r)}
    usual = {left: kind for left, kind, _ in was}
    order = [left for left, kind, _ in was if kind in ("load", "recovery")]
    names = usual | {n: "recovery" if behind[n] else "load" for n in order if n in behind}

    def gives_way(left: int) -> bool:
        """Whether this is a recovery week that can be a load week, or was one already."""
        rest = usual.get(left) == "recovery" and left not in away and left not in fixed
        return rest and not behind.get(left, False)

    for off in (left for left in order if left in away):
        for beside in filter(gives_way, (off + 1, off - 1)):
            names |= {beside: "load", off: "recovery"}
        if off - 1 in away:  # the next week is off too: what comes after that one counts
            continue
        for left in range(off - 2, off - every, -1):
            if usual.get(left) == "recovery":
                free = left - 1 not in away and left - 1 not in fixed and left - 2 in order
                if gives_way(left) and free:
                    names |= {left: "load", left - 1: "recovery"}
                break
    out = [(left, names[left], phase) for left, _, phase in was]
    if not away:
        return out, tests
    moved = []
    for test in tests:
        if test in order and (names[test] != "recovery" or test in away):
            later = (n for n in order if n < test and names[n] == "recovery" and n not in away)
            test = next((n for n in later if n not in tests and n not in moved), test)
        moved.append(test)
    return out, moved


def week(who: Who | None, left: int) -> Week:
    """What the races, events and moments mean for the week ``left`` weeks before the goal's."""
    if who is None:
        return template_races.NONE
    near, found = template_races.week(who.races, left), who.events
    if found == NONE:
        return near
    days = {-WEEK * left + n: name for n, name in enumerate(DAYS)}

    def named(those: Iterable[int]) -> frozenset[str]:
        return frozenset(days[n] for n in those if n in days)

    def around(those: Iterable[int], room: int) -> frozenset[str]:
        return named(n + k for n in those for k in range(-room, room + 1))

    away, calm = named(found.off), around(found.heavy, found.room - 1)
    return replace(
        near,
        away=away,
        calm=near.calm | calm,
        quiet=named(found.quiet),
        no_strength=near.no_strength | away | around(found.heavy, 1),
        moments=tuple(m for m in found.moments if m.day in days),
        lent=dict(found.lent).get(left, 0.0),
        calm_for="event" if calm or named(found.quiet) else near.calm_for,
    )


def heavy_days(who: Who | None, weeks: int) -> set[int]:
    """The hard days of a season of so many weeks that are no session of the template (its first
    Monday 0): the races, the hard events and the hard moments."""
    if who is None:
        return set()
    own = {day for n in who.events.heavy if (day := n + WEEK * (weeks - 1)) >= 0}
    return own | template_races.heavy_days(who.races, weeks)


def rows(near: Week, load: float) -> list[dict[str, Any]]:
    """The moments of a week as its sessions, with what each holds: its minutes, as easy ones
    (``load`` an hour), since what it holds more is not known."""
    zero = ("work", "strides", "metres", "threshold", "race", "above", "pace")
    out = []
    for m in near.moments:
        if not m.sport:
            continue
        minutes = m.minutes if m.counts else 0.0
        held = {"minutes": minutes, "load": minutes / 60 * load, **dict.fromkeys(zero, 0.0)}
        row = {"day": DAYS[m.day % WEEK], "role": FIXED, "rank": 0, "template": FIXED}
        out.append({**row, "params": {}, "sport": m.sport, "did": held, "planned": held})
    return out
