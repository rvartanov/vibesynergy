"""Plan templates: a whole season from a method and a goal (docs/design/plan-templates.md).

:func:`season` puts the weeks together from the knowledge-base article ``plan-templates``,
counting back from the race; :func:`card` adds each week up from the steps of its workouts;
:func:`faults` names what breaks a rule. A template with a fault is not used.

A template fixes the effort of every step. :func:`measured` gives the workout method in which
an effort is a target in pace, heart rate or power, so one season exists in every measure. The
load comes from the effort, so a workout counts the same in each.

Nothing here reads or writes an athlete's plan: the plan builder does not use it yet.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import pairwise
from typing import Any, NamedTuple

from sqlalchemy import Engine

from vibesynergy.query import season_method, workout_library, workout_method, workout_model
from vibesynergy.query.workout_method import EFFORT, Method
from vibesynergy.query.workout_model import SWIM_CSS_S_PER_100

SLUG = "plan-templates"
MEASURES = ("pace", "heart_rate", "power")
FEEL = "feel"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
#: The threshold a measure needs per sport, and the target of a step in it.
THRESHOLD = {
    ("run", "pace"): "threshold_pace",
    ("run", "heart_rate"): "lthr",
    ("run", "power"): "threshold_power",
    ("ride", "heart_rate"): "lthr",
    ("ride", "power"): "ftp",
    ("swim", "pace"): "css",
}
TARGET = {"pace": "pct_pace", "heart_rate": "pct_lthr", "power": "pct_ftp"}
STRENGTH = "strength"
DAYS_A_WEEK = len(DAYS)
Past = Sequence[list[dict[str, Any]]]


class Unknown(LookupError):
    """There is no template for this method, goal and size."""


def load(engine: Engine | None = None) -> dict[str, Any]:
    """The article's tables: from the knowledge base, else as shipped with the app."""
    from sqlalchemy import select

    from vibesynergy.query import kb_seeds
    from vibesynergy.store.schema import kb_article

    if engine is not None:
        with engine.connect() as conn:
            row = conn.execute(
                select(kb_article.c.body_md, kb_article.c.status).where(kb_article.c.slug == SLUG)
            ).first()
        if row is not None and row.status == "active":
            found = season_method.parse(row.body_md)
            if found:
                return found
    text = next(s.body_md for s in kb_seeds.load() if s.slug == SLUG)
    block = text.split("```toml\n", 1)[1].split("```", 1)[0]
    return tomllib.loads(block)


# --- effort and measure ----------------------------------------------------------------------


def choose(kb: dict[str, Any], method: str, sport: str, thresholds: Any, wanted: str = "") -> str:
    """The measure for a sport: the athlete's wish, else the method's own order, and in both
    cases only one there is a threshold for. Without any of them the workouts go by feel."""
    basis = kb["methods"][method]["basis"]
    own = basis.get(sport, []) if isinstance(basis, dict) else basis
    order = [wanted, *own, *MEASURES]
    for measure in order:
        if THRESHOLD.get((sport, measure)) in thresholds:
            return measure
    return FEEL


def targets(
    kb: dict[str, Any], sport: str, measure: str, race: str, shift: float = 0.0
) -> dict[str, dict[str, Any]]:
    """Per effort its target in ``measure``, or how it should feel when it has none.
    ``shift`` moves race pace by so many points (``goal_time.assess``)."""
    out: dict[str, dict[str, Any]] = {}
    for effort, found in kb["measures"][sport].items():
        values = found.get(race) or {} if effort == "race" else found
        if bounds := values.get(measure):
            if effort == "race":
                bounds = [math.floor(b + shift) for b in bounds]  # never past what it allows
            target = {"type": TARGET[measure], "low": bounds[0], "high": bounds[1]}
            out[effort] = {"target": target}
        else:
            out[effort] = {"own": True} if found.get("own") else {"rpe": values.get("rpe")}
    return out


def effort(kb: dict[str, Any], name: str, race: str) -> dict[str, Any]:
    """What an effort counts for; race pace differs per race."""
    found = kb["efforts"][name]
    return {**found, **(found.get("at") or {}).get(race, {})}


def measured(
    kb: dict[str, Any], base: Method, sport: str, measure: str, race: str, shift: float = 0.0
) -> Method:
    """The workout method with the templates' workouts, every step in ``measure``."""
    templates = {**base.templates, **kb["workouts"]}
    for ident, efforts in kb["steps"].items():
        values = templates[ident]
        steps = {
            name: {**step, EFFORT: efforts[name]} if name in efforts else step
            for name, step in {**{key: {} for key in efforts}, **values["steps"]}.items()
        }
        templates[ident] = {**values, "steps": steps}
    table = targets(kb, sport, measure, race, shift)
    table = {name: {**found, "counts": effort(kb, name, race)} for name, found in table.items()}
    settings = {**base.settings, EFFORT: table}
    return replace(base, templates=templates, settings=settings)


# --- the season ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Start:
    """Where the athlete is and what they choose. The defaults are the template's own."""

    longest: float | None = None  # the longest session of the last 30 days, minutes
    week: float | None = None  # the usual week of the last weeks, minutes
    quality: float | None = None  # most minutes at or above threshold in one session; 0: none
    days: tuple[str, ...] = ()  # the days to train on; none: the method's own
    long_day: str = ""
    never: frozenset[str] = frozenset()  # workouts the athlete does not want
    varied: bool = False  # other forms of the same session, or the same form growing
    strength: int | None = None  # at most so many strength sessions a week
    off: frozenset[tuple[int, str]] = frozenset()  # (weeks to the race, day) without the sport
    race_day: str = "sun"


def _round(value: float, to: int) -> int:
    return int(value / to + 0.5) * to


def safe(recent: float, growth: float, step: float) -> float:
    """The most that safely follows on ``recent``: a share more, or a few minutes when short."""
    return max(recent * (1 + growth), recent + step)


def _kinds(m: dict[str, Any], taper_weeks: int, weeks: int) -> list[tuple[int, str, str]]:
    """(weeks to the race, kind, phase) from the first week to the race week."""
    peak_from = taper_weeks + m["peak_weeks"]
    build_from = peak_from + m["build_weeks"]
    out = []
    for left in range(weeks - 1, -1, -1):
        phase = "base" if left >= build_from else "build" if left >= peak_from else "peak"
        if left == 0:
            out.append((left, "race", "race"))
        elif left < taper_weeks:
            out.append((left, "taper", "taper"))
        elif phase == "peak":
            out.append((left, "peak", "peak"))
        else:
            rest = left % m["recovery_every"] == 0 and left != weeks - 1
            out.append((left, "recovery" if rest else "load", phase))
    return out


class Gap(NamedTuple):
    """The way back after some weeks with (nearly) nothing: which ``share`` fits now of what
    it ``was`` (endless when the way back is over, or there was no gap), and how many weeks
    ago the last such week was (``since``), the first one (``back``) and the first one of the
    last row of them (``last``). ``before``: how many weeks before it say what it was."""

    share: float
    was: float
    since: int
    back: int
    last: int
    before: int

    def after(self, found: list[float], window: int) -> list[float]:
        """The last weeks that say what follows: after a gap none from before it. With nothing
        done since the last gap those before that one, on the same way back; empty when
        nothing was done since the first week of the gap."""
        if not self.back:
            return found[-window:]
        for ago in (self.last, self.back):
            weeks = min(ago - 1, window)
            if weeks and any(found[-weeks:]):
                return found[-weeks:]
        return []


def after_gap(found: list[float], rules: dict[str, Any]) -> Gap:
    """Where the athlete is on the way back. The share is smaller the longer the gap, and a
    step more each week after it."""
    was = share = math.inf
    kept: list[float] = []
    gap = since = back = last = 0
    window = before = rules["long_window_weeks"]
    for x in found:
        usual = max(kept[-window:], default=0)
        back, last = back + bool(back), last + bool(last)
        if x < rules["missed_share"] * usual:
            if not gap:
                before = min(len(kept), window) if back else window  # none from an older gap
                was, back = usual, 1
            if since or not last:
                last = 1
            gap, since = gap + 1, 0
        else:
            kept.append(x)
            since += 1
        if gap:
            shares = rules["after_gap_shares"]
            share = shares[min(gap, len(shares)) - 1] + since * rules["after_gap_step"]
            if share >= 1:  # from here on only what was done since the gap counts
                gap, share, kept = 0, math.inf, kept[-since:]
    return Gap(share, was, since, back, last, before)


class _Recent:
    """What the last weeks held of a length, and how much follows safely on it. A month
    without it starts again on a share of what it was."""

    def __init__(
        self, start: float | None, growth: float, step: float, r: dict[str, Any], first: float = 0
    ) -> None:
        self.found: list[float] = [] if start is None else [start]
        self.known, self.growth, self.step, self.rules = start or 0.0, growth, step, r
        self.first = first
        self.asked: list[float] = [0.0] * len(self.found)

    @property
    def broken(self) -> bool:
        return bool(self.found) and not max(self.found[-self.rules["long_window_weeks"] :])

    def most(self) -> float | None:
        """The most a load week may hold; None when there is nothing to go by yet."""
        if not self.found:
            return None
        if self.broken:
            # Never so little that nothing fits any more: then it could not start again.
            again = min(self.known + self.step, self.first)
            return max(self.known * self.rules["after_break_share"], again)
        gap = after_gap(self.found, self.rules)
        # What was done since the gap says what follows, not the weeks before it.
        weeks = self.rules["long_window_weeks"]
        did = max(gap.after(self.found, weeks), default=0)
        most = safe(did, self.growth, self.step)
        # Who does most of a week can get that week again, or the plan would shrink for ever.
        most = max(most, max(gap.after(self.asked, weeks), default=0))
        # Never less than somebody starts with, once they did that: a sport would stay away.
        least = min(self.first, max(self.found))
        if gap.share >= 1:
            return max(most, least)
        fits = gap.was * gap.share
        if not did:
            return max(fits, least)
        # On the way back: a step nearer to what it was, counted from what was really done;
        # a week with only a little in it is no way back yet, and no reason for a jump.
        usual = 0.0
        if gap.since:
            since = max(self.found[-gap.since :])
            before = gap.share - self.rules["after_gap_step"]
            most = max(most, (since + self.step) * gap.share / before)
            usual = safe(since, self.growth, self.step)  # as it follows for anybody
        return max(min(most, fits), usual, least)

    def add(self, done: float, asked: float = 0.0) -> None:
        """``asked``: what the plan held, for a week that is behind the athlete."""
        self.known = done or self.known
        self.found.append(done)
        self.asked.append(asked if done >= self.rules["held_share"] * asked else 0.0)


def rested(found: list[float], rules: dict[str, Any]) -> bool:
    """Whether the athlete is only just back from a gap: then a recovery week has no use."""
    gap = after_gap(found, rules)
    return gap.share < 1 and gap.since < rules["after_gap_no_rest_weeks"]


def _recent(rules: dict[str, Any], what: str, start: float | None) -> _Recent:
    growth, step = rules[f"{what}_growth"], rules[f"{what}_step_minutes"]
    return _Recent(start, growth, step, rules, rules[f"first_{what}_minutes"])


class _Hard:
    """The minutes above easy of the last weeks, and how many may follow. ``start``: the most
    in one session so far; None for a template, whose first weeks are its own."""

    def __init__(self, rules: dict[str, Any], start: float | None) -> None:
        self.found: list[float] = [] if start is None else [start]
        self.rules, self.known = rules, start or 0.0
        self.weeks: list[float] = []  # all the training, to know a gap from an easy week

    def most(self) -> float:
        r = self.rules
        if not self.found:
            return math.inf
        # After some weeks without it, on a share of what it was: it never has to start over.
        window, gap = r["long_window_weeks"], after_gap(self.weeks, r)
        did = max(gap.after(self.found, window), default=0)
        more = did + r["hard_step_minutes"] if did else self.known * r["after_break_share"]
        if gap.share < 1:
            before = max(self.found[-gap.back - gap.before : -gap.back], default=0) * gap.share
            fresh = gap.back <= window and not any(gap.after(self.weeks, window))
            if before:  # fresh: nothing at all was done since the gap
                more = before if fresh else min(more, before)
        return max(more, r["hard_first_minutes"])

    def add(self, done: float, week: float) -> None:
        self.weeks.append(week)
        self.known = done or self.known
        self.found.append(done)


def known(rules: dict[str, Any], start: Start) -> Start:
    """``start`` with what is not known, or was nothing, filled in: the first steps of someone
    who starts, never the first week of a template that asks more."""
    first = rules["first_long_minutes"]
    longest = start.longest or min(first, start.week or first)
    longest = max(longest, rules["long_step_minutes"])
    week = start.week or (longest if start.longest else rules["first_week_minutes"])
    return replace(start, longest=longest, week=week)


def check_weeks(weeks: int | None) -> None:
    if weeks is not None and weeks < 1:
        raise Unknown("there is no week left before the race")


class _Growth:
    """A length that grows evenly over the load weeks to its target, and never faster than
    what follows safely on the last weeks."""

    def __init__(self, start: float, top: float, loads: int, recent: _Recent) -> None:
        self.start, self.top, self.recent = start, max(top, start), recent
        self.rate = (self.top / start) ** (1 / max(loads, 1))
        self.done, self.last, self.loads = 0, start, loads

    def load(self, to: int) -> int:
        self.done += 1
        wanted = _round(min(self.start * self.rate**self.done, self.top), to)
        wanted = max(wanted, self._needed(to))
        most = self.recent.most()
        self.last = wanted if most is None else min(wanted, int((most + 1e-6) / to) * to)
        return int(self.last)

    def _needed(self, to: int) -> int:
        """The least this week may hold to still reach the target by safe steps."""
        need = int(self.top / to) * to
        for _ in range(self.loads - self.done):
            before = need
            while before > to and self._floor(before - to, to) >= need:
                before -= to
            need = before
        return need

    def _floor(self, recent: float, to: int) -> int:
        return int((safe(recent, self.recent.growth, self.recent.step) + 1e-6) / to) * to


def _gap(a: str, b: str) -> int:
    d = (DAYS.index(a) - DAYS.index(b)) % 7
    return min(d, 7 - d)


def layout(m: dict[str, Any], rules: dict[str, Any], start: Start, count: int) -> dict[str, Any]:
    """Which day holds what: the hard days with the room they need between them and the long
    session, on the method's own days when the athlete has those. ``key`` or ``second`` is
    None when no day has the room. Without days of the athlete: the method's first ``count``."""
    week = m["week"]
    wish = start.long_day or week["long"]
    own = [wish, *(d for d in (week["key"], *week["easy"], week["long"]) if d != wish)][:count]
    days = sorted(set(start.days) or set(own), key=DAYS.index)
    long = next((d for d in (wish, week["long"]) if d in days), days[-1])
    room = -(-rules["hours_between"] // 24)
    free = [d for d in days if d != long and _gap(d, long) >= room]

    def score(pair: tuple[str, str | None]) -> tuple[Any, ...]:
        key, second = pair
        return (
            second is not None,
            (key == week["key"]) + (second == week["second"]),
            _gap(key, long) if second is None else min(_gap(key, second), _gap(key, long)),
            -DAYS.index(key),
        )

    pairs: list[tuple[str, str | None]] = [(k, None) for k in free]
    pairs += [(k, s) for k in free for s in free if k != s and _gap(k, s) >= room]
    key, second = max(pairs, key=score, default=(None, None))
    rest = [d for d in days if d not in (long, key)]
    order = [d for d in week["easy"] if d in rest and d != second]
    order += [d for d in rest if d not in order and d != second]
    return {
        "days": days,
        "long": long,
        "key": key,
        "second": second,
        "easy": [*order, *([second] if second else [])],
        "strength": [d for d in (key, second) if d] or [d for d in days if d != long][:2],
    }


def _row(day: str, role: str, rank: int, ident: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"day": day, "role": role, "rank": rank, "template": ident, "params": params}


def _lighter(
    entry: list[Any] | None, blocks: list[int] | None, second: list[Any] | None
) -> Iterator[tuple[list[Any] | None, list[int] | None, list[Any] | None]]:
    """The hard work of a week, and then ever less of it for a week that is too small: first
    the second key session goes, then a repeat of the key session and of the race pace in
    turn, and in the end there is none."""
    yield entry, blocks, second
    if second:
        yield entry, blocks, None
    while entry or blocks:
        if entry:
            less = len(entry) > 1 and entry[1] > 2
            entry = [entry[0], entry[1] - 1, entry[2]] if less else None if not blocks else entry
            yield entry, blocks, None
        if blocks:
            blocks = [blocks[0] - 1, blocks[1]] if blocks[0] > 1 else None
            yield entry, blocks, None


def early_race(race_day: str) -> bool:
    """A race so early in its week that the long day of the week before is right in front."""
    return DAYS.index(race_day) <= DAYS.index("wed")


def to_race(left: int, day: str, race_day: str) -> int:
    """The days from ``day``, so many weeks before the race week, to the race."""
    return 7 * left + DAYS.index(race_day) - DAYS.index(day)


def near_race(left: int, day: str, race_day: str, rules: dict[str, Any]) -> bool:
    """Whether a day lies so short before the race that it holds no hard work or strength."""
    return 0 <= 24 * to_race(left, day, race_day) < rules["hours_between"]


def _has_room(
    day: str, left: int, before: int | None, race_day: str, rules: dict[str, Any]
) -> bool:
    """Whether a hard day fits here: long enough after the last hard or long day of the week
    before (``before``), and long enough before the race."""
    since = math.inf if before is None else DAYS.index(day) + 7 - before
    return 24 * since >= rules["hours_between"] and not near_race(left, day, race_day, rules)


def _this_week(
    day: dict[str, Any], left: int, before: int | None, race_day: str, rules: dict[str, Any]
) -> dict[str, Any]:
    """The layout for one week. A key session without room after the week before or before the
    race goes to the nearest day that has it; without such a day there is none."""

    def fits(d: str) -> bool:
        return _has_room(d, left, before, race_day, rules)

    room = -(-rules["hours_between"] // 24)
    key, second = day["key"], day["second"]
    if key and not fits(key):
        light = left == 1 and early_race(race_day)  # the long session is an easy one then
        free = [d for d in day["days"] if d != day["long"] and fits(d)]
        free = [d for d in free if light or _gap(d, day["long"]) >= room]
        key = min(free, key=lambda d: (_gap(d, day["key"]), DAYS.index(d)), default=None)
    if second and (not fits(second) or (key and _gap(key, second) < room)):
        second = None
    easy = [d for d in day["easy"] if d != key]
    if key != day["key"]:
        easy.insert(0, day["key"])
    strong = [d for d in (key, second) if d] if key != day["key"] else day["strength"]
    strong = strong or [d for d in day["days"] if d != day["long"]][:2]
    strong = [d for d in strong if not near_race(left, d, race_day, rules)]
    return {**day, "key": key, "second": second, "easy": easy, "strength": strong}


def _before_race(
    day: dict[str, Any], before: int | None, race_day: str, rules: dict[str, Any]
) -> str | None:
    """The day of the last session with race pace: its own, or the last with enough room."""
    last = DAYS.index(race_day)
    fits = [d for d in day["days"] if DAYS.index(d) < last]
    fits = [d for d in fits if _has_room(d, 0, before, race_day, rules)]
    return day["key"] if day["key"] in fits else fits[-1] if fits else None


def _test_day(
    day: dict[str, Any], left: int, before: int | None, start: Start, rules: dict[str, Any]
) -> str | None:
    """The day of a test: the method's own, or another with room when that one is taken out."""
    room = -(-rules["hours_between"] // 24)
    own = [d for d in (day["second"], day["key"]) if d]
    free = [d for d in day["days"] if d not in own and _gap(d, day["long"]) >= room]
    own, free = (
        [d for d in found if _has_room(d, left, before, start.race_day, rules)]
        for found in (own, free)
    )
    fits = [d for d in (*own, *free) if (left, d) not in start.off]
    return next(iter(fits or own), None)


def _key(entry: list[Any]) -> tuple[str, dict[str, Any]]:
    return entry[0], {"reps": entry[1], "work_min": entry[2]} if len(entry) > 1 else {}


def forms(m: dict[str, Any], entry: list[Any]) -> list[list[Any]]:
    """The other forms of a session with the same stimulus: about as much work, and a longest
    block that is not too different."""
    ident, reps, minutes = entry
    rule = m["swaps"]
    out = []
    for n, long in rule.get(ident) or []:
        work = n * long / (reps * minutes)
        block = max(long, minutes) / min(long, minutes)
        same = [n, long] == [reps, minutes]
        if not same and abs(work - 1) <= rule["same_work"] and block <= rule["longest_block"]:
            out.append([ident, n, long])
    return out


class _Ladder:
    """The key sessions of a phase, in order: a rung per load week. With more weeks than
    rungs every rung comes back before the next one."""

    def __init__(self, rungs: list[Any], weeks: int, m: Any, start: Start) -> None:
        self.rungs, self.weeks, self.m, self.start, self.n = rungs, weeks, m, start, 0

    def peek(self, turn: int = 0) -> list[Any] | None:
        """The session it is time for. ``n`` counts the ones done: a missed one comes back."""
        if not self.rungs:
            return None
        at = self.n * len(self.rungs) // max(self.weeks, len(self.rungs))
        entry = self.rungs[min(at, len(self.rungs) - 1)]
        entry = _wanted(self.m, self.start, entry)
        if self.start.varied and turn % 3 == 2 and len(entry) == 3:
            entry = next(iter(forms(self.m, entry)), entry)
        return entry


def _wanted(m: dict[str, Any], start: Start, entry: list[Any]) -> list[Any]:
    """``entry``, or what takes its place when the athlete never wants that workout."""
    seen = set()
    while entry[0] in start.never and entry[0] in m["instead"] and entry[0] not in seen:
        seen.add(entry[0])
        entry = m["instead"][entry[0]]
    return entry


def _entry(rungs: list[Any], quality: float | None) -> list[Any]:
    """The ladder from the rung that follows on what the athlete did: with more minutes at
    threshold in one session than a rung asks, that rung is behind them."""
    at = sum(1 for r in rungs if quality and r[1] * r[2] < quality)
    return rungs[min(at, len(rungs) - 1) :]


def _too_much(m: dict[str, Any], s: dict[str, Any], x: dict[str, float], week: float) -> bool:
    """Too much race pace for this long session, or a test too large for its week."""
    if s["role"] == "long":
        return x["work"] > x["minutes"] * m["long_race_share"] + 1e-6
    return s["role"] == "test" and x["work"] > week * m["test_share_max"] + 1e-6


def _minutes(
    method: Method, template: str, params: dict[str, Any], css: float | None = None
) -> int:
    steps = build(method, template, params)
    return round(sum(s * n for _, s, n in _pieces(steps, css=css)) / 60)


def _paced(method: Method, long: int, blocks: list[int] | None, share: float) -> list[int] | None:
    """The race pace that fits in a long session of this length: fewer repeats, or none."""
    while blocks:
        params = {"minutes": long, "reps": blocks[0], "work_min": blocks[1]}
        try:
            found = _session(method, {"template": "run_long_race", "params": params})
        except ValueError:  # there is no room left for the easy part
            found = None
        if found and found["work"] <= found["minutes"] * share + 1e-6:
            return blocks
        blocks = [blocks[0] - 1, blocks[1]] if blocks[0] > 1 else None
    return None


def _half(
    method: Method, sessions: list[dict[str, Any]], rules: dict[str, Any], paced: float
) -> None:
    """Makes the long run (the first of ``sessions``) no longer than its part of the week that
    came out; what a small week could not hold is no reason for a longer long run."""
    share, slack = rules["long_week_share"], rules["long_week_slack_minutes"]
    long, to = sessions[0]["params"], rules["round_minutes"]
    rest = sum(_session(method, s)["minutes"] for s in sessions[1:])
    most = int(((share * rest + slack) / (1 - share) + 1e-6) / to) * to
    if long["minutes"] <= most:
        return
    blocks = [long["reps"], long["work_min"]] if "reps" in long else None
    blocks = _paced(method, most, blocks, paced)
    params = {"reps": blocks[0], "work_min": blocks[1]} if blocks else {}
    ident = "run_long_race" if blocks else "run_long"
    sessions[0].update(template=ident, params={"minutes": most, **params})


def season(
    kb: dict[str, Any],
    base: Method,
    method: str,
    goal: str,
    size: str,
    *,
    weeks: int | None = None,
    start: Start | None = None,
    done: Past = (),
) -> dict[str, Any]:
    """The template: its weeks with their sessions, the first week first. Each session has
    its day, role, rank (1 matters most), workout and parameters. ``start`` fits it to an
    athlete; without it this is the template itself. ``done``: the first weeks as they really
    went, a list of sessions with what each held (``did``). The weeks after them follow from
    that and from the same season, so who did what was planned keeps every week as it was.
    Doing more never makes a lighter week heavier than it was in the season from the start."""
    check_weeks(weeks)
    first_plan = None
    if done:
        first_plan = season(kb, base, method, goal, size, weeks=weeks, start=start)
    try:
        m, g = kb["methods"][method], kb["goals"][goal]
        z = g["sizes"][size]
        keys = (m["keys"].get(goal) or m["keys"][g["sport"]])[size]
    except KeyError as exc:
        raise Unknown(f"no template for {method}, {goal}, {size}: {exc}") from exc
    template, start = start is None, start or Start(quality=z.get("quality", 1))
    start = replace(start, days=start.days or tuple(z.get("days") or ()))
    rules = kb["rules"]
    if not template:
        start = known(rules, start)
        # Room for the least runs a week, or one run a week is all there ever is.
        least = min(rules["least_runs"], len(start.days) or DAYS_A_WEEK)
        start = replace(start, week=max(start.week or 0, least * rules["first_long_minutes"]))
    every, easy_minutes = z.get("sessions", m["sessions"]), z.get("easy_minutes", m["easy_minutes"])
    day = layout(m, rules, start, every["load"])
    long_race = z.get("long_race", g["long_race"])
    any_measure = measured(kb, base, g["sport"], FEEL, g["race"])
    usual = g.get("weeks", m["weeks"])
    kinds = _kinds(m, g["taper_weeks"], weeks or usual)
    # A template at its own length shows its own faults; every other season keeps to the rules.
    strict = not template or len(kinds) < usual
    work = [left for left, kind, _ in kinds if kind in ("load", "peak")]
    work = work[-len(long_race) :] if long_race else []
    loads = sum(kind == "load" for _, kind, _ in kinds)
    per_phase = {p: sum(k == "load" and f == p for _, k, f in kinds) for p in ("base", "build")}

    shares = {**m["week_shares"], **g.get("week_shares", {})}
    # What someone once ran says what is safe; what the goal asks says what is useful.
    known_long = float(start.longest or z["long_from"])
    longest = min(known_long, float(z["long_to"]))
    first, high = float(start.week or z["week_minutes"][0]), z["week_minutes"][1]
    longs = _Growth(longest, z["long_to"], loads, _recent(rules, "long", known_long))
    weekly = _Growth(first, high, loads - template, _recent(rules, "week", start.week))
    weekly.done = -int(template)  # the template's first week is its own start
    intro = 0 if start.quality else m["intro_weeks"]
    hard_work = _Hard(rules, None if template else start.quality or 0)
    tests = g.get("tests", m["tests"])
    ladder = {
        "base": _Ladder(_entry(keys["base"], start.quality), per_phase["base"] - intro, m, start),
        "build": _Ladder(keys["build"], per_phase["build"], m, start),
    }
    easy_share = max(m["easy_share_week"], m["easy_share_phase"])
    busy = max((start.week or 0) / high, 1.0)  # who already runs more than this size keeps it
    seconds, turn, out = 0, 0, []
    before: int | None = None  # the last hard or long day of the week before
    for left, kind, phase in kinds:
        if kind == "recovery" and rested(weekly.recent.found, rules):
            kind = "load"  # the gap was the rest
        to, room = rules["round_minutes"], weekly.recent.most()
        back = longs.recent.broken or weekly.recent.broken
        if back:
            intro = max(intro, m["intro_weeks"])
        if kind == "load":
            wanted = float(weekly.load(1))
            long = longs.load(to)
        else:
            wanted = weekly.last * shares[kind]
            share = (
                m["recovery_long_share"]
                if kind == "recovery"
                else g["long"].get(f"{kind}_share", 0)
            )
            long = _round(longs.last * share, to)
            most = longs.recent.most()
            long = min(long, long if most is None else int((most + 1e-6) / to) * to)
        if room is not None:  # who ran long once and little else starts with the week
            long = min(long, int((room + 1e-6) / to) * to)
        if start.week and len(day["days"]) > 1:
            # Running often comes before running far: the long session leaves room for the rest.
            most = min(wanted, wanted if room is None else room) * rules["long_week_share"]
            long = min(long, max(int((most + 1e-6) / to) * to, rules["first_long_minutes"]))
        if left == 1 and early_race(start.race_day):
            long = min(long, easy_minutes["race"][1])
        limit = None  # what the season from the start held, for a week that is not for growing
        if first_plan and kind != "load":
            limit = _week_limit(any_measure, first_plan["weeks"][len(out)])
            long = min(long, int(limit["long"]))
            room = limit["minutes"] if room is None else min(room, limit["minutes"])
        now = _this_week(day, left, before, start.race_day, rules)
        blocks = long_race[work.index(left)] if left in work and not intro else None
        if not _has_room(day["long"], left, before, start.race_day, rules):
            blocks, long = None, min(long, rules["long_day_run_minutes"] - to)
        blocks = _paced(any_measure, long, blocks, m["long_race_share"])
        most = longs.recent.most()
        cap = 1e9 if most is None else most  # no session is longer than what follows safely
        cap = min(cap, limit["longest"]) if limit else cap

        low, top = easy_minutes[kind]
        if kind in ("load", "peak"):
            top = max(top, min(_round(top * busy, to), long))
        most = min(cap, rules["long_day_run_minutes"] - to)  # only the long session is a long day
        top = min(top, int((most + 1e-6) / to) * to)
        role, entry, on = "easy", None, now["key"]
        if kind == "race":
            on = _before_race(day, before, start.race_day, rules)
        easy_only = on is None and kind != "race"
        if easy_only:  # no day has the room for a hard session: strides fit everywhere
            on = next(iter(now["easy"]), None)
        if intro or easy_only:
            pass  # first some weeks with only strides, whatever kind of week it is
        elif kind == "load":
            entry = ladder[phase].peek(turn)
        elif kind == "peak":
            entry = _wanted(m, start, keys["peak"])
        elif kind == "recovery":
            wants = _wanted(m, start, ["run_test"])[0] == "run_test" and left in tests
            enough = wanted * m["test_share_max"] + 1e-9 >= rules["test_minutes"]
            if wants and enough and left != kinds[0][0]:
                role, entry, on = "test", ["run_test"], _test_day(day, left, before, start, rules)
        elif kind in ("taper", "race"):
            entry = g["taper_keys"][g["taper_weeks"] - 1 - left]
        role = "key" if entry and role != "test" else role
        second = None
        free_second = now["second"] and not blocks and entry
        if kind == "load" and phase == "build" and free_second and seconds < len(keys["second"]):
            second = _wanted(m, start, keys["second"][seconds])
        short = min(top if kind == "recovery" else low + 10, max(_round(wanted / 3, to), 20))
        short = min(short, top)

        def week(
            entry: list[Any] | None,
            blocks: list[int] | None,
            second: list[Any] | None,
            of: Any = (left, kind, long, wanted, room, low, top, on, role, short, to, now),
            off: Any = start.off,
        ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            """The endurance sessions of this week, and those on a day without the sport."""
            left, kind, long, wanted, room, low, top, on, role, short, to, day = of
            sessions: list[dict[str, Any]] = []

            def add(role: str, on: str, ident: str, params: dict[str, Any], rank: int) -> None:
                sessions.append(_row(on, role, rank, ident, params))

            if blocks:
                params = {"minutes": long, "reps": blocks[0], "work_min": blocks[1]}
                add("long", day["long"], "run_long_race", params, 1)
            elif long:
                add("long", day["long"], "run_long", {"minutes": long}, 1)
            if on and entry:
                add(role, on, *_key(entry), 2)
            elif on:
                add("easy", on, "run_strides", {"minutes": short}, 2)
            if second:
                add("key", day["second"], *_key(second), 4)
            used = sum(_minutes(any_measure, s["template"], s["params"]) for s in sessions)
            if room and used > room and sessions[-1]["template"] == "run_strides":
                used -= short  # just back, or just started: the long session alone is enough
                sessions.pop()
            often = min(every["recovery"], len(day["days"]))
            lack = often - len(sessions)
            if start.week and room and kind == "load" and long and not blocks and lack > 0:
                # Never fewer runs than in a recovery week: rather a shorter long run, as long
                # as it keeps an even share of the week.
                less = long - max(math.ceil((used + lack * low - room) / to), 0) * to
                if less >= room / often:
                    sessions[0]["params"] = {"minutes": less}
                    used -= long - less
                    wanted = max(wanted, used + lack * low)
            taken = {s["day"] for s in sessions}
            free = [d for d in day["easy"] if d not in taken]
            if kind == "race":
                free = [d for d in free if DAYS.index(d) < DAYS.index(start.race_day)]
            free = free[: max(min(every[kind], len(day["days"])) - len(sessions), 0)]
            if start.week:  # a small week has fewer sessions, not shorter ones
                free = free[: max(int((wanted - used) / low + 0.5), 0)]
            each = low
            while free:
                each = min(max(_round((wanted - used) / len(free), to), low), top)
                while room and each - to >= low and used + each * len(free) > room + 1e-6:
                    each -= to
                if not room or used + each * len(free) <= room + 1e-6:
                    break
                free.pop()  # and the others may be longer for it
            for i, on in enumerate(free):
                add("easy", on, "run_easy", {"minutes": each}, 3 if i == 0 else 6)
            plain = [s for s in sessions if s["template"] == "run_strides"]
            if start.week and plain and not free:
                # Too little left for one more run: this one takes it, or the week never grows.
                spare = min(wanted, wanted if room is None else room) - used + 1e-6
                more = min(short + int(spare / to) * to, top, long)
                plain[0]["params"] = {"minutes": max(short, more)}
            if start.week and long and len(sessions) > 1:
                _half(any_measure, sessions, rules, m["long_race_share"])
            return (
                [s for s in sessions if (left, s["day"]) not in off],
                [s for s in sessions if (left, s["day"]) in off],
            )

        sessions: list[dict[str, Any]] = []
        lost: list[dict[str, Any]] = []
        choices = list(_lighter(entry, blocks, second))

        def settle(
            off: Any, laid: Any = None, of: Any = (week, choices, cap, room, hard_work, limit)
        ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
            """The heaviest choice that fits, without the days in ``off``. ``laid``: the week
            on all its days with its choice; nothing gets heavier than it was in that."""
            week, choices, cap, room, hard_work, limit = of
            sessions, lost, at = [], [], 0
            for at in range(laid[2] if laid else 0, len(choices)):
                try:
                    sessions, lost = week(*choices[at], off=off)
                    if laid:
                        _as_laid(sessions, laid[0])
                    found = [_session(any_measure, s) for s in sessions]
                except ValueError:  # the blocks do not fit in the long session
                    continue
                total = sum(x["minutes"] for x in found)
                over = any(x["minutes"] > cap + 1e-6 for x in found)
                if not strict and not over:
                    break  # the rest of it is what the check reads
                over = over or (room and total > room + 1e-6)
                over = over or any(
                    _too_much(m, s, x, total) for s, x in zip(sessions, found, strict=True)
                )
                above = sum(x["work"] for x in found)
                most = min(
                    hard_work.most(), limit["work" if laid else "laid"] if limit else math.inf
                )
                hard = 100 * above > total * (100 - easy_share) or above > most + 1e-6
                if not hard and not over:
                    break
            return sessions, lost, at

        free = {d for n, d in start.off if n == left}
        sessions, lost, _ = settle(start.off, settle(frozenset()) if free else None)
        if limit and lost:
            _no_more(
                any_measure, sessions, limit["kept"], min(low, rules["first_long_minutes"]), to
            )

        asked = 0.0
        if past := len(out) < len(done):
            asked = sum(_session(any_measure, s)["minutes"] for s in sessions)
            sessions, lost = list(done[len(out)]), []
        starts = phase == "base" and len(out) < m["strength_start_weeks"]
        names = m["strength_templates"].get("start" if starts else phase) or []
        n = m["strength"][f"load_{phase}" if kind == "load" else kind]
        n = min(n, len(now["strength"]), n if start.strength is None else start.strength)
        for i in range(0 if past else n):
            place = 5 if i == 0 else 7
            sessions.append(_row(now["strength"][i], STRENGTH, place, names[i % len(names)], {}))
        sessions.sort(key=lambda s: (DAYS.index(s["day"]), s["role"] == STRENGTH))
        runs = [s for s in sessions if s["role"] != STRENGTH]
        found = [_session(any_measure, s) for s in runs]
        longs.recent.add(max((x["minutes"] for x in found), default=0))
        weekly.recent.add(sum(x["minutes"] for x in found), asked)
        hard_work.add(sum(x["work"] for x in found), sum(x["minutes"] for x in found))
        days_held = zip(runs, found, strict=True)
        before = max(
            (DAYS.index(s["day"]) for s, x in days_held if _demanding(rules, x)), default=None
        )
        if kind == "load":
            keys_held = [s for s in runs if s["role"] == "key"]
            ranks = {s["rank"] for s in keys_held if achieved(any_measure, s, "work", rules)}
            if 2 in ranks:
                ladder[phase].n += 1
                turn += 1
            seconds += 4 in ranks
            if any(x["strides"] for x in found):
                intro = max(intro - 1, 0)
        out.append(
            {
                "to_race": left,
                "kind": kind,
                "phase": phase,
                "sessions": sessions,
                "off": lost,
                "past": past,
                "asked": asked,
            }
        )
    return {
        "method": method,
        "goal": goal,
        "size": size,
        "sport": g["sport"],
        "race": g["race"],
        "start": None if template else start,
        "kept": sorted(i for i in start.never if i not in m["instead"]),
        "weeks": out,
    }


# --- the card --------------------------------------------------------------------------------


def build(method: Method, template: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """The steps of a template's workout, each with its effort."""
    found = workout_library.template(template, method)
    if found is None:
        raise Unknown(f"no workout {template!r}")
    data = method.values(template)
    values = workout_method.Values(template, data, method.lang, method.settings)
    return found.build(values, **{**(data.get("params") or {}), **params})


def _pieces(
    steps: list[dict[str, Any]], times: int = 1, css: float | None = None
) -> Iterator[tuple[dict, float, int]]:
    """Every step with its seconds and how often it comes. ``css``: the athlete's swim
    threshold in seconds per 100 m; a template counts at the reference pace."""
    for step in steps:
        if step.get("kind") == "repeat":
            yield from _pieces(step["steps"], times * int(step["times"]), css)
        else:
            yield step, workout_model.swim_step_seconds(step, css or SWIM_CSS_S_PER_100), times


def _session(method: Method, s: dict[str, Any], css: float | None = None) -> dict[str, float]:
    """What a session holds, read from its steps and never from its name. ``strides``: how
    many; ``metres``: the longest swim without a rest. A session that is behind the athlete
    holds what was really done (``did``)."""
    if "did" in s:
        return s["did"]
    total = work = load = strides = metres = 0.0
    counts = {"threshold": 0.0, "race": 0.0, "above": 0.0, "pace": 0.0}
    known = method.settings[EFFORT]
    for step, seconds, times in _pieces(build(method, s["template"], s["params"]), css=css):
        minutes = seconds * times / 60
        total += minutes
        name = step.get(EFFORT)
        if name not in known:
            raise ValueError(f"{s['template']}: a step without an effort")
        found = known[name]["counts"]
        strides += times if name == "strides" else 0
        metres = max(metres, float(step.get("distance_m") or 0))
        load += minutes / 60 * found["load"]
        if found["above_easy"]:
            work += minutes
            counts[found["counts"]] += minutes
            if name == "race":
                counts["pace"] += minutes
            elif found["counts"] == "threshold":
                counts["above"] += minutes  # as hard as threshold, and not the race's own pace
    held = {"strides": strides, "metres": metres}
    return {"minutes": total, "work": work, "load": load, **held, **counts}


def achieved(
    method: Method, s: dict[str, Any], key: str, rules: dict[str, Any], css: float | None = None
) -> bool:
    """Whether a session holds its stimulus (``key``: "work" or "pace"). One that is behind
    the athlete holds it when its own steps ask for it and enough of that was done."""
    held = _session(method, s, css)[key]
    if "did" not in s:
        return held > 0
    asked = _session(method, {k: v for k, v in s.items() if k != "did"}, css)[key]
    return asked > 0 and held + 1e-6 >= rules["stimulus_share"] * asked


def _hard(rules: dict[str, Any], x: dict[str, float]) -> bool:
    """Whether a run makes its day a hard one."""
    return (
        x["threshold"] >= rules["hard_threshold_minutes"]
        or x["threshold"] + x["race"] >= rules["hard_race_minutes"]
    )


def _demanding(rules: dict[str, Any], x: dict[str, float]) -> bool:
    """A hard or a long day: both ask the same room around them."""
    return _hard(rules, x) or x["minutes"] >= rules["long_day_run_minutes"]


def _week_limit(method: Method, week: dict[str, Any]) -> dict[str, float]:
    """What a week of the season from the start held, and is not to be more now. A week is
    laid out on all its days and then loses those without the sport, so its lengths count
    with what fell on such a day, and ``laid`` is the hard work of those; ``work`` and ``kept``
    are what was left after that. The
    minutes are never less than the sum of the rounded sessions, as the assembler counts."""
    runs = [s for s in week["sessions"] if s["role"] != STRENGTH]
    laid = [*runs, *week["off"]]
    found = [_session(method, s) for s in laid]

    def rounded(sessions: list[dict[str, Any]]) -> float:
        return sum(_minutes(method, s["template"], s["params"]) for s in sessions)

    return {
        "minutes": max(sum(x["minutes"] for x in found), rounded(laid)),
        "long": max((s["params"]["minutes"] for s in laid if s["role"] == "long"), default=0),
        "longest": max((x["minutes"] for x in found), default=0.0),
        "work": sum(x["work"] for x in found[: len(runs)]),
        "laid": sum(x["work"] for x in found),
        "kept": max(sum(x["minutes"] for x in found[: len(runs)]), rounded(runs)),
    }


def _as_laid(sessions: list[dict[str, Any]], laid: list[dict[str, Any]]) -> None:
    """Makes no easy run longer than it is in the week on all its days, and adds none: what
    falls on a day without the sport is not made up for by the others."""
    was = {s["day"]: s["params"].get("minutes") for s in laid if s["role"] == "easy"}
    days = {s["day"] for s in laid}
    sessions[:] = [s for s in sessions if s["day"] in days]
    for s in sessions:
        if s["role"] == "easy" and was.get(s["day"]):
            s["params"] = {"minutes": min(s["params"]["minutes"], was[s["day"]])}


def _no_more(
    method: Method, sessions: list[dict[str, Any]], most: float, low: int, to: int
) -> None:
    """Shortens the easy runs of a week until it holds no more than ``most`` minutes."""
    easy = [s for s in sessions if s["role"] == "easy" and "minutes" in s["params"]]
    while easy and sum(_session(method, s)["minutes"] for s in sessions) > most + 1e-6:
        longest = max(easy, key=lambda s: s["params"]["minutes"])
        if longest["params"]["minutes"] - to < low:
            break
        longest["params"] = {"minutes": longest["params"]["minutes"] - to}


def race_faults(rules: dict[str, Any], week: dict[str, Any], sizes: Any, race_day: str) -> list:
    """The sessions that leave too little room before the race: hard work of any kind, a long
    day and strength; and whatever stands on the race day or after it. ``sizes``: a session
    with what it holds, and whether it is a long day."""
    out = []
    for s, x, long in sizes:
        if to_race(week["to_race"], s["day"], race_day) <= 0:
            out.append(f"a {s['role']} on {s['day']}, on or after the race")
            continue
        heavy = s["role"] == STRENGTH or x["work"] or long
        if heavy and near_race(week["to_race"], s["day"], race_day, rules):
            hours = 24 * to_race(week["to_race"], s["day"], race_day)
            out.append(f"a {s['role']} on {s['day']}, {hours} hours before the race")
    return out


def _empty_roles(found: list[tuple[dict[str, Any], dict[str, float]]]) -> list[str]:
    """The key sessions and tests that hold no hard work, whatever they are called."""
    return [s["role"] for s, x in found if s["role"] in ("key", "test") and not x["work"]]


def card(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[dict[str, Any]]:
    """The season in numbers, a row per week, added up from the steps of the workouts."""
    rules, m = kb["rules"], kb["methods"][template["method"]]
    method = measured(kb, base, template["sport"], FEEL, template["race"])
    rows = []
    size, start = kb["goals"][template["goal"]]["sizes"][template["size"]], template["start"]
    longs = _recent(rules, "long", float((start and start.longest) or size["long_from"]))
    weekly = _recent(rules, "week", start and start.week)
    shares = {**m["week_shares"], **kb["goals"][template["goal"]].get("week_shares", {})}
    hard_work = _Hard(rules, None if start is None else start.quality or 0)
    before, most = None, 0.0
    for week in template["weeks"]:
        runs = [s for s in week["sessions"] if s["role"] != STRENGTH]
        found = [(s, _session(method, s)) for s in runs]
        minutes, work, load = (sum(x[key] for _, x in found) for key in ("minutes", "work", "load"))
        hard = [DAYS.index(s["day"]) for s, x in found if _hard(rules, x)]
        long = max((x["minutes"] for s, x in found if s["role"] == "long"), default=0.0)
        row = {
            "to_race": week["to_race"],
            "kind": week["kind"],
            "phase": week["phase"],
            "minutes": minutes,
            "work": work,
            "load": load,
            "easy_share": 100 * (1 - work / minutes) if minutes else 100.0,
            "hard_days": hard,
            "sessions": len(runs),
            "long": long,
            "longest": max((x["minutes"] for _, x in found), default=0.0),
            "long_days": [
                DAYS.index(s["day"])
                for s, x in found
                if x["minutes"] >= rules["long_day_run_minutes"]
            ],
            "threshold": sum(x["threshold"] for _, x in found),
            "race": sum(x["race"] for _, x in found),
            "above": sum(x["above"] for _, x in found),
            "pace": sum(x["pace"] for _, x in found),
            "strides": sum(x["strides"] for _, x in found),
            "key_work": sum(x["work"] for s, x in found if s["role"] == "key"),
            "empty": _empty_roles(found),
            "near_race": race_faults(
                rules,
                week,
                [
                    *((s, x, x["minutes"] >= rules["long_day_run_minutes"]) for s, x in found),
                    *((s, {}, False) for s in week["sessions"] if s["role"] == STRENGTH),
                ],
                start.race_day if start else Start().race_day,
            ),
            "work_most": hard_work.most(),
            "too_much": [s["role"] for s, x in found if _too_much(m, s, x, minutes)],
            "long_most": longs.most(),
            "week_most": weekly.most(),
            "usual": most * shares.get(week["kind"], 1),
            "week_growth": minutes / before - 1 if before and week["kind"] == "load" else None,
            "strength": sum(s["role"] == STRENGTH for s in week["sessions"]),
        }
        rows.append(row)
        longs.add(row["longest"])
        weekly.add(minutes, week["asked"])
        hard_work.add(work, minutes)
        most = max(most, minutes)
        before = minutes if week["kind"] == "load" else before
    return rows


def faults(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[str]:
    """What breaks a rule, in words; empty for a template that can be used."""
    rules, m = kb["rules"], kb["methods"][template["method"]]
    size = kb["goals"][template["goal"]]["sizes"][template["size"]]
    sessions, start = size.get("sessions", m["sessions"]), template["start"]
    rows, out = card(kb, base, template), []
    usual = kb["goals"][template["goal"]].get("weeks", m["weeks"])
    intro = 0 if (start.quality if start else size.get("quality", 1)) else m["intro_weeks"]
    idle = 0
    for week, row in zip(template["weeks"], rows, strict=True):
        name = f"{row['to_race']} weeks to go"
        if week["past"]:  # the athlete's own, and never a fault of the plan
            intro = max(intro - 1, 0) if row["kind"] == "load" and row["strides"] else intro
            idle = 0 if row["minutes"] else idle + 1
            continue
        if row["easy_share"] < m["easy_share_week"]:
            out.append(f"{name}: only {row['easy_share']:.0f}% easy")
        if len(row["hard_days"]) > m["hard_days_max"]:
            out.append(f"{name}: {len(row['hard_days'])} hard days")
        if row["longest"] > row["long_most"] + 1e-6:
            out.append(f"{name}: long {row['longest']:.0f}, at most {row['long_most']:.0f}")
        out += [f"{name}: too much hard work for a {role}" for role in row["too_much"]]
        out += [f"{name}: a {role} without hard work" for role in row["empty"]]
        out += [f"{name}: {f}" for f in row["near_race"]]
        if row["work"] > row["work_most"] + 1e-6:
            out.append(f"{name}: hard work grows to {row['work']:.0f}")
        if row["kind"] == "race" and row["above"]:
            out.append(f"{name}: harder than race pace")
        if idle >= rules["long_window_weeks"]:
            intro = max(intro, m["intro_weeks"])
        idle = 0 if row["minutes"] else idle + 1
        first = intro
        if intro and row["work"]:
            out.append(f"{name}: hard work before {m['intro_weeks']} weeks with strides")
        if row["kind"] == "load" and row["strides"]:
            intro = max(intro - 1, 0)
        for s in week["sessions"]:
            if start is None:
                break
            if start.days and s["day"] not in start.days:
                out.append(f"{name}: {s['day']} is not a day to train")
            if s["role"] != STRENGTH and (row["to_race"], s["day"]) in start.off:
                out.append(f"{name}: a session on {s['day']}, a day without the sport")
        if row["minutes"] > (row["week_most"] or 1e9) + 1e-6:
            out.append(
                f"{name}: the week grows to {row['minutes']:.0f}, at most {row['week_most']:.0f}"
            )
        if start and row["long"] > size["long_to"]:
            out.append(
                f"{name}: long {row['long']:.0f}, longer than the {size['long_to']} minutes asked"
            )
        if start and not week["off"]:
            most = rules["long_week_share"] * row["minutes"] + rules["long_week_slack_minutes"]
            if row["sessions"] > 1 and row["long"] > most + 1e-6:
                out.append(f"{name}: long {row['long']:.0f} of the week of {row['minutes']:.0f}")
            if row["kind"] == "load" and row["sessions"] < min(
                rules["least_runs"], len(start.days) or DAYS_A_WEEK
            ):
                out.append(f"{name}: only {row['sessions']} run")
        if start is None and row["sessions"] != sessions[row["kind"]]:
            out.append(f"{name}: {row['sessions']} sessions")
        if (
            start is None
            and row["kind"] == "load"
            and not first
            and row["to_race"] < usual  # in the weeks before those it can still be too long
            and "key" not in {s["role"] for s in week["sessions"]}
        ):
            out.append(f"{name}: no key session")
        days = [s["day"] for s in week["sessions"] if s["role"] != STRENGTH]
        if len(set(days)) != len(days):
            out.append(f"{name}: two sessions on one day")
    hard = [
        7 * n + d
        for n, row in enumerate(rows)
        for d in sorted({*row["hard_days"], *row["long_days"]})
    ]
    past = 7 * sum(week["past"] for week in template["weeks"])
    for a, b in pairwise(hard):
        if b >= past and 24 * (b - a) < rules["hours_between"]:
            out.append(f"hard days {24 * (b - a)} hours apart in week {b // 7 + 1}")
    for phase in ("base", "build"):
        found = [r for r in rows if r["phase"] == phase]
        minutes = sum(r["minutes"] for r in found)
        share = 100 * (1 - sum(r["work"] for r in found) / minutes) if minutes else 100
        if share < m["easy_share_phase"] and not past:
            out.append(f"{phase}: only {share:.0f}% easy")
    loads = [r["minutes"] for r in rows if r["kind"] == "load"]
    whole = not past and not any(week["off"] for week in template["weeks"])
    enough = kb["goals"][template["goal"]]["enough"]["minutes"]
    long_enough = whole and len(loads) > rules["long_window_weeks"]
    # Who starts below what the goal asks has to grow; few days are a limit the outlook names.
    few = start is not None and 0 < len(start.days) < size["days_min"]
    small = start is not None and not few and (start.week or 0) < enough
    if small and long_enough and max(loads) <= loads[0]:
        out.append("the weeks do not grow")
    if start is None and max(r["long"] for r in rows) < size["long_to"]:
        out.append(f"the longest session is not {size['long_to']} minutes")
    if start is None and not rows[-1]["pace"]:
        out.append("no race pace in the race week")
    return out


# --- the athlete -----------------------------------------------------------------------------


def size_for(kb: dict[str, Any], goal: str, start: Start) -> str:
    """The largest size whose days the athlete has and whose first week they already run;
    the smallest one for everybody else."""
    sizes = kb["goals"][goal]["sizes"]
    order = sorted(sizes, key=lambda s: sizes[s]["week_minutes"][0])
    slack = 1 + kb["rules"]["week_growth"]
    fits = [
        s
        for s in order
        if (not start.days or len(start.days) >= sizes[s]["days_min"])
        and (start.longest or 0) >= sizes[s]["long_from"]
        and (start.week or 0) * slack >= sizes[s]["week_minutes"][0]
    ]
    return fits[-1] if fits else order[0]


def outlook(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> dict[str, Any]:
    """Whether the season brings the athlete to what the goal asks: ``on_course``, ``tight``
    or ``not_enough``, with the reasons as codes and numbers. The goal asks what is
    enough for its distance; a larger size is a choice, not a condition. Weeks that were
    missed just before the race count against it, whatever was reached before them."""
    rows, rules = card(kb, base, template), kb["rules"]
    reasons, worst = [], 1.0
    taper = kb["goals"][template["goal"]]["taper_weeks"] - 1
    for key, wanted in kb["goals"][template["goal"]]["enough"].items():
        most = max(r[key] for r in rows if r["to_race"] <= rules["enough_weeks"])
        if most < wanted:
            reasons.append({"code": key, "reached": round(most), "wanted": wanted})
            worst = min(worst, most / wanted)
    last = [r for r in rows if r["to_race"] <= rules["enough_weeks"]]
    missed = sum(r["minutes"] < rules["missed_share"] * r["usual"] for r in last)
    if missed >= rules["missed_tight"]:
        reasons.append({"code": "missed", "weeks": missed})
        worst = min(worst, rules["tight_share"] if missed < rules["missed_most"] else 0.0)
    start = template["start"]
    if start and (0, start.race_day) in start.off:
        reasons.append({"code": "race_day"})
        worst = 0.0
    if not any(r["key_work"] for r in last if r["to_race"] > taper):
        reasons.append({"code": "no_key"})
        worst = min(worst, rules["tight_share"])
    state = (
        "on_course" if not reasons else "tight" if worst >= rules["tight_share"] else "not_enough"
    )
    return {"state": state, "reasons": reasons}


def start_of(engine: Engine, today: date, sport: str = "run", **chosen: Any) -> Start:
    """Where the athlete is, from what they did: the longest session of the last 30 days and
    the usual week of the last four whole ones. How much threshold work they did is not read
    from the data: it is theirs to say, and without an answer the season starts without it."""
    from vibesynergy.query import recent_start

    monday = recent_start._monday(today)  # pyright: ignore[reportPrivateUsage]
    long = recent_start._longest(  # pyright: ignore[reportPrivateUsage]
        engine, today - timedelta(days=30), today, {sport}
    )
    weeks = recent_start._done(  # pyright: ignore[reportPrivateUsage]
        engine, monday - timedelta(weeks=4), monday - timedelta(days=1), {sport}
    )
    longest = max((w[sport] for w in long.values()), default=0.0)
    week = sum(w[sport] for w in weeks.values()) * 60 / 4
    return Start(longest=longest or None, week=week or None, **chosen)


def days_off(
    limits_found: list[dict[str, Any]], race: date, weeks: int, sport: str = "run"
) -> frozenset[tuple[int, str]]:
    """The days on which a limit of the athlete pauses the sport, as ``Start.off``."""
    from vibesynergy.query import limits

    last = race - timedelta(days=race.weekday())
    return frozenset(
        (left, on)
        for left in range(weeks)
        for n, on in enumerate(DAYS)
        if sport in limits.paused_sports(limits_found, last + timedelta(days=n - 7 * left))
    )
