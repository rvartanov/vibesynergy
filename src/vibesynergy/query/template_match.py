"""Which training that was done was which session of the plan (``template_season``).

The sessions of one sport in one week and what was done that week are laid side by side at
once. A session goes with what fits it best in length, in recorded hard minutes and in day.
What was done of the same sport on one day, one after the other, may together be one session:
a warm-up, the blocks and a cool-down recorded apart. So a key session and an easy run that
changed places are both done, and an easy run in the morning is not the key session of that
evening. When the recordings do not tell sessions apart, the day and the length do.

The numbers here only weigh one match against another; they are no coaching values.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import date
from typing import Any, NamedTuple

MOVED, DAY = 0.1, 0.05  # another day weighs as much as so much of the length, and each day more
HARD = 0.5  # all of the hard work missing weighs as much as half of the length
EXTRA = 0.15  # something done besides the plan, or it would never stand alone
MISSED = 2.0  # more than the worst match: what was done is first of all the plan
MATTERS = 0.05  # when it is all the same, rather an easy session missed than this one
SMOOTH_S = 60.0  # power jumps from second to second and stops downhill: averaged over this
# Every session more doubles the sets of sessions to weigh. Up to this many sets after each part
# all are kept, so the answer is the best there is (ten sessions of one sport in a week); above
# it the most promising ones.
SETS = 1024


_Step = tuple[float, tuple[int | None, range, int] | None]


class Hard(NamedTuple):
    """The minutes above easy in a recording: those it shows, those there can have been (heart
    rate lags) and those of which nothing is known."""

    shown: float = 0.0
    likely: float = 0.0
    unknown: float = 0.0

    @property
    def most(self) -> float:
        return self.likely + self.unknown

    def __add__(self, other: Hard) -> Hard:  # pyright: ignore[reportIncompatibleMethodOverride]
        return Hard(*(a + b for a, b in zip(self, other, strict=True)))


class Planned(NamedTuple):
    """A session of the plan: its day, its minutes, those above easy, and if it matters most."""

    day: date
    minutes: float
    work: float
    matters: bool


def smoothed(values: Sequence[float | None], spans: Sequence[float]) -> list[float | None]:
    """The mean of the last ``SMOOTH_S`` seconds at every sample; None where nothing was
    recorded, and nothing is carried over such a hole."""
    out: list[float | None] = []
    window: deque[tuple[float, float]] = deque()
    total = held = 0.0
    for value, seconds in zip(values, spans, strict=True):
        if value is None:
            window.clear()
            total = held = 0.0
            out.append(None)
            continue
        window.append((value, seconds))
        total, held = total + value * seconds, held + seconds
        while len(window) > 1 and held - window[0][1] >= SMOOTH_S:
            old, gone = window.popleft()
            total, held = total - old * gone, held - gone
        out.append(total / held if held > 0 else value)
    return out


def _cost(plan: Planned, day: date, minutes: float, hard: Hard) -> float:
    longest = max(plan.minutes, minutes) or 1.0
    out = abs(plan.minutes - minutes) / longest
    if apart := abs((plan.day - day).days):
        out += MOVED + DAY * apart
    if plan.work > hard.most:
        out += HARD * (plan.work - hard.most) / plan.work
    elif hard.shown > plan.work:
        out += HARD * (hard.shown - plan.work) / longest
    return out


def _promising(sets: dict[int, _Step], sessions: int, parts: int) -> list[tuple[int, _Step]]:
    """The sets of matched sessions to go on from: all of them, or the ``SETS`` that can still
    end best. A session for which no part is left will be missed, whatever follows."""
    found = list(sets.items())
    if len(found) <= SETS:
        return found

    def least(item: tuple[int, _Step]) -> tuple[float, int]:
        matched, (cost, _) = item
        lost = max(sessions - matched.bit_count() - parts, 0)
        return cost + MISSED * lost, matched

    return sorted(found, key=least)[:SETS]


def _goes_on(before: tuple[Any, ...], part: tuple[Any, ...], follows: float) -> bool:
    """Whether ``part`` is the same training as the recording ``before`` it: it began soon
    after that one ended, as after a pause within one workout. Without times nobody knows."""
    if len(before) < 4 or len(part) < 4 or before[3] is None or part[2] is None:
        return False
    return part[2] - before[3] <= follows


def match(
    plans: Sequence[Planned],
    done: Sequence[tuple[Any, ...]],
    hard: Callable[[int, int], Hard],
    follows: float = 0.0,
) -> Iterator[tuple[int | None, range]]:
    """Every part of ``done`` (day and minutes, and when it began and ended, in the order it
    was done) with the session it was, or None for what was done besides. ``hard(session,
    part)``: what a recording shows, measured as that session asks. The best of all matches
    together. Recordings count together as one session only when each began within
    ``follows`` seconds of the end of the one before, a watch that was stopped and started
    again; two trainings hours apart on one day are two, and so are parts without times."""
    # Per set of sessions already matched: the cost so far, and the last match with where it
    # came from.
    table: list[dict[int, _Step]] = [{} for _ in range(len(done) + 1)]
    table[0][0] = (0.0, None)

    def keep(at: int, matched: int, cost: float, came: tuple[int | None, range, int]) -> None:
        if matched not in table[at] or cost < table[at][matched][0] - 1e-9:
            table[at][matched] = (cost, came)

    for i, (day, *_) in enumerate(done):
        costs: list[tuple[int, int, float]] = []
        minutes, held = 0.0, [Hard()] * len(plans)
        for j in range(i, len(done)):
            if done[j][0] != day or (j > i and not _goes_on(done[j - 1], done[j], follows)):
                break
            minutes += done[j][1]
            for n, plan in enumerate(plans):
                held[n] = held[n] + hard(n, j)
                costs.append((n, j + 1, _cost(plan, day, minutes, held[n])))
        for matched, (cost, _came) in _promising(table[i], len(plans), len(done) - i):
            keep(i + 1, matched, cost + EXTRA, (None, range(i, i + 1), matched))
            for n, end, more in costs:
                if not matched & 1 << n:
                    keep(end, matched | 1 << n, cost + more, (n, range(i, end), matched))

    def whole(matched: int) -> float:
        lost: Iterable[Planned] = (p for n, p in enumerate(plans) if not matched & 1 << n)
        return table[-1][matched][0] + sum(MISSED + MATTERS * p.matters for p in lost)

    at, matched = len(done), min(table[-1], key=whole)
    out = []
    while (came := table[at][matched][1]) is not None:
        n, parts, matched = came
        out.append((n, parts))
        at = parts.start
    yield from reversed(out)
