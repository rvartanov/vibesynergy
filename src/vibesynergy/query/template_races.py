"""Other races in the season of a plan template (docs/design/plan-templates.md, "Other races").

A race before the goal race takes its place in the season: a B race with an easier week before
it and recovery after it, a C race as a training in place of a key session. What a race asks
comes from the season method (``[races.B]`` and ``[races.C]``), by the functions of the week
calculation (``plan_builder``), so a race does the same to a plan whatever built it.

:func:`races` reads them once; :func:`week` says what they mean for one week of a season. The
assemblers (``plan_templates``, ``triathlon_templates``) lay the week out with that, and
:func:`faults` checks what came out. A day is counted from the Monday of the goal's week.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEK = len(DAYS)
#: The sports of a race with more than one.
SPORTS = {"triathlon": ("swim", "ride", "run"), "duathlon": ("run", "ride")}
PRIORITIES = ("B", "C")
GAVE = "gave"  # in a week: its sessions that made way for a race, an event or a moment
WHY = "why"  # with one of those: for what
AS_LONG = "as_long"  # with one of those: the race is the long session of the week


@dataclass(frozen=True)
class Race:
    """A race next to the goal race, with what the season method says of its priority."""

    day: int  # from the Monday of the goal's week; negative before it
    priority: str
    sports: tuple[str, ...] = ()
    minutes: float = 0.0
    before: int = 0  # easy days before it
    after: int = 0  # days after it without hard work
    hours: float = 1.0  # the share of its week's hours that stays
    own: float = 0.0  # its own minutes that count in its week
    own_most: float = 1.0  # and the most of the week they may take
    long: float = 1.0  # the share of a long session in its week that stays
    keys: int | None = None  # at most so many key sessions per sport in its week
    heavy: int = 0  # days before it without heavy strength
    strength: bool = True  # strength in the days after it
    lighter: float | None = None  # the week after it is a recovery week, its long one at most this
    test_days: int = 0  # days on either side of it without a test


@dataclass(frozen=True)
class Moment:
    """A fixed moment of the athlete on one day (``template_events``)."""

    day: int  # from the Monday of the goal's week
    sport: str  # of the plan, or "" for another training
    minutes: float
    load: str = "moderate"
    stays: bool = False  # a key or long session of its sport may stay on its day
    alone: bool = False  # and never does: the method has no two sessions on one day
    counts: bool = True  # whether its minutes count toward those of the week
    kind: str = ""  # what it counts as besides a sport: strength, mobility or core
    long: bool = False  # as long as a long day of its sport

    @property
    def heavy(self) -> bool:
        """Whether it asks the room of a hard day around it."""
        return self.long or self.load == "hard"


@dataclass(frozen=True)
class Week:
    """What the races mean for one week, and the events and fixed moments."""

    shut: frozenset[str] = frozenset()  # a race day: no training
    calm: frozenset[str] = frozenset()  # no hard work and no long session
    no_strength: frozenset[str] = frozenset()
    no_heavy: frozenset[str] = frozenset()
    no_test: frozenset[str] = frozenset()
    races: tuple[Race, ...] = ()  # in this week
    after_long: float | None = None  # the week after a long race: its long session at most this
    away: frozenset[str] = frozenset()  # an event: no training, and it is missed
    quiet: frozenset[str] = frozenset()  # no key session or test, right after an event
    moments: tuple[Moment, ...] = ()  # in this week
    lent: float = 0.0  # the minutes its easy training lends to a race block
    calm_for: str = "recovery"  # what the calm days of a week without a race are for

    @property
    def closed(self) -> frozenset[str]:
        """The days without a key session or a test."""
        return self.no_long | self.quiet

    @property
    def no_long(self) -> frozenset[str]:
        return self.shut | self.calm | self.away

    @property
    def gives(self) -> bool:
        """Whether a session of this week can have to make way."""
        return bool(self.races or self.away or self.quiet or self.moments or self.calm)

    def busy(self, sport: str) -> frozenset[str]:
        """The days a moment of ``sport`` has, where a key or long session of it is only when
        no other day has room."""
        found = [m for m in self.moments if m.sport == sport and (m.alone or not m.stays)]
        return frozenset(DAYS[m.day % WEEK] for m in found)

    def alone(self, sport: str) -> frozenset[str]:
        """The days a moment of ``sport`` has for itself."""
        found = [m for m in self.moments if m.sport == sport and m.alone]
        return frozenset(DAYS[m.day % WEEK] for m in found)

    @property
    def why(self) -> str:
        """What a session of this week makes way for, when nothing else says so."""
        if self.races:
            return "race"
        return "off" if self.away else "fixed" if self.moments else self.calm_for

    def counts_as(self, kind: str) -> list[Moment]:
        return [m for m in self.moments if m.kind == kind]

    @property
    def stays(self) -> bool:
        """The week of a B race loses volume: nothing moves to another day for it."""
        return any(r.priority == "B" for r in self.races)

    def minutes(self, wanted: float) -> float:
        """What is left of a week of ``wanted`` minutes for the training."""
        for r in self.races:
            wanted *= r.hours
        return max(wanted - min(self._own, wanted * self._most) - self.lent, 0.0)

    def beside(self, minutes: float) -> float:
        """The races' own minutes that count in a week with so many minutes of training."""
        most = self._most
        return self._own if most >= 1 else min(self._own, minutes * most / (1 - most))

    @property
    def _own(self) -> float:
        return sum(r.own for r in self.races)

    @property
    def _most(self) -> float:
        return min((r.own_most for r in self.races if r.own), default=1.0)

    def long(self, sport: str, minutes: float) -> float:
        """What is left of a long session: nothing when a race or a moment of its sport is as
        long."""
        if any(r.sports == (sport,) and r.minutes >= minutes for r in self.races):
            return 0.0
        if any(m.sport == sport and m.minutes >= minutes for m in self.moments):
            return 0.0
        return minutes * min((r.long for r in self.races), default=1.0)

    def takes_key(self, sport: str) -> bool:
        """Whether a race or a hard moment is this week's key session of ``sport``."""
        hard = any(m.sport == sport and m.load == "hard" for m in self.moments)
        return hard or any(r.priority == "C" and sport in r.sports for r in self.races)

    @property
    def trained(self) -> bool:
        """Whether a race or a moment is hard work like a key session in this week."""
        hard = any(m.sport and m.load == "hard" for m in self.moments)
        return hard or any(r.priority == "C" and r.sports for r in self.races)

    def held(self, sport: str) -> int:
        """How many races of this week hold ``sport``."""
        return sum(sport in r.sports for r in self.races)


NONE = Week()


def races(
    kb: dict[str, Any], found: Iterable[dict[str, Any]], goal: date, room: int, lacking: set[str]
) -> tuple[Race, ...]:
    """``found`` (calendar rows) as the season takes them, in order. ``room``: the days
    between two hard days. A value the season method lacks is named in ``lacking`` and then asks
    nothing, as in the week calculation."""
    from vibesynergy.query import plan_builder as pb
    from vibesynergy.query import race_blocks, season_method

    monday = goal - timedelta(days=goal.weekday())
    out = []
    for r in sorted(found, key=lambda r: r["date"]):
        priority = r.get("priority") if r.get("priority") in PRIORITIES else "C"
        r = {**r, "priority": priority}

        def value(key: str, default: Any, priority: str = str(priority)) -> Any:
            held = season_method.number(kb, "races", priority, key)
            if held is None:
                lacking.add(f"races.{priority}.{key}")
            return default if held is None else held

        minutes = pb.race_minutes(r, kb) or 0.0
        if not minutes:
            lacking.add("race_length.minutes_per_km")
        sport = race_blocks.sport_of(r)
        before, after = pb._easy_window(kb, str(priority))  # pyright: ignore[reportPrivateUsage]
        over = value("recovery_week_over_minutes", None)
        b = priority == "B"
        out.append(
            Race(
                day=(r["date"] - monday).days,
                priority=str(priority),
                sports=(sport,) if sport else SPORTS.get(str(r.get("sport") or "").lower(), ()),
                minutes=minutes,
                # Never two hard days next to each other: a race is one.
                before=max(before, room - 1),
                after=max(after, room - 1, pb.recovery_days(r, kb, lacking) or 0),
                hours=value("week_hours_share", 1.0),
                own=minutes * value("race_load_share", 0.0),
                own_most=season_method.number(kb, "races", str(priority), "race_load_max_share")
                or 1.0,
                long=min(value("long_share", 1.0), 1.0),
                keys=int(value("sharpen_per_sport", 1)) if b else None,
                heavy=int(value("heavy_strength_days", 0)) if b else 0,
                strength=not pb.recovery_strength_off(kb, priority),
                lighter=value("recovery_week_long_share", 1.0)
                if over is not None and minutes > over
                else None,
                test_days=int(season_method.number(kb, "tests", "race_buffer_days") or 0),
            )
        )
    return tuple(out)


def week(found: Sequence[Race], left: int) -> Week:
    """What the races mean for the week ``left`` weeks before that of the goal."""
    if not found:
        return NONE
    days = {-WEEK * left + n: name for n, name in enumerate(DAYS)}

    def named(near: Any) -> frozenset[str]:
        return frozenset(name for n, name in days.items() if any(near(r, n - r.day) for r in found))

    here = tuple(r for r in found if r.day in days)
    last = [r for r in found if r.lighter is not None and r.day + WEEK in days]
    return Week(
        shut=named(lambda r, n: n == 0),
        calm=named(lambda r, n: n and -r.before <= n <= r.after),
        # No strength on the easy days before a race, and none while recovering from it.
        no_strength=named(lambda r, n: -r.before <= n <= (0 if r.strength else r.after)),
        no_heavy=named(lambda r, n: -r.heavy <= n <= 0),
        no_test=named(lambda r, n: abs(n) <= r.test_days),
        races=here,
        after_long=min((r.lighter for r in last if r.lighter is not None), default=None),
    )


def rhythm(
    kinds: list[tuple[int, str, str]], found: Sequence[Race], every: int
) -> list[tuple[int, str, str]]:
    """The weeks of a season with the one after a long race as a recovery week. The rhythm
    starts again there, in the phases that have one."""
    out = list(kinds)
    for r in found:
        if r.lighter is None:
            continue
        after = -(r.day // WEEK) - 1  # weeks before the goal
        at = next((n for n, (left, _, _) in enumerate(out) if left == after), None)
        if at is None or at == 0 or out[at][1] != "load":
            continue
        out[at] = (after, "recovery", out[at][2])
        since = 0
        for n in range(at + 1, len(out)):
            left, kind, phase = out[n]
            if kind not in ("load", "recovery"):
                break
            since = 0 if since >= every - 1 else since + 1
            out[n] = (left, "load" if since else "recovery", phase)
    return out


def strength(near: Week, method: Any, day: str, ident: str) -> str | None:
    """The strength of a day near a race: as it is, its lighter form, or none."""
    if day in near.no_strength:
        return None
    values = method.values(ident) or {}
    if day in near.no_heavy and values.get("load") == "hard":
        easier = values.get("easier")
        return str(easier) if easier and method.has(easier) else None
    return ident


def heavy_days(found: Sequence[Race], weeks: int) -> set[int]:
    """The race days as days of a season of so many weeks, its first Monday 0."""
    return {day for r in found if (day := r.day + WEEK * (weeks - 1)) >= 0}


def faults(near: Week, sizes: Iterable[tuple[dict[str, Any], dict[str, float], bool]]) -> list[str]:
    """What may not be in a week with or next to a race. ``sizes``: each session with what it
    holds, and whether it is a long day."""
    out = []
    for s, x, long in sizes:
        name = f"a {s['role']} on {s['day']}"
        if s["role"] == "fixed":
            continue  # the athlete's own
        if s["day"] in near.shut:
            out.append(f"{name}, a race day")
        elif s["day"] in near.away:
            out.append(f"{name}, a day away")
        elif s["day"] in near.quiet and s["role"] in ("key", "test"):
            out.append(f"{name}, right after an event")
        elif s["role"] == "strength":
            if s["day"] in near.no_strength:
                out.append(f"{name}, too near a race or a hard day")
        elif (
            s["day"] in near.calm and (long or x.get("work") or s["role"] in ("key", "test"))
        ) or (s["role"] == "test" and s["day"] in near.no_test):
            out.append(f"{name}, too near a race or a hard day")
    return out
