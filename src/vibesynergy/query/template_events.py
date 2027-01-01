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

from collections.abc import Iterable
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
