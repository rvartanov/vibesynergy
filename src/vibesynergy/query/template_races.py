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

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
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
AS_KEY = "as_key"  # with one of those: a hard moment is the key session of the week
NAMED = ("key", "long", "test", "brick", "css")  # the sessions that never go without a word


@dataclass(frozen=True)
class Race:
    """A race next to the goal race, with what the season method says of its priority."""

    day: int  # from the Monday of the goal's week; negative before it
    priority: str
    sports: tuple[str, ...] = ()
    minutes: float = 0.0
    before: int = 0  # easy days before it
    after: int = 0  # days after it without hard work
    easy: tuple[int, int] = (0, 0)  # the days before and after it without any long session
    hours: float = 1.0  # the share of its week's hours that stays
    own: float = 0.0  # its own minutes that count in its week
    own_most: float = 1.0  # and the most of the week they may take
    long: float = 1.0  # the share of a long session in its week that stays
    keys: int | None = None  # at most so many key sessions per sport in its week
    heavy: int = 0  # days before it without heavy strength
    strength: bool = True  # strength in the days after it
    lighter: float | None = None  # the week after it is a recovery week, its long one at most this
    test_days: int = 0  # days on either side of it without a test
    easy_weeks: int = 1  # with ``lighter``: how many weeks after it are recovery weeks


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
    eve: frozenset[str] = frozenset()  # the day before a B race: a short easy one at most
    eased: frozenset[str] = frozenset()  # the easy days of a race: no long session, however easy
    eased_swim: frozenset[str] = frozenset()  # and those of a race with swimming: no long swim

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

    def raced(self, sport: str) -> float:
        """The minutes of ``sport`` in races that are a training of this week."""
        return sum(r.own for r in self.races if sport in r.sports)

    def ran(self, sport: str) -> float:
        """The whole minutes of this week's races in ``sport`` alone."""
        return sum(r.minutes for r in self.races if r.sports == (sport,))

    @property
    def _most(self) -> float:
        return min((r.own_most for r in self.races if r.own), default=1.0)

    def long(self, sport: str, minutes: float, moments: bool = True) -> float:
        """What is left of a long session: nothing when a race or a moment of its sport is as
        long. ``moments``: whether a moment can be the long session."""
        if any(r.sports == (sport,) and r.minutes >= minutes for r in self.races):
            return 0.0
        if moments and any(m.sport == sport and m.minutes >= minutes for m in self.moments):
            return 0.0
        return minutes * min((r.long for r in self.races), default=1.0)

    def takes_key(self, sport: str) -> bool:
        """Whether a race or a hard moment is this week's key session of ``sport``."""
        return self.hard_moment(sport) or self.raced_key(sport)

    def hard_moment(self, sport: str) -> bool:
        return any(m.sport == sport and m.load == "hard" for m in self.moments)

    def raced_key(self, sport: str) -> bool:
        return any(r.priority == "C" and sport in r.sports for r in self.races)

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
        if r.get("priority") == "A":
            if behind := _behind(kb, r, monday, lacking):
                out.append(behind)
            continue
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
                easy=(before, after),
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


def _behind(kb: dict[str, Any], r: dict[str, Any], monday: date, lacking: set[str]) -> Race | None:
    """An A race just before the season: its recovery weeks (``[races.A] recovery_weeks``) come
    first, with easy training only, as in the week calculation."""
    from vibesynergy.query import season_method

    weeks = season_method.number(kb, "races", "A", "recovery_weeks")
    if weeks is None:
        lacking.add("races.A.recovery_weeks")
    if not weeks:
        return None
    return Race(
        day=(r["date"] - monday).days,
        priority="A",
        after=WEEK * (int(weeks) + 1) - 1 - r["date"].weekday(),
        strength=False,
        # Its first long session is no longer than after a B race.
        lighter=season_method.number(kb, "races", "B", "recovery_week_long_share") or 1.0,
        easy_weeks=int(weeks),
    )


def week(found: Sequence[Race], left: int) -> Week:
    """What the races mean for the week ``left`` weeks before that of the goal."""
    if not found:
        return NONE
    days = {-WEEK * left + n: name for n, name in enumerate(DAYS)}

    def named(near: Any) -> frozenset[str]:
        return frozenset(name for n, name in days.items() if any(near(r, n - r.day) for r in found))

    here = tuple(r for r in found if r.day in days)
    last = [r for r in found if r.lighter is not None and -left in _easy_weeks(r)]

    def eased(r: Race, n: int) -> bool:
        return n != 0 and -r.easy[0] <= n <= r.easy[1]

    return Week(
        shut=named(lambda r, n: n == 0),
        calm=named(lambda r, n: n and -r.before <= n <= r.after),
        eased=named(eased),
        eased_swim=named(lambda r, n: "swim" in r.sports and eased(r, n)),
        # No strength on the easy days before a race, and none while recovering from it.
        no_strength=named(lambda r, n: -r.before <= n <= (0 if r.strength else r.after)),
        no_heavy=named(lambda r, n: -r.heavy <= n <= 0),
        no_test=named(lambda r, n: abs(n) <= r.test_days),
        races=here,
        after_long=min((r.lighter for r in last if r.lighter is not None), default=None),
        eve=named(lambda r, n: n == -1 and r.priority == "B"),
    )


def _easy_weeks(race: Race) -> range:
    """The recovery weeks after a long race, counted from the week of the goal."""
    return range(race.day // WEEK + 1, race.day // WEEK + 1 + race.easy_weeks)


def eased(race: Race) -> tuple[int, ...]:
    """Those weeks in weeks to the goal; none for a race that is not that long."""
    return () if race.lighter is None else tuple(-n for n in _easy_weeks(race))


def rhythm(
    kinds: list[tuple[int, str, str]], found: Sequence[Race], every: int
) -> list[tuple[int, str, str]]:
    """The weeks of a season with the one after a long race as a recovery week. The rhythm
    starts again there, in the phases that have one."""
    out = list(kinds)
    for r in found:
        after = eased(r)
        easy = [n for n, (left, kind, _) in enumerate(out) if left in after and kind == "load"]
        if not easy:
            continue
        for n in easy:
            out[n] = (out[n][0], "recovery", out[n][2])
        at, since = easy[-1], 0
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


def name_missing(
    plain: Sequence[dict[str, Any]],
    weeks: Sequence[dict[str, Any]],
    near: Callable[[int], Week],
    sport: str = "",
) -> None:
    """Names (``GAVE``) in every week to come what the season without the races has there and
    this one has not: each key, long, test and brick session, as long as it was. ``plain``:
    the weeks of that season; ``sport``: that of sessions which do not say theirs. So no session
    is ever gone without a word, whatever took it.

    A long race starts the rhythm of the recovery weeks again: of the weeks that became a load
    or a recovery week by that, only what the season lacks in all is missing."""
    later = Counter[tuple[str, str]]()  # what such weeks have more
    whys, why, moved = [], "recovery", False
    for was, now in zip(plain, weeks, strict=True):
        here = near(now["to_race"])
        easy = here.after_long is not None  # the recovery week of the race itself
        moved = moved or (was["kind"] != now["kind"] and not easy)
        if here.gives:
            why = here.why
        elif easy or why != "off":  # after days away the season builds up again: that is why, too
            why = "recovery" if easy or not moved else "rhythm"
        whys.append(why)
    for was, now, why in reversed(list(zip(plain, weeks, whys, strict=True))):
        if now["past"]:
            continue
        here = near(now["to_race"])
        # What a limit takes out is named by the limit.
        held = [*now["sessions"], *(s for s in now["off"] if s["day"] not in here.away)]
        gone, rest = _unmatched(was["sessions"], held)
        if was["kind"] != now["kind"]:
            kept = []
            for s in gone:
                if s["role"] != "test" and later[_kind(s)]:
                    later[_kind(s)] -= 1
                else:
                    kept.append(s)
            gone = kept
            later.update(_kind(s) for s in rest)
        now[GAVE] = [_named(s, here, sport, why) for s in gone]


def gone(was: list[Any], now: list[Any], near: Week) -> list[dict[str, Any]]:
    """The key, long, test and brick sessions of the running week (``was``) that it no longer
    has (``now``), each with why, when a race or days away in it are the reason."""
    if not (near.races or near.away):
        return []
    return [_named(s, near, "", near.why) for s in _unmatched(was, now)[0]]


def _kind(s: dict[str, Any]) -> tuple[str, str]:
    return s["role"], s.get("sport") or ""


def _unmatched(was: list[Any], held: list[Any]) -> tuple[list[Any], list[Any]]:
    """The sessions of ``was`` without one of their role and sport in ``held``, and those of
    ``held`` that ``was`` has not; of two key sessions the one with the same rank fits."""
    gone = [s for s in was if s["role"] in NAMED]
    rest = [s for s in held if s["role"] in NAMED]
    for same in (lambda a, b: _kind(a) == _kind(b) and a["rank"] == b["rank"], None):
        for s in list(gone):
            fits = same or (lambda a, b: _kind(a) == _kind(b))
            found = next((x for x in rest if fits(s, x)), None)
            if found is not None:
                gone.remove(s)
                rest.remove(found)
    return gone, rest


def _named(s: dict[str, Any], near: Week, sport: str, why: str) -> dict[str, Any]:
    row, minutes = {**s, WHY: why}, s["params"].get("minutes")
    sport = s.get("sport") or sport
    if s["day"] in near.away:
        row[WHY] = "off"
    elif s["role"] == "long" and minutes and not near.long(sport, minutes):
        raced = any(r.sports == (sport,) and r.minutes >= minutes for r in near.races)
        row |= {AS_LONG: True, WHY: "race" if raced else "fixed"}
    elif s["role"] in ("key", "css") and why == "fixed" and near.hard_moment(sport):
        row[AS_KEY] = True
    return row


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
