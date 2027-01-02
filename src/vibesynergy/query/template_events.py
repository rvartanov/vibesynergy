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
from itertools import pairwise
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
    # The holidays the athlete planned among the days off: the first day, and the day after it.
    holidays: tuple[tuple[str, str], ...] = ()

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

    A week off is a rest itself, so the recovery weeks before and after it are laid again
    (:func:`_laid`): never right beside it, never with more load weeks in a row than the method
    has, and as near to the method's own places as that leaves. The weeks behind stay what they
    were, and when that is not what the method has, the weeks to come are laid after them. The test
    of a recovery week that moved goes along, or to the next one."""
    most, behind = m["recovery_every"] - 1, dict(who.events.behind)
    was = template_races.rhythm(kinds, who.races, most + 1)
    usual = {left: kind for left, kind, _ in was}
    order = [left for left, kind, _ in was if kind in ("load", "recovery")]
    own = {n: behind[n] for n in order if n in behind}
    names = usual | {n: "recovery" if rest else "load" for n, rest in own.items()}
    eased = {left for r in who.races for left in template_races.eased(r)} & {*order}
    away = rests(who) & {*order}
    other = {n for n, rest in own.items() if rest != (usual[n] == "recovery")}
    if not away and not other:
        return [(left, names[left], phase) for left, _, phase in was], tests
    edges = sorted({*away, *eased}, reverse=True)
    for start, end in pairwise([order[0] + 1, *edges, order[-1] - 1]):
        stretch = list(range(start - 1, end, -1))
        if stretch and ({start, end} & away or other & {*stretch}):
            first, last = start not in edges, end not in edges
            places = _laid(stretch, usual, own, most, first, last)
            names |= {n: "recovery" if n in places else "load" for n in stretch}
    # As many load weeks to grow in as without the week off, where the method has them.
    spare = [*usual.values()].count("load") - sum(
        names[n] == "load" for n in order if n not in away
    )
    spare -= sum(not own.get(n, True) for n in away)
    for n in sorted(away - {*own}, key=lambda n: (usual[n] != "load", -n)):
        # The second week off in three weeks is no rest the season counted on.
        names[n] = "load" if spare > 0 or n + 2 in away else "recovery"
        spare -= 1
    out = [(left, names[left], phase) for left, _, phase in was]
    moved = []
    for test in tests:
        if test in order and (names[test] != "recovery" or test in away):
            later = (n for n in order if n < test and names[n] == "recovery" and n not in away)
            test = next((n for n in later if n not in tests and n not in moved), test)
        moved.append(test)
    return out, moved


def _laid(
    weeks: list[int],
    usual: dict[int, str],
    own: dict[int, bool],
    most: int,
    opens: bool,
    peaks: bool,
) -> frozenset[int]:
    """The recovery weeks of ``weeks``, which lie between two rests: the cheapest way to lay
    them. ``own``: what the weeks behind were; ``most``: the load weeks in a row. ``opens``: they
    are the first of the season; ``peaks``: the peak comes after them. Dearest is what may not
    be, then a load week less, then a recovery week soon after another rest, then one away from
    the place the method gives it, the more so near the race."""
    count, rest = len(weeks), {n for n, w in enumerate(weeks) if own.get(w)}
    # After three load weeks the method's own recovery week right before the peak stays there;
    # with two in a row the weeks left are worth more.
    kept = most > 2 and peaks and usual[weeks[-1]] == "recovery"
    near = min((w for w in weeks if usual[w] == "recovery"), default=None)
    best: dict[int, tuple[int, tuple[int, ...]]] = {}

    def run(start: int, end: int) -> int:
        """What the load weeks from ``start`` up to ``end`` cost."""
        size, first, last = end - start, start == 0, end == count
        cost = 1000 * max(size - most, 0)
        if not size and not (kept and last and not first):
            cost += 500  # two rests in a row, a season that opens or a peak that follows on one
        if first and not opens and not last:
            cost += 4 * max(most - size, 0) ** 2
        elif size == 1 and not first and not last:
            cost += 10
        return cost

    for start in range(count, -1, -1):
        found = []
        for at in range(start, count):
            if own.get(weeks[at], True) and not any(start <= n < at for n in rest):
                week = weeks[at]
                moved = 0 if usual[week] == "recovery" else 5 if near and week <= near + 1 else 3
                cost, places = best[at + 1]
                found.append((run(start, at) + 20 + moved + cost, (week, *places)))
        if not any(n >= start for n in rest):
            found.append((run(start, count), ()))
        best[start] = min(found)
    return frozenset(best[0][1])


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
