"""Day preferences in the plan builder (#270, trimmed in #335).

The athlete's own choices of when he trains, all optional (empty: the method decides):

- the swim days (also the days the pool is open);
- per sport with a long session the days it goes on: the long run and the long ride (the
  brick follows the long ride: it moves with its ride, unless a fixed moment says otherwise);
- at most so many sessions a day (the builder's own sessions: an easy or optional fixed
  moment takes no slot, #290 F29).

Rest days, strength days and fixed moments are settings of their own. Every day preference
is several weekdays or none. A preference is soft: the builder follows it when the method's
spacing and hard-day rules, the rest days, the fixed moments and the races allow; otherwise
it takes the nearest day that fits and says so (``notes``: the preview and the revision
entry). A fixed moment wins over a preference. Nothing here is a coaching value: the days
are the athlete's.

Since #335 the other choices of #270 and #290 (ride and run days, key-session days, brick,
test and open-water days, days that stay easy and every time of day) are no longer used: the
method and the builder decide, and the AI coach moves a single session. Stored values of
them still read (``validate``) so nothing is lost on its own, but the builder ignores them
(``active``) and the builder page and the preview name them (``unused``); the next save of
the builder form leaves them out.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

SPORTS = ("run", "ride", "swim")
DAY_KEYS = ("swim_days", "long_run_days", "long_ride_days")
# Choices no longer used since #335: still read from stored settings (and refused when an
# AI client sets one), ignored by the builder, named once and removed on the next save.
UNUSED_DAY_KEYS = (
    "run_days",
    "ride_days",
    "brick_days",
    "key_run_days",
    "key_ride_days",
    "key_swim_days",
    "test_days",
    "open_water_days",
    "easy_days",
    "hard_days",  # the general hard days of before #290 F19
)
UNUSED_TIME_KEYS = (
    "key_time",
    "long_time",
    "easy_time",
    "swim_time",
    "run_time",
    "ride_time",
    "strength_time",
)
UNUSED = (*UNUSED_DAY_KEYS, *UNUSED_TIME_KEYS)
# The "longest session" of before #290 F19: still read, and moved to the long-session days
# by ``migrate``; the form no longer has it.
LEGACY = ("longest",)
TIMES = ("morning", "afternoon", "evening")
LONGEST = ("weekend", "weekday")  # the legacy ``longest``
MAX_PER_DAY = (1, 4)
WEEKEND = (5, 6)
_LIGHT = ("mobility", "core")
_ORDER = {"test": 0, "key1": 1, "key2": 2, "key3": 3, "brick": 4, "long": 5}
_EASY_ROLES = ("easy", "recovery", "steady")


def validate(item: Any) -> dict[str, Any]:
    """The preferences, checked. An empty list (or null) is "no preference" and is not
    stored; unknown keys or values are refused."""
    if not isinstance(item, dict):
        raise ValueError("plan_builder.preferences: an object")
    out: dict[str, Any] = {}
    for key, value in item.items():
        if key in DAY_KEYS or key in UNUSED_DAY_KEYS:
            if value is None:
                continue
            if not isinstance(value, list) or any(
                isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in value
            ):
                raise ValueError(
                    f"plan_builder.preferences.{key}: weekdays 0 (Monday) to 6 (Sunday)"
                )
            if value:
                out[key] = sorted(set(value))
        elif key in UNUSED_TIME_KEYS:
            if value is None:
                continue
            values = [value] if isinstance(value, str) else value
            if not isinstance(values, list) or any(v not in TIMES for v in values):
                raise ValueError(
                    f"plan_builder.preferences.{key}: one or more of {', '.join(TIMES)}"
                )
            kept = list(dict.fromkeys(values))
            if kept:
                out[key] = kept
        elif key == "max_per_day":
            if value is None:
                continue
            low, high = MAX_PER_DAY
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"plan_builder.preferences.max_per_day: {low} to {high}")
            out[key] = value
        elif key == "longest":
            if value in (None, ""):
                continue
            if value not in LONGEST:
                raise ValueError(f"plan_builder.preferences.longest: one of {', '.join(LONGEST)}")
            out[key] = value
        else:
            raise ValueError(f"plan_builder.preferences: unknown setting {key!r}")
    return out


def stored(current: dict[str, Any]) -> dict[str, Any]:
    """The preferences the builder uses: the stored ones that still read (checked when
    saved), the "longest session" of before #290 F19 moved to the long-session days
    (``migrate``), and only the choices still in use (``active``, #335)."""
    return active(_read(current))


def _read(current: dict[str, Any]) -> dict[str, Any]:
    try:
        found = validate(current.get("preferences") or {})
    except ValueError:
        return {}
    return migrate(found, plan_sports(current.get("sport")))


def active(prefs: dict[str, Any]) -> dict[str, Any]:
    """The preferences without the choices no longer used (#335)."""
    return {k: v for k, v in prefs.items() if k not in UNUSED}


def unused(prefs: dict[str, Any] | None) -> list[str]:
    """The stored choices the builder no longer uses (#335), in the order of ``UNUSED``:
    shown on the builder page and in the preview until a save leaves them out."""
    found = prefs or {}
    return [k for k in UNUSED if found.get(k) not in (None, [], "")]


def plan_sports(sport: Any) -> tuple[str, ...]:
    """The endurance sports of a plan's sport (a triathlon has all three; unknown: all)."""
    return (str(sport),) if sport in SPORTS else SPORTS


def migrate(prefs: dict[str, Any], sports: tuple[str, ...] = SPORTS) -> dict[str, Any]:
    """The preferences without the "longest session" of before #290 F19, its wish kept on
    the long-session days: where a sport with a long session (run, ride) has no days for it
    yet, the weekend or the weekdays become its long-session days. Running it again changes
    nothing. (The general "hard days" went to the key-session days until #335; those are no
    longer used, so the hard days stay as they are, unused.)"""
    if not any(k in prefs for k in LEGACY):
        return prefs
    out = {k: v for k, v in prefs.items() if k not in LEGACY}
    longest = prefs.get("longest")
    side = list(WEEKEND) if longest == "weekend" else [0, 1, 2, 3, 4] if longest else []
    for sport in sports:
        if side and sport != "swim" and not out.get(f"long_{sport}_days"):
            out[f"long_{sport}_days"] = list(side)
    return out


def conflicts(
    prefs: dict[str, Any], sports: tuple[str, ...] = SPORTS, rest: list[int] | None = None
) -> list[dict[str, Any]]:
    """Day choices that contradict the rest days (#290 F19, trimmed in #335), as the form
    warns before a build: a long-session day or a swim day that is a rest day. Each
    ``{"kind", "sport", "days"}``; the builder still builds (a preference is soft, the rest
    day wins) and names what it could not keep."""
    out: list[dict[str, Any]] = []
    off = set(rest or [])
    for sport in sports:
        if sport == "swim":
            days, kind = set(prefs.get("swim_days") or []), "swim_rest"
        else:
            days, kind = set(prefs.get(f"long_{sport}_days") or []), "long_rest"
        if days & off:
            out.append({"kind": kind, "sport": sport, "days": sorted(days & off)})
    return out


# Which days a session wants --------------------------------------------------------------------


def _role(s: dict[str, Any]) -> str:
    return str(s.get("role") or "")


def is_key(s: dict[str, Any]) -> bool:
    return _role(s).startswith("key")


def is_endurance(s: dict[str, Any]) -> bool:
    """An endurance session of a sport: easy, long, recovery or steady; not a key session,
    a test, a brick, a hard session or a fixed moment. A day has one of a sport at most
    (#290 F23)."""
    return (
        s["sport"] in SPORTS
        and not s.get("fixed")
        and not is_key(s)
        and _role(s) not in ("test", "brick")
        and s.get("load") != "hard"
    )


def _hard(s: dict[str, Any], strength_counts: bool = False) -> bool:
    """A session that makes a hard day (as ``plan_builder._counts_hard``; a test never)."""
    return (
        s.get("load") == "hard"
        and not s.get("fixed")
        and not s.get("was")
        and _role(s) != "test"
        and (
            s["sport"] not in ("strength", *_LIGHT)
            or (strength_counts and s["sport"] == "strength")
        )
    )


def wanted(s: dict[str, Any], prefs: dict[str, Any]) -> tuple[list[int], str] | None:
    """The weekdays a session wants and the preference that says so, or None: a long run or
    long ride its long-session days, a swim the swim days. A brick has no days of its own:
    it moves with its ride (#335)."""
    sport, role = s["sport"], _role(s)
    if sport not in SPORTS or s.get("fixed"):
        return None
    found: tuple[list[int], str] | None = None
    if role == "long" and prefs.get(f"long_{sport}_days"):
        found = (prefs[f"long_{sport}_days"], f"long_{sport}_days")
    elif sport == "swim" and prefs.get("swim_days"):
        found = (prefs["swim_days"], "swim_days")
    if found is None or not found[0]:
        return None
    return sorted(found[0]), found[1]


# Placing a week --------------------------------------------------------------------------------


@dataclass
class Week:
    """What a week's placement must respect: the rest days, the blocked days (a race, the
    easy days around one, a day not available), the fixed moments that are there that week
    (``(weekday, family or None, load)``), two sessions a day or not, and the method's hard
    days (at most ``limit``, ``gap`` days apart; across sports or per sport)."""

    monday: date
    prefs: dict[str, Any]
    rest: set[int] = field(default_factory=set)
    blocked: set[date] = field(default_factory=set)
    moments: list[tuple[int, str | None, str]] = field(default_factory=list)
    doubles: bool = True
    limit: int | None = None
    gap: int = 0
    across: bool = True
    strength_counts: bool = False
    # A B race's easy days (#290 F30): a session that is not easy stays where it is there
    # (the race window eases it or it goes), so the week's other days do not get fuller.
    keep: set[date] = field(default_factory=set)
    # The recovery after a race (#290 F32): no key, hard session or test there.
    calm: set[date] = field(default_factory=set)

    def day(self, s: dict[str, Any]) -> int:
        return (date.fromisoformat(s["date"]) - self.monday).days

    def iso(self, d: int) -> str:
        return (self.monday + timedelta(days=d)).isoformat()

    def count(self, d: int, out: list[dict[str, Any]], skip: tuple[Any, ...] = ()) -> int:
        """Sessions on weekday ``d`` that take a place of the most a day (#290 F29): the
        week's own, and the fixed moments that are moderate or hard. An easy fixed moment
        takes no place (an optional one is not in ``moments`` at all). A sport moment takes
        the place of a session of its sport (an easy one; any one when the moment is hard),
        so that session no longer counts."""
        mine = [
            o
            for o in out
            if o["date"] == self.iso(d)
            and not any(o is x for x in skip)
            and o["sport"] not in _LIGHT
        ]
        n = len(mine)
        gone: list[dict[str, Any]] = []
        for day, family, load in self.moments:
            if day != d:
                continue
            replaced = next(
                (
                    o
                    for o in mine
                    if family
                    and o["sport"] == family
                    and (load == "hard" or o.get("load") in ("easy", None))
                    and not any(o is g for g in gone)
                ),
                None,
            )
            if replaced is not None:
                gone.append(replaced)
                n -= 1
            if load != "easy":
                n += 1
        return n

    def fit(
        self, s: dict[str, Any], d: int, out: list[dict[str, Any]], skip: tuple[Any, ...] = ()
    ) -> str | None:
        """Why ``s`` cannot go on weekday ``d`` (None: it fits): a rest day, a blocked day, a
        fixed moment of its sport (or a hard one, for a hard session), another session of its
        sport (a test has its day to itself; without doubles one a day; never a second
        endurance session of the sport), the method's hard days
        and spacing (for a hard session), or the most sessions a day."""
        here = self.monday + timedelta(days=d)
        if d in self.rest:
            return "rest"
        if here in self.blocked:
            return "blocked"
        hard = _hard(s, self.strength_counts)
        if here in self.calm and (hard or is_key(s) or _role(s) == "test"):
            return "blocked"
        for day, family, load in self.moments:
            if day == d and (family == s["sport"] or (hard and load == "hard")):
                return "fixed"
        ignore = (s, *skip)
        others = [
            o
            for o in out
            if o["date"] == here.isoformat()
            and not any(o is x for x in ignore)
            and o["sport"] not in _LIGHT
        ]
        same = [o for o in others if o["sport"] == s["sport"]]
        if same:
            if _role(s) == "test" or not self.doubles:
                return "sport"
            if not all(
                o.get("load") in ("easy", None) and _role(o) not in ("long", "test") for o in same
            ):
                return "sport"
            if is_endurance(s) and any(is_endurance(o) for o in same):
                return "sport"  # one endurance session of a sport a day (#290 F23)
        if hard:
            hard_days = {
                date.fromisoformat(o["date"])
                for o in out
                if not any(o is x for x in ignore)
                and _hard(o, self.strength_counts)
                and (self.across or o["sport"] == s["sport"])
            }
            if here not in hard_days:
                if self.limit is not None and len(hard_days) >= self.limit:
                    return "hard_days"
                if any(abs((here - h).days) < self.gap for h in hard_days):
                    return "hard_days"
        most = self.prefs.get("max_per_day")
        if most and self.count(d, out, ignore) + 1 > most:
            return "max_per_day"
        return None


def _partner(s: dict[str, Any], out: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A brick's ride (the ride on its day), or a ride's brick: they move together."""
    if _role(s) == "brick":
        return next(
            (
                o
                for o in out
                if o["date"] == s["date"] and o["sport"] == "ride" and not o.get("fixed")
            ),
            None,
        )
    if s["sport"] == "ride":
        return next(
            (o for o in out if o["date"] == s["date"] and _role(o) == "brick"),
            None,
        )
    return None


def takes_place(s: dict[str, Any]) -> bool:
    """Whether a planned session takes a place of the most a day (#290 F29): the builder's
    own (not mobility or core) and a fixed moment that is not easy."""
    if s["sport"] in _LIGHT:
        return False
    return not (s.get("fixed") and s.get("load") == "easy")


def _swap_partner(
    week: Week, s: dict[str, Any], d: int, home: int, out: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The one easy session of the same sport on ``d`` that can take ``s``'s day instead."""
    other = _easy_one(week, s, d, out)
    if other is None:
        return None
    if week.fit(s, d, out, (other,)) is not None:
        return None
    if week.fit(other, home, out, (s,)) is not None:
        return None
    return other


def arrange(week: Week, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The week's sessions on the days the athlete prefers (#270), where the rules allow.

    Key sessions first, then tests, bricks (with their ride), long sessions and the rest. A
    session stays on its day when that is a preferred day; else it goes to the preferred day
    nearest to it that fits, swapping with an easy session of its sport there when that is
    all that is in the way; else to the day nearest to a preferred day that fits (its own day
    when that is as near), and ``pref_why`` says why the preferred days did not fit. Then no
    day has more sessions than the most a day. Each session with a preference carries it in
    ``pref`` (``key`` and ``days``), so ``_relocate`` prefers those days too."""
    prefs = week.prefs
    if not prefs:
        return sessions
    out = [dict(s) for s in sessions]
    queue = sorted(
        (s for s in out if s["sport"] in SPORTS and not s.get("fixed")),
        key=lambda s: (_ORDER.get(_role(s), 9), s["date"]),
    )
    for s in queue:
        found = wanted(s, prefs)
        if found is None:
            continue
        days, key = found
        s["pref"] = {"key": key, "days": days}
        heavy = is_key(s) or _role(s) in ("long", "brick", "test") or _hard(s)
        if heavy and date.fromisoformat(s["date"]) in week.keep:
            if week.day(s) not in days:
                s["pref_why"] = "blocked"  # a B race's easy days: it stays (#290 F30)
            continue
        # A brick has no days of its own: it moves with its long ride (#335).
        _place_one(week, s, days, _partner(s, out), out)
    if prefs.get("max_per_day"):
        _spread(week, out)
    return sorted(out, key=lambda s: (s["date"], s["sport"]))


def _easy_one(week: Week, s: dict[str, Any], d: int, out: list[dict[str, Any]]):
    """The one easy session of ``s``'s sport on weekday ``d`` (None: none, or more)."""
    same = [
        o
        for o in out
        if o["date"] == week.iso(d)
        and o["sport"] == s["sport"]
        and o is not s
        and not o.get("fixed")
    ]
    if (
        len(same) != 1
        or _role(same[0]) not in _EASY_ROLES
        or same[0].get("load") not in ("easy", None)
    ):
        return None
    return same[0]


def _take(week: Week, s: dict[str, Any], d: int, out: list[dict[str, Any]]) -> bool:
    """A key session takes weekday ``d`` from the easy session of its sport there (#290
    F33): the easy one goes to the nearest other day that fits it (its own preferred days
    first). False, and nothing moved, when there is no such day or ``s`` does not fit."""
    other = _easy_one(week, s, d, out)
    if other is None or week.fit(s, d, out, (other,)) is not None:
        return False
    home, was = week.day(s), s["date"]
    s["date"] = week.iso(d)
    mine = (other.get("pref") or {}).get("days") or []
    options = [k for k in range(7) if k != d and week.fit(other, k, out) is None]
    if not options:
        s["date"] = was
        return False
    other["date"] = week.iso(
        min(options, key=lambda k: (bool(mine) and k not in mine, abs(k - home), abs(k - d), -k))
    )
    other["pref_swapped"] = True
    return True


def _after_long(week: Week, s: dict[str, Any], d: int, out: list[dict[str, Any]]) -> bool:
    """Is weekday ``d`` a poor day for key session ``s``: the day of another sport's long
    session, or the day after a long session (#290 F33)?"""
    return any(
        _role(o) == "long"
        and o is not s
        and (
            (o["date"] == week.iso(d) and o["sport"] != s["sport"])
            or (d > 0 and o["date"] == week.iso(d - 1))
        )
        for o in out
    )


def _place_one(
    week: Week,
    s: dict[str, Any],
    days: list[int],
    partner: dict[str, Any] | None,
    out: list[dict[str, Any]],
) -> None:
    home = week.day(s)
    skip = (partner,) if partner is not None else ()
    key = is_key(s)

    def fits(d: int) -> str | None:
        why = week.fit(s, d, out, skip)
        if why is None and partner is not None:
            why = week.fit(partner, d, out, (s,))
        return why

    def move(d: int, swap: dict[str, Any] | None = None) -> None:
        if swap is not None:
            swap["date"] = week.iso(home)
            swap["pref_swapped"] = True
        s["date"] = week.iso(d)
        if partner is not None:
            partner["date"] = week.iso(d)

    def onto(pool: list[int]) -> bool:
        """``s`` on a day of ``pool``: one that fits, else by swapping with the easy session
        of its sport there, else (a key session) by taking that day from it."""
        direct = [d for d in pool if d != home and fits(d) is None]
        if direct:
            poor = {d for d in direct if key and _after_long(week, s, d, out)}
            move(min(direct, key=lambda d: (d in poor, abs(d - home), -d)))
            return True
        if partner is not None:
            return False
        swaps = [
            (d, o)
            for d in pool
            if d != home and (o := _swap_partner(week, s, d, home, out)) is not None
        ]
        if swaps:
            d, other = min(swaps, key=lambda x: (abs(x[0] - home), -x[0]))
            move(d, other)
            return True
        if key:
            for d in sorted(
                (d for d in pool if d != home),
                key=lambda d: (_after_long(week, s, d, out), abs(d - home), -d),
            ):
                if _take(week, s, d, out):
                    return True
        return False

    if home in days and fits(home) is None:
        return
    nearest = min(days, key=lambda d: (abs(d - home), -d))
    why = fits(nearest) or "other"
    if onto(days):
        return
    s["pref_why"] = why
    rest = [d for d in range(7) if d not in days and (d == home or fits(d) is None)]
    if rest:
        best = min(
            rest,
            key=lambda d: (
                key and _after_long(week, s, d, out),
                min(abs(d - p) for p in days),
                abs(d - home),
                -d,
            ),
        )
        if best != home:
            move(best)


def _spread(week: Week, out: list[dict[str, Any]]) -> None:
    """No day with more sessions than the most a day: an easy session moves to the nearest
    day with room (one that is not against its own preference), then a long one."""
    most = week.prefs["max_per_day"]
    for d in range(7):
        for _ in range(7):
            if week.count(d, out) <= most:
                break
            movable = sorted(
                (
                    o
                    for o in out
                    if o["date"] == week.iso(d)
                    and o["sport"] in SPORTS
                    and not o.get("fixed")
                    and not is_key(o)
                    and _role(o) not in ("test", "brick")
                    and _partner(o, out) is None
                ),
                key=lambda o: (_role(o) == "long", o.get("minutes") or 0),
            )
            moved = False
            for o in movable:
                mine = (o.get("pref") or {}).get("days")
                options = [
                    k
                    for k in range(7)
                    if k != d and (not mine or k in mine) and week.fit(o, k, out) is None
                ]
                if options:
                    o["date"] = week.iso(min(options, key=lambda k: (abs(k - d), -k)))
                    moved = True
                    break
            if not moved:
                break


# What the entry says ---------------------------------------------------------------------------

DAY_SHORT = ("ma", "di", "wo", "do", "vr", "za", "zo")
LABEL = {
    "swim_days": "zwemmen",
    "long_run_days": "lange duurloop",
    "long_ride_days": "lange rit",
    "max_per_day": "sessies per dag",
}
# The choices no longer used (#335) in words, for the preview's note; the times are one word.
UNUSED_LABEL = {
    "run_days": "loopdagen",
    "ride_days": "fietsdagen",
    "brick_days": "brick",
    "key_run_days": "sleutelsessies lopen",
    "key_ride_days": "sleutelsessies fietsen",
    "key_swim_days": "sleutelsessies zwemmen",
    "test_days": "testdag",
    "open_water_days": "open water",
    "easy_days": "dagen die rustig blijven",
    "hard_days": "harde dagen",
}


def unused_text(keys: list[str]) -> str:
    """The choices no longer used in words: "sleutelsessies lopen, dagdeel"."""
    words = [UNUSED_LABEL[k] for k in keys if k in UNUSED_LABEL]
    if any(k in UNUSED_TIME_KEYS for k in keys):
        words.append("dagdeel")
    return ", ".join(words)


WHY = {
    "rest": "een rustdag",
    "blocked": "een wedstrijd of een dag dat je niet kunt",
    "fixed": "een vast moment",
    "sport": "een andere sessie van die sport op die dag",
    "hard_days": "de regel voor harde dagen",
    "max_per_day": "het maximum aantal sessies per dag",
    "other": "het weekpatroon",
}


def days_text(days: list[int], joiner: str = " of ") -> str:
    return joiner.join(DAY_SHORT[d] for d in sorted(days))


def wish_text(key: str, prefs: dict[str, Any]) -> str:
    """The preference in words: "lange duurloop op za of zo", "hoogstens 2 sessies per dag"."""
    label = LABEL.get(key, key)
    if key == "max_per_day":
        return f"hoogstens {prefs.get('max_per_day')} {label}"
    return f"{label} op {days_text(prefs.get(key) or [])}"


@dataclass
class Tally:
    """Per preference the weeks it applied to, and the weeks it was not met (with why and
    the day it landed on instead)."""

    total: Counter[str] = field(default_factory=Counter)
    met: Counter[str] = field(default_factory=Counter)
    missed: dict[tuple[str, str], list[tuple[str, int | None]]] = field(default_factory=dict)

    def week(self, start: str, sessions: list[dict[str, Any]], prefs: dict[str, Any]) -> None:
        """Count one week's final sessions (after relocation and the races)."""
        monday = date.fromisoformat(start)
        seen: dict[str, bool] = {}
        landed: dict[str, tuple[str, int]] = {}
        for s in sessions:
            pref = s.get("pref")
            if pref:
                d = (date.fromisoformat(s["date"]) - monday).days
                ok = d in pref["days"]
                key = pref["key"]
                seen[key] = seen.get(key, True) and ok
                if not ok:
                    why = s.get("pref_why") or _moved_why(s)
                    landed.setdefault(key, (why, d))
        most = prefs.get("max_per_day")
        if most:
            per_day = Counter(s["date"] for s in sessions if takes_place(s))
            ok = all(n <= most for n in per_day.values())
            seen["max_per_day"] = ok
            if not ok:
                landed["max_per_day"] = ("other", -1)
        for key, ok in seen.items():
            self.total[key] += 1
            if ok:
                self.met[key] += 1
            else:
                why, d = landed[key]
                self.missed.setdefault((key, why), []).append((start, d if d >= 0 else None))

    def notes(self, prefs: dict[str, Any]) -> list[dict[str, Any]]:
        """The entry's lines: where the preferences landed (one line), then per preference
        and reason the weeks it was not met, with the day it went to."""
        out: list[dict[str, Any]] = []
        if not self.total:
            return out
        parts = []
        for key in sorted(self.total, key=_key_order):
            n, ok = self.total[key], self.met[key]
            when = f"alle {n} weken" if ok == n else f"{ok} van {n} weken"
            parts.append(f"{wish_text(key, prefs)}: {when}")
        out.append(
            {
                "kind": "preferences",
                "text": "Je voorkeuren in het schema: " + "; ".join(parts) + ".",
                "met": dict(self.met),
                "total": dict(self.total),
            }
        )
        for (key, why), rows in sorted(self.missed.items(), key=lambda x: _key_order(x[0][0])):
            starts = [w for w, _ in rows]
            weeks = ", ".join(date.fromisoformat(w).strftime("%d-%m") for w in starts[:6])
            weeks += " …" if len(starts) > 6 else ""
            to = {d for _, d in rows if d is not None}
            where = f"; die weken op {days_text(sorted(to), ', ')}" if to else ""
            out.append(
                {
                    "kind": "preference",
                    "preference": key,
                    "why": why,
                    "weeks": starts,
                    "text": f"Voorkeur niet gehaald: {wish_text(key, prefs)} "
                    f"({WHY.get(why, why)}){where}. Weken van {weeks}.",
                }
            )
        return out


SPORT_WORD = {"run": "lopen", "ride": "fietsen", "swim": "zwemmen"}
CONFLICT_TEXT = {
    "long_rest": "een dag voor de lange sessie is een rustdag ({days}); de rustdag gaat voor",
    "swim_rest": "een zwemdag is een rustdag ({days}); de rustdag gaat voor",
}


def conflict_notes(
    prefs: dict[str, Any], sports: tuple[str, ...], rest: list[int] | None
) -> list[dict[str, Any]]:
    """The entry's line for day choices that contradict the rest days (#290 F19), the same
    warning the form gives before a build; none when they agree."""
    found = conflicts(prefs, sports, rest)
    if not found:
        return []
    parts = [
        f"{SPORT_WORD.get(c['sport'], c['sport'])}: "
        + CONFLICT_TEXT[c["kind"]].format(days=days_text(c["days"], ", "))
        for c in found
    ]
    return [
        {
            "kind": "preference_conflict",
            "conflicts": found,
            "text": "Je dagkeuzes spreken elkaar tegen: " + "; ".join(parts) + ".",
        }
    ]


def _moved_why(s: dict[str, Any]) -> str:
    why = s.get("moved_for") or s.get("eased_for")
    return {"fixed": "fixed", "hard_days": "hard_days", "race": "blocked"}.get(str(why), "other")


def _key_order(key: str) -> int:
    order = (*DAY_KEYS, "max_per_day")
    return order.index(key) if key in order else len(order)
