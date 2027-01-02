"""Plan templates: a whole season from a method and a goal (docs/design/plan-templates.md).

:func:`season` puts the weeks together from the knowledge-base article ``plan-templates``,
counting back from the race; :func:`card` adds each week up from the steps of its workouts;
:func:`faults` names what breaks a rule. A template with a fault is not used.

A template fixes the effort of every step. :func:`measured` gives the workout method in which
an effort is a target in pace, heart rate or power, so one season exists in every measure. The
load comes from the effort, so a workout counts the same in each.

A season that is under way is the same season looked at again: ``done`` holds the weeks
behind the athlete as they went, and :class:`_Level` says what follows safely on them.

Nothing here reads or writes an athlete's plan: who uses it hands over the athlete and what
was done, and stores what comes out.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import partial
from itertools import pairwise
from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import (
    goal_time,
    season_method,
    template_events,
    template_races,
    workout_library,
    workout_method,
    workout_model,
)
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
MISSED = "missed"  # a session of a week behind the athlete that was not done at all
SHOWN = "shown"  # in what was done: hard minutes above the work that counts, for the room only
STRENGTH = "strength"
SWIM_FITS, SWIM_KNOWN = "swim_fits", "swim_known"  # per swim the sizes it comes in (``in_metres``)


@dataclass(frozen=True)
class Plain:
    """The workouts that fill a season of one sport, next to its key sessions."""

    long: str
    long_race: str  # the same with race pace in it
    easy: str
    lively: str  # an easy one with something fast in it, where the sport has that
    test: str
    paced: str  # a key session at race pace
    whole: str = ""  # the long one without a stop, where the sport trains in sets


PLAIN = {
    "run": Plain(
        "run_long", "run_long_race", "run_easy", "run_strides", "run_test", "run_race_blocks"
    ),
    "ride": Plain(
        "ride_long",
        "ride_long_race",
        "ride_endurance",
        "ride_endurance",
        "ride_ftp_test",
        "ride_race_blocks",
    ),
    "swim": Plain(
        "swim_long",
        "swim_long",
        "swim_technique",
        "swim_technique",
        "swim_css_test",
        "swim_race",
        "swim_continuous",
    ),
}
# With a session that is behind the athlete: what was really done, next to ``did`` that holds
# what counts of it. So a season given back as ``done`` is counted from the same values again.
AS_DONE = "as_done"
# In a week with a fixed moment: its sessions at race pace, and those without the moment.
PACED = "paced"
DAYS_A_WEEK = len(DAYS)
LESS_STRENGTH = "less_strength"  # of a block: the strength sessions a week its hours leave
NO_LIGHT = "no_light"  # of a block: the core and mobility its hours leave no room for
MOST_WEEK = "most_week"  # of a block: the minutes a week that fit the athlete's hours
NO_RACE = ""  # the race day of a block without a race (``plan_blocks``)
# The weeks behind the athlete, the first first: each the sessions as they went, or the week
# of a season that was returned (its sessions, and under ``MISSED`` what was not done at all).
Past = Sequence[list[dict[str, Any]] | dict[str, Any]]


def behind(done: Past) -> list[list[dict[str, Any]]]:
    """``done`` as sessions per week. A week of a season that was returned brings what was
    missed in it along, so giving a season back says the same as the first time."""
    return [
        [*week["sessions"], *week.get(MISSED, ())] if isinstance(week, dict) else list(week)
        for week in done
    ]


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


def method_of(kb: dict[str, Any], method: str, sport: str) -> dict[str, Any]:
    """The method for a season of one sport: what it does otherwise there (``by_sport``) goes
    before the rest of it."""
    m = kb["methods"][method]
    return {**m, **m.get("by_sport", {}).get(sport, {})}


def keys_for(m: dict[str, Any], goal: str, g: dict[str, Any]) -> dict[str, Any] | None:
    """The key sessions of a method for a goal: its own, else those of the goal it goes by
    (``keys_of``), else those of the sport."""
    keys = m.get("keys") or {}
    return keys.get(goal) or keys.get(g.get("keys_of")) or keys.get(g["sport"])


def rules_of(kb: dict[str, Any], goal: str) -> dict[str, Any]:
    """The rules of a season for one sport. Running has the general ones; another sport has
    its own growth and first steps, and a goal can have its own again."""
    rules, g = kb["rules"], kb["goals"][goal]
    own = {} if g["sport"] == "run" else rules["by_sport"].get(g["sport"], {})
    return {**rules, **own, **g.get("rules", {})}


def swim_minutes(kb: dict[str, Any], metres: float, css: float | None) -> float:
    """How long a training of so many metres lasts for this swimmer, its rest included."""
    return metres * (css or SWIM_CSS_S_PER_100) * float(kb["swim_time"]["of_css"]) / 60 / 100


def for_swimmer(kb: dict[str, Any], css: float | None) -> dict[str, Any]:
    """``kb`` with its swim goals in minutes for a swimmer of this threshold (seconds per
    100 m; none: the reference pace). A swim goal is written in metres, because a distance
    asks metres; a season is made in minutes, because growth and time are."""
    swims = {k: g for k, g in kb["goals"].items() if g["sport"] == "swim" and g.get("in_metres")}
    if not swims:
        return kb  # none, or in minutes already
    pace = swim_minutes(kb, 1, css)
    to = kb["rules"]["round_minutes"]
    shortest = math.ceil(kb["swim_time"]["least_metres"] * pace / to) * to

    def minutes(metres: Any) -> Any:
        if isinstance(metres, dict):
            return {k: minutes(v) for k, v in metres.items()}
        if isinstance(metres, list):
            return [minutes(x) for x in metres]
        return max(_round(metres * pace, to), shortest)

    goals = dict(kb["goals"])
    first = kb["rules"]["by_sport"]["swim"]
    least = max(shortest + to, first["first_long_minutes"])
    for name, g in swims.items():
        sizes = {}
        for size, z in g["sizes"].items():
            told = {k: minutes(z[k]) for k in ("long_from", "long_to")}
            told |= {f"{k}_minutes": minutes(z[f"{k}_metres"]) for k in ("week", "easy")}
            kept = {k: z[k] for k in z if k not in ("week_metres", "easy_metres")}
            sizes[size] = {**kept, **told}
        enough = {k: v for k, v in g["enough"].items() if k != "week_metres"}
        if "week_metres" in g["enough"]:
            enough["minutes"] = minutes(g["enough"]["week_metres"])
        # The shortest swim there is always fits, or a slow swimmer would never have a first one.
        rules = {
            "first_long_minutes": least,
            "first_week_minutes": max(first["first_week_minutes"], 2 * least),
            **g.get("rules", {}),
        }
        goals[name] = {**g, "in_metres": False, "sizes": sizes, "enough": enough, "rules": rules}
    return {**kb, "goals": goals}


def in_metres(
    method: Method, template: str, params: dict[str, Any], css: float | None = None
) -> dict[str, Any]:
    """The parameters of a workout. A swim that a season knows by its minutes gets the most
    metres that this swimmer swims in them; every other workout keeps what it has. With
    ``unbroken`` no part is longer than that, and of the swims that are about as long it is
    the one with the longest parts."""
    fits = method.settings.get(SWIM_FITS, {})
    if "minutes" not in params or set(params) - {"minutes", "unbroken"} or template not in fits:
        return params
    css = css or SWIM_CSS_S_PER_100
    known: dict[Any, Any] = method.settings[SWIM_KNOWN]
    unbroken = params.get("unbroken", 0)
    key = (template, params["minutes"], css, unbroken)
    if key not in known:
        sizes = known.get((template, css, bool(unbroken)))
        if sizes is None:
            names, rows = fits[template]["params"], list(fits[template]["sizes"])
            if unbroken:
                first, most = fits[template]["first_part"], fits[template]["most_metres"]
                parts = range(first, most // 2 + 1, 100)
                rows += [[n, x] for x in parts for n in range(2, most // x + 1)]
            found = [dict(zip(names, x, strict=True)) for x in rows]
            sizes = []
            for n, x in enumerate(found):
                steps = _pieces(build(method, template, x, css), css=css)
                sizes.append((sum(s * times for _, s, times in steps) / 60, n, x))
            sizes.sort(key=lambda x: x[:2])
            known[template, css, bool(unbroken)] = sizes
        fit = [x for minutes, _, x in sizes if minutes <= params["minutes"] + 1e-6]
        if fit and unbroken:
            fit = [x for x in fit if x["metres"] <= unbroken] or fit[:1]
            near = max(x["reps"] * x["metres"] for x in fit) - fits[template]["near_metres"]
            fit = [x for x in fit if x["reps"] * x["metres"] >= near]
            fit.sort(key=lambda x: (x["metres"], x["reps"]))
        known[key] = fit[-1] if fit else sizes[0][2]
    return known[key]


def long_day(rules: dict[str, Any], sport: str) -> float:
    """From so many minutes a session of ``sport`` makes a long day; a swim never does."""
    return rules.get(f"long_day_{sport}_minutes", math.inf)


# --- effort and measure ----------------------------------------------------------------------


def choose(kb: dict[str, Any], method: str, sport: str, thresholds: Any, wanted: str = "") -> str:
    """The measure for a sport: the athlete's wish, else the method's own order, and in both
    cases only one there is a threshold for. Without any of them the workouts go by feel."""
    basis = method_of(kb, method, sport)["basis"]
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
                easy = kb["measures"][sport]["easy"].get(measure)
                if shift < 0 and measure == "heart_rate" and easy and bounds[0] < easy[0]:
                    bounds = easy  # a goal far slower than likely: an easy run, never less
            target = {"type": TARGET[measure], "low": bounds[0], "high": bounds[1]}
            out[effort] = {"target": target}
        else:
            out[effort] = {"own": True} if found.get("own") else {"rpe": values.get("rpe")}
    return out


def effort(kb: dict[str, Any], name: str, race: str) -> dict[str, Any]:
    """What an effort counts for; race pace differs per race."""
    found = kb["efforts"][name]
    return {**found, **(found.get("at") or {}).get(race, {})}


def _swim_words(kb: dict[str, Any], race: str) -> dict[Any, dict[str, Any]]:
    """Per effort what a step of a swim race's workouts gets: a swim has its target in the
    step itself, so race pace is a zone of its own, and how hard work feels stands with it
    for who has no threshold. Nothing for another race: a triathlon has its own words."""
    table = kb["measures"]["swim"]
    if race not in table.get("race", {}):
        return {}
    feel = {name: {"rpe": x["rpe"]} for name, x in table.items() if "rpe" in x}
    return {**feel, "race": table["race"][race]}


def _felt(kb: dict[str, Any], sport: str, race: str, shift: float) -> Any:
    """How race pace feels: as the race does, or when the goal is much slower than that pace
    (``shift``) as the effort of which the pace is nearest."""
    table = kb["measures"][sport]
    own = table["race"][race]
    if shift >= -kb["goal_time"]["shift_max"]:
        return own["rpe"]
    middle = sum(own["pace"]) / 2 + shift
    known = [x for x in (*table.values(), *table["race"].values()) if "pace" in x and "rpe" in x]
    return min(known, key=lambda x: abs(sum(x["pace"]) / 2 - middle))["rpe"]


def measured(
    kb: dict[str, Any],
    base: Method,
    sport: str,
    measure: str,
    race: str,
    shift: float = 0.0,
    pace: dict[str, Any] | None = None,
) -> Method:
    """The workout method with the templates' workouts, every step in ``measure``. ``pace``:
    what race pace is next to the goal time (``goal_time.paced``); the workouts with race pace
    say so."""
    templates = {**base.templates, **kb["workouts"]}
    told = goal_time.words(kb, pace, measure == "pace")
    paced = _swim_words(kb, race) if sport == "swim" else {}
    for ident, efforts in kb["steps"].items():
        values = templates[ident]
        steps = {
            name: {**step, EFFORT: efforts[name]} if name in efforts else step
            for name, step in {**{key: {} for key in efforts}, **values["steps"]}.items()
        }
        steps = {k: {**s, **paced.get(s.get(EFFORT), {})} for k, s in steps.items()}
        if paced and (words := kb["swim_time"]["words"].get(ident)):
            # Counted as easy, so the athlete reads that it is easy.
            steps["work"] = {**steps["work"], "cue": words["work"], "rpe": words["rpe"]}
            values = {**values, "cue": words["cue"]}
        if told and "race" in efforts.values():
            own = values["cue"]
            values = {**values, "cue": {k: f"{own[k]} {x}" for k, x in told["line"].items()}}
            # Steered by pace, the step has that as its target.
            if "step" in told and measure != "pace":
                steps = {
                    k: {**s, "cue": told["step"]} if s.get(EFFORT) == "race" else s
                    for k, s in steps.items()
                }
        templates[ident] = {**values, "steps": steps}
    table = targets(kb, sport, measure, race, shift)
    if "step" in told and measure != "pace":
        # With how it feels: else the zone of the target speaks, which has another pace.
        table["race"] = {**table["race"], "rpe": _felt(kb, sport, race, shift)}
    table = {name: {**found, "counts": effort(kb, name, race)} for name, found in table.items()}
    settings = {**base.settings, EFFORT: table}
    if "swim_time" in kb:
        settings |= {SWIM_FITS: kb["swim_time"]["fits"], SWIM_KNOWN: {}}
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
    strength_open: bool = False  # the athlete said nothing about strength
    off: frozenset[tuple[int, str]] = frozenset()  # (weeks to the race, day) without the sport
    race_day: str = "sun"
    races: tuple[template_races.Race, ...] = ()  # the other races of the season
    events: template_events.Events = template_events.NONE  # its events and fixed moments
    css: float | None = None  # of a swimmer: the threshold in seconds per 100 m
    calm: bool = False  # begins as easily as from nothing (``_Maker._never_less``)


def _round(value: float, to: int) -> int:
    return int(value / to + 0.5) * to


def safe(recent: float, growth: float, step: float) -> float:
    """The most that safely follows on ``recent``: a share more, or a few minutes when short."""
    return max(recent * (1 + growth), recent + step)


def adapted(
    kb: dict[str, Any],
    method: str,
    goal: str,
    every: int | None = None,
    taper: int | None = None,
    shares: Sequence[float] = (),
    rested: Mapping[int, bool] | None = None,
) -> dict[str, Any]:
    """The knowledge base with the rhythm and the taper the athlete chose for this method and
    goal. ``every``: a recovery week every so many weeks. ``taper``: its weeks, the race week
    included. A shorter one leaves out the first weeks of the template's own; each week more
    comes before them, with the key session and the long one of the first there was and the
    share of a full week in ``shares`` (the season method's, the first week first).
    ``rested``: per week behind, in weeks to the race, whether it was a recovery week."""
    m, g = dict(kb["methods"][method]), dict(kb["goals"][goal])
    if every:
        m["recovery_every"] = every
    if rested:
        m["rested"] = dict(rested)
    own = int(g["taper_weeks"])
    if taper and taper != own:
        g["taper_weeks"] = taper
        if keys := g.get("taper_keys"):
            g["taper_keys"] = [keys[0]] * (taper - own) + keys[max(own - taper, 0) :]
        extra = {f"taper_{left}": taper - 1 - left for left in range(own, taper)}
        more = {k: shares[n] for k, n in extra.items() if n < len(shares)}
        g["week_shares"] = {**more, **g.get("week_shares", {})}
        if long := g.get("long_shares"):
            first = long.get(f"taper_{own - 1}", long["recovery"])
            g["long_shares"] = {**dict.fromkeys(extra, first), **long}
    methods, goals = {**kb["methods"], method: m}, {**kb["goals"], goal: g}
    return {**kb, "methods": methods, "goals": goals}


def _kinds(
    m: dict[str, Any], taper_weeks: int, weeks: int, block: bool = False
) -> list[tuple[int, str, str]]:
    """(weeks to the race, kind, phase) from the first week to the race week. A ``block`` has
    no race: its last week is one like the others."""
    was = m.get("rested", {})  # the weeks behind keep the rhythm they had
    peak_from = taper_weeks + m["peak_weeks"]
    build_from = peak_from + m["build_weeks"]
    out = []
    for left in range(weeks - 1, -1, -1):
        phase = "base" if left >= build_from else "build" if left >= peak_from else "peak"
        if left == 0 and not block:
            out.append((left, "race", "race"))
        elif left < taper_weeks:
            out.append((left, "taper", "taper"))
        elif phase == "peak":
            out.append((left, "peak", "peak"))
        else:
            rest = left % m["recovery_every"] == 0 and left != weeks - 1
            rest = was.get(left, rest and not was.get(left + 1))
            out.append((left, "recovery" if rest else "load", phase))
    return out


Asked = tuple[float, float]  # the most the last weeks asked, and what this week asks


class _Level:
    """What the athlete is good for now in one length: a week, a longest session or the hard
    minutes of a week. Each week it follows from what it was and from what was done, and it
    does not get lower by doing more, in any week.

    Training that was held keeps it, and raises it by the normal step at most. A week that
    was missed, or mostly, leaves a share of what it was: less the longer ago it was held,
    and at least what a month without the sport leaves. The way back is a step of what it
    was a week, counted from what was really done.

    What was done is read against the season from the start (:meth:`asks`): a recovery
    week, a taper or the shorter long run of a weekend that is the ride's asks less than the
    weeks around it, and doing it holds what those reached. What a gap leaves gives no more
    than holding that season does (``stands``).

    ``always``: the first step is there for who never did it (hard work). ``near``: the
    coming week is also no more than a step above the most that was really done in the last
    weeks (a week, a longest session), whatever the weeks before those held and whatever a
    lighter week counted for; that is never less than what a month without the sport leaves.
    ``grid``: what a gap leaves is rounded to this, to the nearest, so a missed week does not
    cost a round step more than its share.

    Who did most of a week but not nearly all of it is between two athletes: the one this
    level follows, and the one who did all that was asked in every week that was mostly
    done (``twin``, who missed the same weeks). What may follow lies evenly between what the
    rule gives each of them (``lift``): from ``held_share`` of a week, where it is this
    level alone, to all of it, where it is the twin."""

    def __init__(
        self,
        start: float | None,
        growth: float,
        step: float,
        r: dict[str, Any],
        first: float = 0,
        always: bool = False,
        near: bool = False,
        grid: int = 0,
        twin: bool = True,
    ) -> None:
        self.levels: list[float] = [] if start is None else [float(start)]
        self.asked: list[float] = list(self.levels)  # what the weeks asked, on all their days
        self.real: list[float] = list(self.levels)  # what the weeks held, as it was done
        self.meant: list[float] = list(self.levels)  # what the plan laid out, week by week
        self.growth, self.step, self.rules, self.first, self.always = growth, step, r, first, always
        self.near, self.grid = near, grid
        self.twin = (
            _Level(start, growth, step, r, first, always, near, grid, False) if twin else None
        )
        self.lift = 0.0  # how far the last week was done between mostly and all of it
        self.shown = float(start or 0.0)  # what the training of the last week itself showed
        self.idle = 0  # weeks on end with nothing at all
        self.stands = self.shown  # what the season from the start stands at

    @property
    def level(self) -> float:
        return self.levels[-1] if self.levels else 0.0

    @property
    def holds(self) -> float:
        """The level as far as the season from the start goes: its lighter weeks are a share
        of this, and of no more than its own weeks reached."""
        return min(self.level, self.stands)

    @property
    def broken(self) -> bool:
        """A month without it: then it starts again with the first steps."""
        return self.idle >= self.rules["long_window_weeks"]

    def most(self) -> float | None:
        """The most the coming week may hold; None when there is nothing to go by yet."""
        own = self._most()
        other = self.twin.most() if self.twin is not None and self.lift else None
        if own is None or other is None:
            return own
        # No more than a step above what the plan laid out in the last weeks; a missed one
        # counts for nothing there.
        step = safe(max(self.meant[-self.rules["long_window_weeks"] :]), self.growth, self.step)
        # The twin did what was asked, the athlete did not: what may follow stays within a step
        # of the most that was really done, however much was asked.
        return max(own, min(own + self.lift * (other - own), step, self._near()))

    def _near(self) -> float:
        """The most a week or a longest session may be after the most that was really done in
        the last weeks; without a bound for the hard minutes."""
        if not self.near:
            return math.inf
        r, top, window = self.rules, max(self.levels), self.rules["long_window_weeks"]
        done = max(self.real[-window:])
        near = max(safe(done, self.growth, self.step), done + r["after_gap_step"] * top)
        # Doing a little after a month away is never worse than doing nothing: what the weeks
        # before that month leave.
        before = reversed(self.real[:-window])
        return max([near, *(_after_gap(r, n) * x for n, x in enumerate(before, window))])

    def _most(self) -> float | None:
        if not self.levels:
            return None
        r, top = self.rules, max(self.levels)
        # At least what somebody starts with, once they did that: a sport would stay away.
        least = self.first if self.always else min(self.first, top)
        up = safe(self.shown, self.growth, self.step)  # as it follows on training for anybody
        back = min(top, self.shown + r["after_gap_step"] * top)  # and on the way back
        # What a gap leaves and the way back give no more than holding the season does.
        most = max(up, min(safe(self.stands, self.growth, self.step), max(back, self.level)))
        return max(min(most, self._near()), least)

    def _whole(self, most: float) -> float:
        """What a week is laid out for when it may hold ``most``."""
        return int((most + 1e-6) / self.grid) * self.grid if self.grid else most

    def asks(self, laid: float) -> Asked:
        """What a week of the season from the start asks on all its days (``laid``), with the
        most its last weeks asked: what that season stands at, and a lighter week is a share
        of. The season as it goes on is read against these."""
        last = self.asked[max(len(self.asked) - self.rules["long_window_weeks"] + 1, 0) :]
        return max([*last, laid]), laid

    def add(self, done: float, asked: Asked | None = None, planned: float | None = None) -> None:
        """What a week held, with nearly all of a session counted as all of it
        (:func:`as_counted`). ``asked``: what :meth:`asks` gave for that week in the season
        from the start; without it the week counts as it is. ``planned``: what the athlete
        was to do that week. A week that asked nothing of this kind says nothing about it."""
        cap = self.most() or 0.0  # what this week was laid out for
        if self.twin is not None:
            low = self.rules["held_share"]
            share = done / planned if planned else 0.0
            lift = min(max((share - low) / (1 - low), 0.0), 1.0)
            other = done
            most = self.twin.most()
            if lift and asked and most is not None:
                # What the twin was asked: the season's own week, as far as the twin may go.
                other = max(done, min(asked[1], self._whole(most)))
            self.twin.add(other, asked)
            self.lift = lift
        stands, laid = asked or (math.inf, math.inf)
        self.asked.append(laid if asked else done)
        self.real.append(float(done))
        # What the plan laid out for the week, and no more than the season's own week as far
        # as it went. A week that was missed altogether keeps its place and counts for
        # nothing: the window is the last calendar weeks.
        most = (min(asked[1], self._whole(cap)) if asked else done) if done else 0.0
        self.meant.append(float(most if planned is None else min(most, max(done, planned))))
        if not self.levels:
            self.levels, self.shown, self.stands = [float(done)], float(done), stands
            return
        if not laid:
            # Nothing was asked, so nothing was missed. What the season itself let go of
            # for a month it does not go on from, and neither does the athlete.
            self.stands, self.shown = stands, min(self.shown, stands)
            return
        r, was = self.rules, self.level
        self.stands = stands
        worth = done * stands / laid if asked else done  # in the measure of a load week
        self.shown = min(worth, cap)
        # Who does most of a week can get that week again, or the plan would shrink for ever.
        again = min(was, stands, worth / r["held_share"])
        left = [_after_gap(r, n) * x for n, x in enumerate(reversed(self.levels), 1)]
        if self.grid:
            left = [float(_round(x, self.grid)) for x in left]
        self.levels.append(max(self.shown, again, *left))
        self.idle = 0 if done else self.idle + 1


def _after_gap(rules: dict[str, Any], weeks: int) -> float:
    """What so many missed weeks leave of what somebody was good for: ``after_gap_shares`` in
    the first weeks, ``after_break_share`` after a month, and that share again for every
    month after it. A week of long ago says less and less."""
    shares = rules["after_gap_shares"]
    if weeks <= len(shares):
        return shares[weeks - 1]
    return rules["after_break_share"] ** (weeks / rules["long_window_weeks"])


def counted(rules: dict[str, Any], done: float, planned: float) -> float:
    """What counts of ``done`` when ``planned`` was asked: from ``done_share`` of it on it
    counts as all of it, since nobody trains to the minute. Below ``held_share`` it counts as
    it is, and in between it rises evenly, so a minute more is never worth less."""
    low, high = rules["held_share"], rules["done_share"]
    if planned <= 0 or done >= planned:
        return done
    share = done / planned
    if share <= low:
        return done
    return planned * min(low + (share - low) * (1 - low) / (high - low), 1.0)


def from_nothing(start: Start | None) -> bool:
    """Whether the athlete said, or the archive shows, that they do not do the sport at all:
    a zero, which is something else than a start that was not given."""
    return start is not None and start.longest == 0 and not start.week


def _recent(rules: dict[str, Any], what: str, start: float | None) -> _Level:
    growth, step = rules[f"{what}_growth"], rules[f"{what}_step_minutes"]
    grid = rules["round_minutes"] if what == "long" else 0
    return _Level(start, growth, step, rules, rules[f"first_{what}_minutes"], near=True, grid=grid)


def _hard_work(rules: dict[str, Any], start: float | None) -> _Level:
    """The minutes above easy of a week. ``start``: the most in one session so far; None for
    a template, whose first weeks are its own."""
    return _Level(start, 0.0, rules["hard_step_minutes"], rules, rules["hard_first_minutes"], True)


def _length(what: str, found: list[dict[str, float]]) -> float:
    """A length of a week from what its sessions hold: the week, the longest, the hard work."""
    if what == "long":
        return max((x["minutes"] for x in found), default=0.0)
    return sum(x["minutes" if what == "week" else "work"] for x in found)


def _asks(
    method: Method,
    sessions: list[dict[str, Any]],
    levels: dict[str, _Level],
    css: float | None = None,
) -> dict[str, Any]:
    """What a week asks on all its days (``sessions``: also those a limit took out), per
    length, with what the season stands at (:meth:`_Level.asks`)."""
    whole = [_session(method, s, css) for s in sessions]
    return {what: level.asks(_length(what, whole)) for what, level in levels.items()}


def planned(method: Method, s: dict[str, Any], css: float | None = None) -> dict[str, float]:
    """What a session was to hold: for one that is behind the athlete what it held as planned
    (``planned``, or its own steps); what was done besides the plan was not asked."""
    if "planned" in s:
        return s["planned"]
    if "did" not in s:
        return _session(method, s, css)
    try:
        return _session(method, {k: v for k, v in s.items() if k != "did"}, css)
    except (ValueError, KeyError, TypeError, LookupError):
        return dict.fromkeys(s["did"], 0.0)


def as_counted(
    rules: dict[str, Any], method: Method, s: dict[str, Any], css: float | None = None
) -> dict[str, Any]:
    """A session that is behind the athlete, with what counts of what was done in it
    (:func:`counted`, for all it holds): nearly all of a session is the session. Its minutes,
    its hard work, its race pace and the metres of a swim are read like that everywhere.
    What was really done stays with it (``AS_DONE``), so counting it twice changes nothing."""
    if "did" not in s or s["role"] == STRENGTH:
        return s  # strength is no endurance: its row stays as it is
    was = planned(method, s, css)

    def count(raw: dict[str, float]) -> dict[str, float]:
        return {k: counted(rules, v, was.get(k, 0.0)) for k, v in raw.items()}

    # Counted before, and ``did`` still is what came of it: count from the same values, or
    # every round would lift it further. A ``did`` that was changed since is the new truth.
    raw = s.get(AS_DONE)
    if raw is None or count(raw) != s["did"]:
        raw = s["did"]
    return {**s, "did": count(raw), AS_DONE: raw}


def _most(level: _Level) -> float:
    most = level.most()
    return math.inf if most is None else most


def known(rules: dict[str, Any], start: Start) -> Start:
    """``start`` with what is not known, was nothing or was less than the first steps of
    someone who starts, filled in; never the first week of a template that asks more."""
    # A little training gives no less than none: the first steps are there for everybody.
    longest = max(start.longest or 0, rules["first_long_minutes"])
    week = max(start.week or 0, start.longest or 0, rules["first_week_minutes"])
    return replace(start, longest=longest, week=week)


def check_weeks(weeks: int | None) -> None:
    if weeks is not None and weeks < 1:
        raise Unknown("there is no week left before the race")


class _Growth:
    """A length that grows evenly over the load weeks to its target, and never faster than
    what follows safely on the last weeks."""

    def __init__(self, start: float, top: float, loads: int, recent: _Level) -> None:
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


def _gap(a: str, b: str | None) -> int:
    """The days between two days of a week that comes again; ``b`` None: nothing to keep from."""
    if b is None:
        return DAYS_A_WEEK
    d = (DAYS.index(a) - DAYS.index(b)) % 7
    return min(d, 7 - d)


def layout(
    m: dict[str, Any], rules: dict[str, Any], start: Start, count: int, two: bool = False
) -> dict[str, Any]:
    """Which day holds what: the hard days with the room they need between them and the long
    session, on the method's own days when the athlete has those. ``key`` or ``second`` is
    None when no day has the room. Without days of the athlete: the method's first ``count``.
    ``two``: the season has second key sessions, so a long day the athlete did not choose moves
    to the other day of the weekend when only that leaves room for one."""
    if two and not start.long_day:
        found = [
            layout(m, rules, replace(start, long_day=d), count)
            for d in (m["week"]["long"], "sat", "sun")
            if d in (start.days or (m["week"]["long"],))
        ]
        return next((x for x in found if x["second"]), layout(m, rules, start, count))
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


def _days_for(
    m: dict[str, Any], rules: dict[str, Any], start: Start, count: int, two: bool
) -> tuple[str, ...]:
    """The training days of who can train on any day but wishes a day for the long session:
    the usual ones (of the size, else of the method), moved along with it when it is none of
    them. So the wish counts and the hard days keep the room they had."""
    usual = layout(m, rules, replace(start, long_day=""), count, two)
    if start.long_day in usual["days"]:
        return start.days
    by = DAYS.index(start.long_day) - DAYS.index(usual["long"])
    return tuple(DAYS[(DAYS.index(d) + by) % len(DAYS)] for d in usual["days"])


def _row(day: str, role: str, rank: int, ident: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"day": day, "role": role, "rank": rank, "template": ident, "params": params}


def _lighter(
    entry: list[Any] | None,
    blocks: list[int] | None,
    second: list[Any] | None,
    both: bool = False,
) -> Iterator[tuple[list[Any] | None, list[int] | None, list[Any] | None]]:
    """The hard work of a week, and then ever less of it for a week that is too small: first
    the second key session goes, then a repeat of the key session and of the race pace in
    turn, and in the end there is none. ``both``: the two key sessions get shorter together
    before the second one goes, as long as they hold at least the work of the first alone."""
    yield entry, blocks, second
    if both and entry and second and len(entry) > 2:
        one, two = entry, second
        while one[1] > 2 or two[1] > 2:
            if two[1] > 2:
                two = [two[0], two[1] - 1, two[2]]
            else:
                one = [one[0], one[1] - 1, one[2]]
            if one[1] * one[2] + two[1] * two[2] < entry[1] * entry[2]:
                break
            yield one, blocks, two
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
    return race_day != NO_RACE and DAYS.index(race_day) <= DAYS.index("wed")


def to_race(left: int, day: str, race_day: str) -> int:
    """The days from ``day``, so many weeks before the race week, to the race; without one,
    to the day after the last week."""
    race = DAYS_A_WEEK if race_day == NO_RACE else DAYS.index(race_day)
    return DAYS_A_WEEK * left + race - DAYS.index(day)


def near_race(left: int, day: str, race_day: str, rules: dict[str, Any]) -> bool:
    """Whether a day lies so short before the race that it holds no hard work or strength."""
    return race_day != NO_RACE and 0 <= 24 * to_race(left, day, race_day) < rules["hours_between"]


def _has_room(
    day: str,
    left: int,
    before: int | None,
    race_day: str,
    rules: dict[str, Any],
    closed: frozenset[str] = frozenset(),
) -> bool:
    """Whether a hard day fits here: long enough after the last hard or long day of the week
    before (``before``), long enough before the race, and none of the days another race asks
    (``closed``)."""
    if day in closed:
        return False
    since = math.inf if before is None else DAYS.index(day) + 7 - before
    return 24 * since >= rules["hours_between"] and not near_race(left, day, race_day, rules)


def _this_week(
    day: dict[str, Any],
    left: int,
    before: int | None,
    race_day: str,
    rules: dict[str, Any],
    closed: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """The layout for one week. A key session without room after the week before or before the
    race goes to the nearest day that has it; without such a day there is none."""

    def fits(d: str) -> bool:
        return _has_room(d, left, before, race_day, rules, closed)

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
    if key != day["key"] and day["key"] in day["days"]:
        easy.insert(0, day["key"])
    strong = [d for d in (key, second) if d] if key != day["key"] else day["strength"]
    strong = strong or [d for d in day["days"] if d != day["long"]][:2]
    strong = [d for d in strong if not near_race(left, d, race_day, rules)]
    return {**day, "key": key, "second": second, "easy": easy, "strength": strong}


def _around(
    day: dict[str, Any],
    near: template_races.Week,
    sport: str,
    fits: Callable[[str, frozenset[str]], bool],
    rules: dict[str, Any],
    second_too: bool = False,
    far: Collection[str] = (),
    chosen: bool = False,
) -> dict[str, Any]:
    """The layout for a week with or next to another race: nothing on the race day, and no hard
    work or long session on the days around it. A race that is a training is the key session of
    its week, and the long session then takes a free day; in the week of a B race nothing moves
    to another day, so the week gets lighter.

    A day away and a moment of the sport itself ask the same: the key and the long session take
    another day, and an easy one takes theirs. ``second_too``: this week has a second key
    session, and a hard moment takes the place of that one. ``far``: the days of the moments
    that are a long day themselves; the long session is not next to one when it can be."""
    room = -(-rules["hours_between"] // 24)
    days = [d for d in day["days"] if d not in near.shut]
    key = None if near.takes_key(sport) and not second_too else day["key"]
    key = None if near.stays and key in near.closed else key
    second = None if near.races or near.takes_key(sport) else day["second"]
    long = day["long"] if day["long"] in days else None
    busy = near.busy(sport)
    must = day["long"] in near.no_long | busy
    # A day the athlete chose for it (``chosen``) stays.
    beside = long and not chosen and any(_gap(long, d) < room for d in far)
    free = [d for d in days if fits(d, near.no_long | busy)] if must or beside else []
    apart = [d for d in free if key is None or _gap(d, key) >= room]
    alone = [d for d in apart if all(_gap(d, x) >= room for x in far)]
    if (must or alone) and not near.stays:
        # The long session matters most: without a day beside the key session it takes that one.
        long = next(iter(reversed(alone or apart or free)), long)
        if key and long and _gap(key, long) < room:
            other = [d for d in days if fits(d, near.closed | busy) and _gap(d, long) >= room]
            key = min(other, key=lambda d: (_gap(d, key), DAYS.index(d)), default=None)
        second = second if second and long and _gap(second, long) >= room else None
    if long in near.eased:  # no other day for it: that day has an easy one
        long = None
    easy = [d for d in day["easy"] if d in days and d not in (long, key)]
    if long != day["long"] and day["long"] in days:
        # An easy session takes the day the long one left: what a day away costs is gone.
        easy = [day["long"] if d == long else d for d in day["easy"] if d != key]
        easy = [d for d in dict.fromkeys(easy) if d in days]
    easy += [d for d in days if d not in (*easy, long, key)]
    strong = [d for d in day["strength"] if d in days and d not in near.away]
    return {
        **day,
        "days": days,
        "long": long,
        "key": key,
        "second": second,
        "easy": easy,
        "strength": strong or [d for d in days if d != long and d not in near.away][:2],
    }


def _beside(
    method: Method,
    entry: list[Any],
    long: int,
    room: float,
    low: int,
    to: int,
    paces: Callable[[int], bool],
) -> int:
    """The long run of a week with a key session and the athlete's own moments, which leave
    ``room`` minutes: as much shorter as the key session asks, down to an easy run and never
    so short that it holds less race pace (``paces``). As it is when the key session has no
    room even so."""
    least, whole = (
        _minutes(method, *_key([entry[0], reps, *entry[2:]] if len(entry) > 1 else entry))
        for reps in ((min(entry[1], 2), entry[1]) if len(entry) > 1 else (0, 0))
    )
    if low + least > room + 1e-6:
        return long
    short = long
    while short - to >= low and short + whole > room + 1e-6 and paces(short - to):
        short -= to
    return short


def _longer_runs(
    wanted: float, long: int, runs: int, on_days: int, top: int, to: int
) -> tuple[int, int]:
    """How often to run in a recovery week of ``wanted`` minutes and how long an easy run may
    be, when the usual number of runs of at most ``top`` minutes does not hold it."""
    while runs < on_days and top + (runs - 1) * long < wanted:
        runs += 1
    return runs, max(top, min(_round(wanted / min(on_days, runs), to), long))


def _before_race(
    day: dict[str, Any],
    before: int | None,
    race_day: str,
    rules: dict[str, Any],
    closed: frozenset[str] = frozenset(),
) -> str | None:
    """The day of the last session with race pace: its own, or the last with enough room."""
    last = DAYS.index(race_day)
    fits = [d for d in day["days"] if DAYS.index(d) < last]
    fits = [d for d in fits if _has_room(d, 0, before, race_day, rules, closed)]
    return day["key"] if day["key"] in fits else fits[-1] if fits else None


def _test_day(
    day: dict[str, Any],
    left: int,
    before: int | None,
    start: Start,
    rules: dict[str, Any],
    closed: frozenset[str] = frozenset(),
) -> str | None:
    """The day of a test: the method's own, or another with room when that one is taken out."""
    room = -(-rules["hours_between"] // 24)
    own = [d for d in (day["second"], day["key"]) if d]
    free = [d for d in day["days"] if d not in own and _gap(d, day["long"]) >= room]
    own, free = (
        [d for d in found if _has_room(d, left, before, start.race_day, rules, closed)]
        for found in (own, free)
    )
    fits = [d for d in (*own, *free) if (left, d) not in start.off]
    return next(iter(fits or own), None)


def count_race_pace(
    plain: list[dict[str, Any]],
    weeks: list[dict[str, Any]],
    near_of: Callable[[int], template_races.Week],
    paced: Callable[[dict[str, Any]], bool],
) -> None:
    """Notes in every week to come with a fixed moment (``PACED``) how many sessions at race
    pace it has, and how many the same week without the moment (``plain``)."""
    for was, now in zip(plain, weeks, strict=True):
        near = near_of(now["to_race"])
        if near.moments and not (now["past"] or near.races or near.away):
            now[PACED] = [sum(map(paced, x["sessions"])) for x in (now, was)]


def race_pace_left(
    template: dict[str, Any], rules: dict[str, Any], share: float
) -> tuple[list[dict[str, Any]], float]:
    """The reason when the fixed moments leave too little race pace in the last weeks, and how
    much is left of it. The work of the race itself is no other hard work; one session that had
    no room is tight (``share``)."""
    found = [w.get(PACED) for w in template["weeks"] if w["to_race"] <= rules["enough_weeks"]]
    held, asked = (sum(x[n] for x in found if x) for n in (0, 1))
    if held >= asked:
        return [], 1.0
    few = held and asked - held < rules["missed_tight"]
    reason = {"code": "race_pace", "reached": held, "wanted": asked}
    return [reason], share if few else held / asked


def _at_race_pace(method: Method, entry: list[Any]) -> bool:
    """Whether a key session is the work of the race itself, and not hard work in general."""
    ident, params = _key(entry)
    return _session(method, {"template": ident, "params": params})["pace"] > 0


def _key(entry: list[Any]) -> tuple[str, dict[str, Any]]:
    length = "metres" if entry[0].startswith("swim_") else "work_min"
    return entry[0], {"reps": entry[1], length: entry[2]} if len(entry) > 1 else {}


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


def whole_minutes(method: Method, metres: float, css: float | None) -> float:
    """How long the session lasts in which a swimmer swims so many metres without a stop."""
    return _minutes(method, PLAIN["swim"].whole, {"hundreds": math.ceil(metres / 100)}, css)


def _wanted(m: dict[str, Any], start: Start, entry: list[Any]) -> list[Any]:
    """``entry``, or what takes its place when the athlete never wants that workout."""
    seen = set()
    while entry[0] in start.never and entry[0] in m["instead"] and entry[0] not in seen:
        seen.add(entry[0])
        entry = m["instead"][entry[0]]
    return entry


def _entry(rungs: list[Any], quality: float | None, css: float | None = None) -> list[Any]:
    """The ladder from the rung that follows on what the athlete did: with more minutes at
    threshold in one session than a rung asks, that rung is behind them."""

    def minutes(r: list[Any]) -> float:
        swim = r[0].startswith("swim_")
        return r[1] * r[2] * ((css or SWIM_CSS_S_PER_100) / 6000 if swim else 1)

    at = sum(1 for r in rungs if quality and minutes(r) < quality)
    return rungs[min(at, len(rungs) - 1) :]


def _too_much(m: dict[str, Any], s: dict[str, Any], x: dict[str, float], week: float) -> bool:
    """Too much race pace for this long session, or a test too large for its week."""
    if s["role"] == "long":
        return x["work"] > x["minutes"] * m["long_race_share"] + 1e-6
    return s["role"] == "test" and x["work"] > week * m["test_share_max"] + 1e-6


def _minutes(
    method: Method, template: str, params: dict[str, Any], css: float | None = None
) -> int:
    steps = build(method, template, params, css)
    return round(sum(s * n for _, s, n in _pieces(steps, css=css)) / 60)


def _paced(
    method: Method, ident: str, long: int, blocks: list[int] | None, share: float
) -> list[int] | None:
    """The race pace that fits in a long session of this length: fewer repeats, or none."""
    while blocks:
        params = {"minutes": long, "reps": blocks[0], "work_min": blocks[1]}
        try:
            found = _session(method, {"template": ident, "params": params})
        except ValueError:  # there is no room left for the easy part
            found = None
        if found and found["work"] <= found["minutes"] * share + 1e-6:
            return blocks
        blocks = [blocks[0] - 1, blocks[1]] if blocks[0] > 1 else None
    return None


def _half(
    method: Method,
    sessions: list[dict[str, Any]],
    rules: dict[str, Any],
    paced: float,
    plain: Plain,
    raced: float = 0.0,
    css: float | None = None,
) -> None:
    """Makes the long run (the first of ``sessions``) no longer than its part of the week that
    came out; what a small week could not hold is no reason for a longer long run. ``raced``:
    the minutes of a race that is a training of that week."""
    share, slack = rules["long_week_share"], rules["long_week_slack_minutes"]
    long, to = sessions[0]["params"], rules["round_minutes"]
    rest = raced + sum(_session(method, s, css)["minutes"] for s in sessions[1:])
    most = int(((share * rest + slack) / (1 - share) + 1e-6) / to) * to
    if long["minutes"] <= most:
        return
    blocks = [long["reps"], long["work_min"]] if "reps" in long else None
    blocks = _paced(method, plain.long_race, most, blocks, paced)
    params = {"reps": blocks[0], "work_min": blocks[1]} if blocks else {}
    ident = plain.long_race if blocks else plain.long
    if sessions[0]["template"] == plain.whole:
        ident = plain.whole
    if "unbroken" in long:
        params["unbroken"] = long["unbroken"]
    sessions[0].update(template=ident, params={"minutes": most, **params})


def _settle(
    week: Callable[..., tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    choices: list[Any],
    given: tuple[Any, ...],
    read: Callable[[dict[str, Any]], dict[str, float]],
    m: dict[str, Any],
    of: tuple[Any, ...],
    off: Any,
    laid: Any = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """The heaviest of ``choices`` for a week that fits, without the days in ``off``. ``laid``:
    the week on all its days with its choice; nothing gets heavier than it was in that.
    ``given``: what ``week`` needs to know; ``read``: what a session holds. ``of``: whether the
    rules hold here already, the easy share, and the most of a session, the week and hard work."""
    strict, easy_share, cap, room, hard_work, limit = of
    sessions: list[dict[str, Any]] = []
    lost: list[dict[str, Any]] = []
    at = 0
    for at in range(laid[2] if laid else 0, len(choices)):
        try:
            sessions, lost = week(*choices[at], given, off)
            if laid:
                _as_laid(sessions, laid[0])
            found = [read(s) for s in sessions]
        except ValueError:  # the blocks do not fit in the long session
            continue
        total = sum(x["minutes"] for x in found)
        over = any(
            x["minutes"] > cap + 1e-6
            for s, x in zip(sessions, found, strict=True)
            if s["role"] != template_events.FIXED
        )
        if not strict and not over:
            break  # the rest of it is what the check reads
        over = over or (room and total > room + 1e-6)
        over = over or any(_too_much(m, s, x, total) for s, x in zip(sessions, found, strict=True))
        above = sum(x["work"] for x in found)
        most = min(_most(hard_work), limit["work" if laid else "laid"] if limit else math.inf)
        least = _easy_share(m, easy_share, total)
        hard = 100 * above > total * (100 - least) or above > most + 1e-6
        if not hard and not over:
            break
    return sessions, lost, at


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
    that and from the same season, so who did what was planned, or nearly all of it, keeps
    every week as it was. No week to come holds more than the same week of the season from
    the start, in its minutes, its longest session or its hard work, and every week keeps
    its kind: a recovery week stays one, also on the way back."""
    check_weeks(weeks)
    done = behind(done)
    kb = for_swimmer(kb, start.css if start else None)
    which = (kb, base, method, goal, size, weeks)
    plain = first = None
    if start and (start.races or start.events != template_events.NONE):
        # The same season without them: what they cost is read from it.
        alone = replace(start, races=(), events=template_events.NONE)
        plain = _season(which, alone)
        first = _season(which, start, alone=plain) if done else None
        plain = _season(which, alone, done, plain) if done else plain
    elif done:
        first = _season(which, start)
    return _season(which, start, done, first, plain)


def _season(
    which: tuple[dict[str, Any], Method, str, str, str, int | None],
    start: Start | None,
    done: Sequence[list[dict[str, Any]]] = (),
    first_plan: dict[str, Any] | None = None,
    alone: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """:func:`season`, with what it is held against: ``first_plan``, the season from the
    start, for a season under way, and ``alone``, the same season without the other races."""
    kb, base, method, goal, size, weeks = which
    css = start.css if start else None
    try:
        g = kb["goals"][goal]
        m, plain = method_of(kb, method, g["sport"]), PLAIN[g["sport"]]
        z = g["sizes"][size]
        keys = (keys_for(m, goal, g) or {})[size]
    except KeyError as exc:
        raise Unknown(f"no template for {method}, {goal}, {size}: {exc}") from exc
    template, start = start is None, start or Start(quality=z.get("quality", 1))
    block = bool(g.get("block"))
    if block:
        start = replace(start, race_day=NO_RACE)
    any_day = not start.days
    start = replace(start, days=start.days or tuple(z.get("days") or ()))
    rules = rules_of(kb, goal)
    # How the season began, also for a plan under way: that is what its length is judged by.
    nothing = not template and from_nothing(start)
    if not template:
        start = known(rules, start)
        # Room for the least runs a week, or one run a week is all there ever is.
        least = min(rules["least_runs"], len(start.days) or DAYS_A_WEEK)
        start = replace(start, week=max(start.week or 0, least * rules["first_long_minutes"]))
    every, easy_minutes = (z.get(x) or m[x] for x in ("sessions", "easy_minutes"))
    pairs = "second_week_share" in rules  # the sports that promise two key sessions a week
    # A second key session in the build, or in the base alone.
    two = pairs and bool(keys["second"] or keys.get("second_base"))
    if any_day and start.long_day:
        start = replace(start, days=_days_for(m, rules, start, every["load"], two))
    day = layout(m, rules, start, every["load"], two)
    long_race = _long_race(kb, method, goal, size)
    any_measure = measured(kb, base, g["sport"], FEEL, g["race"])

    def read(s: dict[str, Any]) -> dict[str, float]:
        return _session(any_measure, s, css)

    skipped = [[s for s in week if s.get(MISSED)] for week in done]  # asked, and not done
    done = [
        [as_counted(rules, any_measure, s, css) for s in week if not s.get(MISSED)] for week in done
    ]
    usual = g.get("weeks", m["weeks"])
    kinds = _kinds(m, g["taper_weeks"], weeks or usual, block)
    tests = m.get("goal_tests", {}).get(goal, g.get("tests", m["tests"]))
    kinds, tests = template_events.rhythm(kinds, start, m, tests)
    if block:  # it ends calm with its test, also when a week off moved the rhythm
        kinds, tests = [*kinds[:-1], (0, "recovery", kinds[-1][2])], m["tests"]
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
    if g.get(MOST_WEEK):  # a block has no goal that asks more than the athlete's time
        first, high = min(first, g[MOST_WEEK]), min(high, g[MOST_WEEK])
    long_to = z["long_to"]
    if g.get("level") and not template:  # staying fit holds what there is, once that is enough
        high = min(high, max(first, g["enough"]["minutes"] + rules["round_minutes"]))
        long_to = min(long_to, max(longest, _round(high * g["long_share"], rules["round_minutes"])))
    longs = _Growth(longest, long_to, loads, _recent(rules, "long", known_long))
    weekly = _Growth(first, high, loads - template, _recent(rules, "week", start.week))
    weekly.done = -int(template)  # the template's first week is its own start
    intro = 0 if start.quality else m["intro_weeks"]
    easy_first = _calm_weeks(rules) if nothing or start.calm else 0
    ran: list[bool] = []  # per week: was there any running
    hard_work = _hard_work(rules, None if template else start.quality or 0)
    ladder = {
        "base": _Ladder(
            # Every form of a block that stays level has its turn, whatever was done before.
            _entry(keys["base"], None if g.get("level") else start.quality, css),
            per_phase["base"] - intro,
            m,
            start,
        ),
        "build": _Ladder(keys["build"], per_phase["build"], m, start),
    }
    long_from = long_day(rules, g["sport"])
    easy_share = max(m["easy_share_week"], m["easy_share_phase"])
    busy = max((start.week or 0) / high, 1.0)  # who already runs more than this size keeps it
    seconds, turn = {"base": 0, "build": 0}, 0
    easy_load = kb["efforts"]["easy"]["load"]
    # Who swims long already has swum a part of that without a stop.
    swum = 0.0
    if plain.whole and start.longest:
        swum = start.longest / swim_minutes(kb, 1, css) * kb["swim_time"]["unbroken_share"]
    full: list[float] = []  # the minutes of the load weeks as the plan has them
    out: list[dict[str, Any]] = []
    before: int | None = None  # the last hard or long day of the week before
    usual_day = day

    def week(
        entry: list[Any] | None,
        blocks: list[int] | None,
        second: list[Any] | None,
        of: tuple[Any, ...],
        off: Any,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The endurance sessions of this week, and those on a day without the sport."""
        left, kind, long, wanted, room, low, top, on, role, short, to, day, whole, parts = of[:14]
        near, fixed = of[14:]
        sessions: list[dict[str, Any]] = []

        def add(role: str, on: str, ident: str, params: dict[str, Any], rank: int) -> None:
            sessions.append(_row(on, role, rank, ident, params))

        if blocks:
            params = {"minutes": long, "reps": blocks[0], "work_min": blocks[1]}
            add("long", day["long"], plain.long_race, params, 1)
        elif long:
            ident = plain.whole if whole else plain.long
            add("long", day["long"], ident, {"minutes": long, **parts}, 1)
        if on and entry:
            add(role, on, *_key(entry), 2)
        elif on:
            add("easy", on, plain.lively, {"minutes": short}, 2)
        if second:
            add("key", day["second"], *_key(second), 4)
        used = sum(_minutes(any_measure, s["template"], s["params"], css) for s in sessions)
        used += sum(s["did"]["minutes"] for s in fixed)
        if room and used > room and sessions and sessions[-1]["template"] == plain.lively:
            used -= short  # just back, or just started: the long session alone is enough
            sessions.pop()
        often = min(every["recovery"], len(day["days"]))
        lack = often - len(sessions) - len(fixed)
        if start.week and room and kind == "load" and long and not blocks and lack > 0:
            # Never fewer runs than in a recovery week: rather a shorter long run, as long
            # as it keeps an even share of the week.
            # Counted in what it really takes: a swim lasts a little less than its minutes.
            less, ident = long, sessions[0]["template"]
            even = day["room"] / often  # the same whether the plan is looked at again or not
            rest = used - _minutes(any_measure, ident, sessions[0]["params"], css)
            while used + lack * low > room and less - to >= even:
                less -= to
                used = rest + _minutes(any_measure, ident, {"minutes": less, **parts}, css)
            if used + lack * low <= room and less >= even:
                sessions[0]["params"] = {"minutes": less, **parts}
                wanted = max(wanted, used + lack * low)
            else:
                used = rest + _minutes(any_measure, ident, sessions[0]["params"], css)
        taken = {s["day"] for s in (*sessions, *fixed)}
        free = [d for d in day["easy"] if d not in taken]
        if kind == "recovery" and day["key"] and day["key"] not in taken:
            free.append(day["key"])  # a test has its own day; without one this is an easy day
        if kind == "race":
            free = [d for d in free if DAYS.index(d) < DAYS.index(start.race_day)]
        count = len(sessions) + len(fixed)
        most = min(day["runs"], len({*day["days"], *taken})) - count
        if fixed and most <= 0 and wanted - used + 1e-6 >= low:
            # A moment shorter than the easy one it stands for: one more holds what it leaves, or
            # the week shrinks and the long one with it.
            most = 1
        free, least = free[: max(most, 0)], low
        if start.week:  # a small week has fewer sessions, not shorter ones
            fits = max(int((wanted - used) / low + 0.5), 0)
            shortest = min(low, easy_minutes["race"][0])
            spare = (wanted if room is None else room) - used + 1e-6
            if fixed and kind == "load" and fits <= 1 and shortest <= spare < low:
                # Beside the athlete's own moments the shortest there is, or the week stays
                # behind by less than an easy one, every week again, and the long one with it.
                fits, least = 1, shortest
            free = free[:fits]
        each = least

        def length(on: str) -> int:
            """The day before a B race holds the shortest there is."""
            return min(each, easy_minutes["race"][0]) if on in near.eve else each

        while free:
            each = min(max(_round((wanted - used) / len(free), to), least), top)
            while room and each - to >= least and used + sum(map(length, free)) > room + 1e-6:
                each -= to
            if not room or used + sum(map(length, free)) <= room + 1e-6:
                break
            free.pop()  # and the others may be longer for it
        for i, on in enumerate(free):
            add("easy", on, plain.easy, {"minutes": length(on)}, 3 if i == 0 else 6)
        lively = [s for s in sessions if s["template"] == plain.lively]
        if start.week and lively and not free:
            # Too little left for one more run: this one takes it, or the week never grows.
            # Its own room, not what is added: a swim lasts a little less than its minutes.
            rest = used - _minutes(any_measure, plain.lively, lively[0]["params"], css)
            spare = min(wanted, wanted if room is None else room) - rest + 1e-6
            more = min(int(spare / to) * to, top, long)
            lively[0]["params"] = {"minutes": max(short, more)}
        if start.week and long and len(sessions) + len(fixed) > 1:
            held = [*sessions, *fixed]
            raced = near.raced(g["sport"])
            _half(any_measure, held, rules, m["long_race_share"], plain, raced, css)
        sessions += fixed
        return (
            [s for s in sessions if (left, s["day"]) not in off],
            [s for s in sessions if (left, s["day"]) in off],
        )

    for left, kind, phase in kinds:
        to, room = rules["round_minutes"], weekly.recent.most()
        near = template_events.week(start, left)
        # After a long race too: first an easy week, without one fast step.
        calm = sum(ran) < easy_first or near.after_long is not None
        back = longs.recent.broken or weekly.recent.broken
        if back:
            intro = max(intro, m["intro_weeks"])
        if kind == "load":
            wanted: float = float(weekly.load(1))
            long = longs.load(to)
        else:
            own = f"{kind}_{left}"  # a taper of more weeks can have a share for each
            wanted = weekly.last * shares.get(own, shares[kind])
            if kind == "recovery" and full and rules.get("recovery_of_weeks"):
                wanted = max(full[-3:]) * shares[kind]
            share = (
                g["long"].get("recovery_share", m["recovery_long_share"])
                if kind == "recovery"
                else g["long"].get(f"{own}_share", g["long"].get(f"{kind}_share", 0))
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
        fixed = [s for s in template_events.rows(near, easy_load) if s["sport"] == g["sport"]]
        held = sum(s["did"]["minutes"] for s in fixed)
        unraced = wanted
        if near.races or fixed or near.lent:
            wanted = near.minutes(unraced)
            if near.lent and not near.races:  # never so much that one run is left
                wanted = max(wanted, min(unraced, max(long, held) + easy_minutes[kind][0]))
            # How far a moment goes without a stop is not known, so it is never the long swim.
            own = not plain.whole
            long = _round(near.long(g["sport"], long, own), to)
        if near.after_long is not None:
            long = min(long, _round(longs.last * near.after_long, to))
        beside = kind == "recovery" and bool(fixed)
        if beside and not first_plan and (most := _block_most(out)) is not None:
            # Beside the athlete's own moments a load week can have less room for training than
            # a recovery week, which then would be the largest of its block. A week under way is
            # held by the one of the season from the start.
            room, wanted = min(most, most if room is None else room), min(wanted, most)
        whole_room = room
        limit = None  # what the season from the start held: a week under way holds no more
        if first_plan:
            limit = _week_limit(any_measure, first_plan["weeks"][len(out)], css)
            long = min(long, int(limit["long"]))
            room = limit["minutes"] if room is None else min(room, limit["minutes"])
        # A week that held all of it in the season from the start made its room there.
        if whole_room is not None and fixed and long:
            # What the athlete's own moments leave; too little for a session is none.
            most = int((max(whole_room - held, 0) + 1e-6) / to) * to
            if most < min(long, easy_minutes[kind][0]):
                most = 0
            long = min(long, most)
            if long and plain.whole:  # the shortest swim there is can last longer than that
                first = {"unbroken": kb["swim_time"]["fits"][plain.long]["first_part"]}
                swim = {"template": plain.long, "params": {"minutes": long, **first}}
                long = long if read(swim)["minutes"] <= whole_room - held + 1e-6 else 0
        day = usual_day
        asks = None  # the key session this week asks
        stage = phase
        if kind == "load":
            # In a short season the base can be over before its first key session: the build does
            # not open with threshold for who did no hard work before.
            least = 0 if template or start.quality else rules.get("base_first", 0)
            stage = "base" if phase == "build" and ladder["base"].n < least else phase
            asks = ladder[stage].peek(turn)
        elif kind == "peak":
            asks = _wanted(m, start, keys["peak"])
        elif kind in ("taper", "race"):
            asks = g["taper_keys"][g["taper_weeks"] - 1 - left]
        at_pace = long_race[work.index(left)] if left in work and not (intro or calm) else None
        is_long = bool(fixed) and not (long or near.races)
        if at_pace and asks and is_long and not _at_race_pace(any_measure, asks):
            # The moment is the long run of this week: its race pace goes in the key session.
            asks = _wanted(m, start, [plain.paced, *at_pace])
        # A hard moment never takes the work at race pace: that goes on another day.
        moment = near.hard_moment(g["sport"]) and not near.raced_key(g["sport"])
        paced = bool(asks) and _at_race_pace(any_measure, asks)
        if near != template_races.NONE:

            def fits(
                d: str, closed: frozenset[str], left: int = left, before: int | None = before
            ) -> bool:
                return _has_room(d, left, before, start.race_day, rules, closed)

            after = keys["second"] if stage == "build" else keys.get("second_base", ())
            twice = kind == "load" and bool(after)
            twice = twice and (pairs or seconds.get(stage, 0) < len(after))
            twice = bool(twice and day["second"] and day["key"])
            # A test in a recovery week is no key session: it stays, on another day.
            twice = twice or (kind == "recovery" and not near.races)
            if fixed and not long:  # the moment is the long one: no other day is kept for it
                day = {**day, "long": None}
            # Longer than this size's first long run: not a second long day right beside it.
            far = {
                DAYS[x.day % DAYS_A_WEEK]
                for x in near.moments
                if x.sport == g["sport"] and x.minutes > z["long_from"] and not plain.whole
            }
            too = twice or (moment and paced)
            chosen = bool(start.long_day) and day["long"] == start.long_day
            day = _around(day, near, g["sport"], fits, rules, too, far, chosen)
        closed = near.closed | near.alone(g["sport"])
        now = _this_week(day, left, before, start.race_day, rules, closed | near.busy(g["sport"]))
        if day["key"] and not now["key"]:  # beside the moment of that day, when it may be
            now = _this_week(day, left, before, start.race_day, rules, closed)
        now["runs"] = max(every[kind] - near.held(g["sport"]), 1)
        now["room"] = room if whole_room is None else whole_room
        if calm:  # not one fast step before easy running holds
            now.update(easy=[d for d in (now["key"], *now["easy"]) if d], key=None)
        blocks = at_pace
        if day["long"] is None:
            blocks, long = None, 0
        elif day["long"] not in near.away and not _has_room(
            day["long"],
            left,
            before,
            start.race_day,
            rules,
            near.no_long | near.alone(g["sport"]),
        ):
            blocks, long = None, int(min(long, long_from - to))
        if moment and paced and asks and not (blocks or now["key"] or intro or calm):
            # No day for it: then in the long run, as far as it holds it and is free for it. A
            # long swim has no race pace in it.
            can = plain.long_race != plain.long and day["long"] not in near.no_long
            blocks = asks[1:] if can else None
        blocks = _paced(any_measure, plain.long_race, long, blocks, m["long_race_share"])
        most = longs.recent.most()
        cap = 1e9 if most is None else most  # no session is longer than what follows safely
        cap = min(cap, limit["longest"]) if limit else cap

        low, top = easy_minutes[kind]
        usual_top = top
        if kind in ("load", "peak"):
            top = max(top, min(_round(top * busy, to), long))
        elif kind == "recovery" and (busy > 1 or len(day["days"]) < every["load"]):
            # Who runs much, or on few days, runs longer each time, or this is hardly a week;
            # its share is that of the weeks as they came out, which can be smaller than asked.
            wanted = min(wanted, max(full[-3:], default=wanted) * shares[kind])
            on_days = min(len(day["days"]), every["load"])
            now["runs"], top = _longer_runs(wanted, long, every[kind], on_days, top, to)
        most = min(cap, long_from - to)  # only the long session is a long day
        top = min(top, int((most + 1e-6) / to) * to)
        if alone and near.races:  # what makes way for a race makes no easy run longer
            easy = [
                s["params"] for s in alone["weeks"][len(out)]["sessions"] if s["role"] == "easy"
            ]
            top = min(top, max((x.get("minutes", 0) for x in easy), default=low))
            low = min(low, top)
        if calm and long:  # the long run is the longest, or an easy one sets how far to go next
            top = min(top, max(low, long))
        role, entry, on = "easy", None, now["key"]
        if kind == "race":
            on = (
                None
                if calm or near.raced_key(g["sport"])
                else _before_race(
                    day, before, start.race_day, rules, closed | near.busy(g["sport"])
                )
            )
        easy_only = on is None and kind != "race"
        if easy_only and not calm:  # no day has the room for a hard session: strides fit everywhere
            on = min(
                (d for d in now["easy"] if d not in near.away),
                key=lambda d, eve=near.eve: d in eve,
                default=None,
            )
        if intro or easy_only:
            pass  # first some weeks with only strides, whatever kind of week it is
        elif kind in ("load", "peak", "taper", "race"):
            entry = asks
        elif kind == "recovery":
            wants = _wanted(m, start, [plain.test])[0] == plain.test and left in tests
            enough = wanted * m["test_share_max"] + 1e-9 >= rules["test_minutes"]
            if wants and enough and left != kinds[0][0]:
                shut = near.closed | near.no_test | near.busy(g["sport"])
                if on := _test_day(day, left, before, start, rules, shut):
                    role, entry = "test", [plain.test]
        entry = entry and _in_time(any_measure, entry, rules.get("set_minutes_max"), css)
        role = "key" if entry and role != "test" else role
        if entry and fixed and long and whole_room is not None:

            def paces(minutes: int, blocks: list[int] | None = blocks) -> bool:
                share = m["long_race_share"]
                return _paced(any_measure, plain.long_race, minutes, blocks, share) == blocks

            long = _beside(any_measure, entry, long, whole_room - held, low, to, paces)
        second = None
        free_second = now["second"] and not blocks and entry
        after = keys["second"] if stage == "build" else keys.get("second_base", ())
        nth = seconds.get(stage, 0)
        if pairs and after:  # a longer season than the method's goes on with the last one
            nth = min(nth, len(after) - 1)
        if kind == "load" and free_second and nth < len(after):
            second = _wanted(m, start, after[nth])
            second = _in_time(any_measure, second, rules.get("set_minutes_max"), css)
            if start.week and pairs:
                # A second hard session takes the day of a longer easy one. On few days that can
                # cost more of the week than it is worth, unless the week is enough for the goal.
                held += sum(_minutes(any_measure, *_key(x), css) for x in (entry, second) if x)
                spare = max(min(now["runs"], len(day["days"])) - 3 - len(fixed), 0)
                # The week with what it lends to a race block: that brings no hard session in.
                least = rules["second_week_share"] * min(unraced, unraced if room is None else room)
                without = (
                    long + held - _minutes(any_measure, *_key(second), css) + (spare + 1) * top
                )
                kept = rules["second_kept_share"] * min(without, unraced)
                if spare:  # with no easy session left in it the week would fall too far
                    least = min(least, max(g["enough"].get("minutes", 0), kept))
                second = second if long + held + spare * top >= least else None
        whole = bool(plain.whole) and phase != "base" and kind in ("load", "peak") and not calm
        grows = plain.whole and long and (whole or phase == "base")
        if first_plan and plain.whole:
            swum = min(swum, first_plan["weeks"][len(out)]["swum"])
            whole = whole and first_plan["weeks"][len(out)]["whole"]
        swum_before, parts = swum, {}
        if grows:
            sizes = kb["swim_time"]["fits"][plain.long]
            whole, parts = _unbroken(any_measure, whole, long, swum, plain, sizes, css)
        # An easy run with strides: its length is the knowledge base's (``[rules] strides``).
        stride = rules["strides"]
        most = usual_top if kind == "recovery" else low + stride["above_easy_minutes"]
        short = min(most, max(_round(wanted / stride["week_parts"], to), stride["least_minutes"]))
        short = min(short, top)
        if beside and room is not None:  # shorter, before it goes
            rest = room - long - sum(s["did"]["minutes"] for s in fixed)
            short = min(short, max(int(rest / to) * to, stride["least_minutes"]))
        if kind == "taper" and fixed and full:
            # A moment longer than the session it stands for costs no training of the week: the
            # shortest easy one stays, as long as the taper is light enough with it.
            shortest = min(low, easy_minutes["race"][0])
            use = _minutes(any_measure, *_key(entry), css) if entry else short
            held = sum(s["did"]["minutes"] for s in fixed) + long + (use if on else 0)
            count = len(fixed) + bool(long) + bool(on)
            lacks = count < min(every[kind], len(day["days"])) and wanted - held < low / 2
            if lacks and held + shortest <= _round(rules["taper_most_share"] * max(full), to):
                low, wanted = shortest, max(wanted, held + shortest)

        sessions: list[dict[str, Any]] = []
        lost: list[dict[str, Any]] = []
        choices = list(_lighter(entry, blocks, second, pairs))

        given = (left, kind, long, wanted, room, low, top, on, role, short, to, now, whole, parts)
        given += (near, fixed)
        easy_least = m.get("test_easy_share", easy_share) if role == "test" else easy_share
        of = (strict, easy_least, cap, room, hard_work, limit)
        asked_of = (week, choices, given, read, m, of)
        gone = start.off | {(left, d) for d in near.away}
        laid = _settle(*asked_of, frozenset()) if any(n == left for n, _ in gone) else None
        sessions, lost, _ = _settle(*asked_of, gone, laid)
        if limit and lost:
            _no_more(
                any_measure, sessions, limit["kept"], min(low, rules["first_long_minutes"]), to, css
            )

        levels = {"week": weekly.recent, "long": longs.recent, "hard": hard_work}
        asked: dict[str, Any] = _asks(any_measure, [*sessions, *lost], levels, css)
        if first_plan:  # read against the season from the start, whatever came before
            asked = first_plan["weeks"][len(out)]["asked"]
        if past := len(out) < len(done):
            sessions, lost = list(done[len(out)]), []
        starts = phase == "base" and len(out) < m["strength_start_weeks"]
        names = m["strength_templates"].get("start" if starts else phase) or []
        n = m["strength"][f"load_{phase}" if kind == "load" else kind]
        if start.strength_open and asked["week"][1] < rules["strength_twice_minutes"]:
            n = min(n, 1)  # without a wish it stays beside the sport, never more than that
        n = max(n - len(near.counts_as(STRENGTH)), 0)
        n = min(n, len(now["strength"]), n if start.strength is None else start.strength)
        for i in range(0 if past else n):
            place, on = 5 if i == 0 else 7, now["strength"][i]
            if ident := template_races.strength(near, base, on, names[i % len(names)]):
                sessions.append(_row(on, STRENGTH, place, ident, {}))
        sessions.sort(key=lambda s: (DAYS.index(s["day"]), s["role"] == STRENGTH))
        runs = [s for s in sessions if s["role"] != STRENGTH]
        found = [_session(any_measure, s, css) for s in runs]
        swum = max([swum, *(x["metres"] for x in found)])
        was = [planned(any_measure, s, css) for s in [*runs, *(skipped[len(out)] if past else [])]]
        meant = {what: _length(what, was) for what in levels}
        for what, level in levels.items():
            level.add(_length(what, found), asked[what], meant[what])
        days_held = zip(runs, found, strict=True)
        before = max(
            (DAYS.index(s["day"]) for s, x in days_held if _demanding(rules, x, g["sport"])),
            default=None,
        )
        if kind == "load":
            full.append(meant["week"])
            keys_held = [s for s in runs if s["role"] == "key"]
            ranks = {s["rank"] for s in keys_held if achieved(any_measure, s, "work", rules, css)}
            took = moment and not (paced or intro or calm)
            took = took and any(s["role"] == template_events.FIXED for s in runs)
            if 2 in ranks or took:  # a hard moment is the key session of its week
                ladder[stage].n += 1
                turn += 1
            seconds[stage] += 4 in ranks
            if any(x["strides"] for x in found):
                intro = max(intro - 1, 0)
        ran.append(any(x["minutes"] for x in found))
        out.append(
            {
                "to_race": left,
                "kind": kind,
                "phase": phase,
                "sessions": sessions,
                "off": lost,
                "past": past,
                template_races.GAVE: [],  # what makes way for another race
                # Asked and not done at all: no session of the week, and read back from here.
                MISSED: skipped[len(out)] if past else [],
                "asked": asked,
                "meant": meant,
                # The longest swim without a stop before this week, and whether its long swim
                # may go without one.
                **({"swum": swum_before, "whole": whole} if plain.whole else {}),
            }
        )
    if alone:
        near_of = partial(template_events.week, start)
        template_races.name_missing(alone["weeks"], out, near_of, g["sport"])
        count_race_pace(
            alone["weeks"],
            out,
            near_of,
            lambda s: s["role"] in ("key", "long") and _session(any_measure, s)["pace"] > 0,
        )
    return {
        "method": method,
        "goal": goal,
        "size": size,
        "sport": g["sport"],
        "race": g["race"],
        "start": None if template else start,
        "from_nothing": nothing,
        "under_way": bool(done),
        "kept": sorted(i for i in start.never if i not in m["instead"]),
        "weeks": out,
    }


# --- the card --------------------------------------------------------------------------------


def build(
    method: Method, template: str, params: dict[str, Any], css: float | None = None
) -> list[dict[str, Any]]:
    """The steps of a template's workout, each with its effort."""
    params = in_metres(method, template, params, css)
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
    for step, seconds, times in _pieces(build(method, s["template"], s["params"], css), css=css):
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
    if not method.has(s["template"]):
        return False  # done besides the plan, or a moment of the athlete
    asked = _session(method, {k: v for k, v in s.items() if k != "did"}, css)[key]
    return asked > 0 and held + 1e-6 >= rules["stimulus_share"] * asked


def _hard(rules: dict[str, Any], x: dict[str, float]) -> bool:
    """Whether a run makes its day a hard one."""
    return (
        x["threshold"] >= rules["hard_threshold_minutes"]
        or x["threshold"] + x["race"] >= rules["hard_race_minutes"]
    )


def _easy_share(m: dict[str, Any], share: float, minutes: float) -> float:
    """The least easy share of a week: ``share``, or what the method asks of who trains more
    than some hours a week (``easy_share_over``)."""
    over = m.get("easy_share_over")
    return max(share, over["share"]) if over and minutes > over["minutes"] else share


def _demanding(rules: dict[str, Any], x: dict[str, float], sport: str = "run") -> bool:
    """A hard or a long day: both ask the same room around them. Hard minutes a recording
    showed above the work that counts (``SHOWN``: in an easy session, or besides the plan) make
    the day hard as threshold work does; they count for the room around the day only."""
    hard = _hard(rules, {**x, "threshold": x["threshold"] + x.get(SHOWN, 0.0)})
    return hard or x["minutes"] >= long_day(rules, sport)


def _block_most(out: list[dict[str, Any]]) -> float | None:
    """The minutes of the largest load week since the last recovery week; None without one, or
    when a limit took days out of them: that says nothing about the block."""
    block = []
    for week in reversed(out):
        if week["kind"] not in ("load", "peak"):
            break
        if week["off"]:
            return None
        block.append(week["meant"]["week"])
    return max(block, default=None)


def _week_limit(method: Method, week: dict[str, Any], css: float | None = None) -> dict[str, float]:
    """What a week of the season from the start held, and is not to be more now. A week is
    laid out on all its days and then loses those without the sport, so its lengths count
    with what fell on such a day, and ``laid`` is the hard work of those; ``work`` and ``kept``
    are what was left after that. The
    minutes are never less than the sum of the rounded sessions, as the assembler counts."""
    runs = [s for s in week["sessions"] if s["role"] != STRENGTH]
    laid = [*runs, *week["off"]]
    found = [_session(method, s, css) for s in laid]

    def rounded(sessions: list[dict[str, Any]]) -> float:
        return sum(
            s["did"]["minutes"] if "did" in s else _minutes(method, s["template"], s["params"], css)
            for s in sessions
        )

    # A swim lasts a little less than the minutes it was given, and the shortest one can last
    # longer: the week is laid out on whichever is more.
    given = [max(s["params"].get("minutes", 0), rounded([s])) for s in laid]
    return {
        "minutes": max(sum(x["minutes"] for x in found), rounded(laid), sum(given)),
        "long": max((s["params"]["minutes"] for s in laid if s["role"] == "long"), default=0),
        "longest": max([*(x["minutes"] for x in found), *given], default=0.0),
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


def _in_time(method: Method, entry: list[Any], most: float | None, css: float | None) -> list[Any]:
    """A key session with no more repeats than fit in ``most`` minutes of threshold work: a set
    written in metres lasts longer for a slow swimmer."""
    if most is None or len(entry) < 3:
        return entry
    ident, reps, size = entry
    while reps > 2:
        held = _session(method, {"template": ident, "params": _key([ident, reps, size])[1]}, css)
        if held["threshold"] <= most + 1e-6:
            break
        reps -= 1
    return [ident, reps, size]


def _unbroken(
    method: Method,
    whole: bool,
    long: float,
    swum: float,
    plain: Plain,
    fits: dict[str, Any],
    css: float | None,
) -> tuple[bool, dict[str, int]]:
    """Whether a long swim of ``long`` minutes goes without any stop, and else the longest part
    it can have: both follow on ``swum``, the metres swum without a stop before."""
    if whole:
        params = {"minutes": long}
        metres = _session(method, {"template": plain.whole, "params": params}, css)["metres"]
        if metres <= swum * fits["jump"]:
            return True, {}
    return False, {"unbroken": max(int(swum * fits["part_growth"] / 100) * 100, fits["first_part"])}


def _no_more(
    method: Method,
    sessions: list[dict[str, Any]],
    most: float,
    low: int,
    to: int,
    css: float | None = None,
) -> None:
    """Shortens the easy runs of a week until it holds no more than ``most`` minutes."""
    easy = [s for s in sessions if s["role"] == "easy" and "minutes" in s["params"]]
    while easy and sum(_session(method, s, css)["minutes"] for s in sessions) > most + 1e-6:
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
    css = template["start"].css if template["start"] else None
    kb = for_swimmer(kb, css)
    rules, m = rules_of(kb, template["goal"]), method_of(kb, template["method"], template["sport"])
    method = measured(kb, base, template["sport"], FEEL, template["race"])
    rows, far = [], long_day(rules, template["sport"])
    goal = kb["goals"][template["goal"]]
    size, start = goal["sizes"][template["size"]], template["start"]
    longs = _recent(rules, "long", float((start and start.longest) or size["long_from"]))
    weekly = _recent(rules, "week", start and start.week)
    hard_work = _hard_work(rules, None if start is None else start.quality or 0)
    before = None
    for week in template["weeks"]:
        runs = [s for s in week["sessions"] if s["role"] != STRENGTH]
        found = [(s, _session(method, s, css)) for s in runs]
        near = template_events.week(start, week["to_race"])
        own = [(s, x) for s, x in found if s["role"] != template_events.FIXED]
        sizes = [
            *((s, x, x["minutes"] >= far) for s, x in own),
            *((s, {}, False) for s in week["sessions"] if s["role"] == STRENGTH),
        ]
        minutes, work, load = (sum(x[key] for _, x in found) for key in ("minutes", "work", "load"))
        hard = [DAYS.index(s["day"]) for s, x in own if _hard(rules, x)]
        long = max((x["minutes"] for s, x in found if s["role"] == "long"), default=0.0)
        row = {
            "raced": near,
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
            # What the plan asks itself, and with the athlete's own moments as long as they are.
            "own": max((x["minutes"] for _, x in own), default=0.0),
            "reached": max([long, *(m.minutes for m in near.moments if m.sport)]),
            "long_days": [DAYS.index(s["day"]) for s, x in own if x["minutes"] >= far],
            "threshold": sum(x["threshold"] for _, x in found),
            "race": sum(x["race"] for _, x in found),
            "above": sum(x["above"] for _, x in found),
            "pace": sum(x["pace"] for _, x in found),
            "strides": sum(x["strides"] for _, x in found),
            "continuous": max((x["metres"] for _, x in found), default=0.0),
            "key_work": sum(x["work"] for s, x in found if s["role"] == "key"),
            "empty": _empty_roles(found),
            "near_race": race_faults(
                rules,
                week,
                sizes,
                start.race_day if start else NO_RACE if goal.get("block") else Start().race_day,
            )
            + template_races.faults(near, sizes),
            "work_most": _most(hard_work),
            "too_much": [s["role"] for s, x in found if _too_much(m, s, x, minutes)],
            "long_most": longs.most(),
            "week_most": weekly.most(),
            "usual": week["asked"]["week"][1],
            "week_growth": minutes / before - 1 if before and week["kind"] == "load" else None,
            "strength": sum(s["role"] == STRENGTH for s in week["sessions"]),
        }
        rows.append(row)
        meant = week["meant"]  # what the athlete was to do: nearly all of it is all of it
        longs.add(row["longest"], week["asked"]["long"], meant["long"])
        weekly.add(minutes, week["asked"]["week"], meant["week"])
        hard_work.add(work, week["asked"]["hard"], meant["hard"])
        before = minutes if week["kind"] == "load" else before
    return rows


def faults(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[str]:
    """What breaks a rule, in words; empty for a template that can be used."""
    css = template["start"].css if template["start"] else None
    kb = for_swimmer(kb, css)
    rules, m = rules_of(kb, template["goal"]), method_of(kb, template["method"], template["sport"])
    size = kb["goals"][template["goal"]]["sizes"][template["size"]]
    sessions, start = size.get("sessions") or m["sessions"], template["start"]
    rows, out = card(kb, base, template), []
    usual = kb["goals"][template["goal"]].get("weeks", m["weeks"])
    intro = 0 if (start.quality if start else size.get("quality", 1)) else m["intro_weeks"]
    calm = _calm_weeks(rules) if template.get("from_nothing") else 0
    idle, low = 0, (size.get("easy_minutes") or m["easy_minutes"])["load"][0]
    for week, row in zip(template["weeks"], rows, strict=True):
        name = f"{row['to_race']} weeks to go"
        slow, calm = calm, calm - bool(calm and row["minutes"])
        if week["past"]:  # the athlete's own, and never a fault of the plan
            intro = max(intro - 1, 0) if row["kind"] == "load" and row["strides"] else intro
            idle = 0 if row["minutes"] else idle + 1
            continue
        tested = any(s["role"] == "test" for s in week["sessions"])
        least = m.get("test_easy_share", m["easy_share_week"]) if tested else m["easy_share_week"]
        if row["easy_share"] < _easy_share(m, least, row["minutes"]):
            out.append(f"{name}: only {row['easy_share']:.0f}% easy")
        if len(row["hard_days"]) > m["hard_days_max"]:
            out.append(f"{name}: {len(row['hard_days'])} hard days")
        if row["own"] > row["long_most"] + 1e-6:
            out.append(f"{name}: long {row['own']:.0f}, at most {row['long_most']:.0f}")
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
        if slow and (row["strides"] or row["work"]):
            out.append(f"{name}: fast work in the first weeks from nothing")
        if intro and row["work"]:
            out.append(f"{name}: hard work before {m['intro_weeks']} weeks with strides")
        if row["kind"] == "load" and row["strides"]:
            intro = max(intro - 1, 0)
        for s in week["sessions"]:
            if start is None:
                break
            if s["role"] == template_events.FIXED:
                continue  # the athlete's own
            if start.days and s["day"] not in start.days:
                out.append(f"{name}: {s['day']} is not a day to train")
            if s["role"] != STRENGTH and (row["to_race"], s["day"]) in start.off:
                out.append(f"{name}: a session on {s['day']}, a day without the sport")
        if row["own"] and row["minutes"] > (row["week_most"] or 1e9) + 1e-6:
            out.append(
                f"{name}: the week grows to {row['minutes']:.0f}, at most {row['week_most']:.0f}"
            )
        if start and row["long"] > size["long_to"]:
            out.append(
                f"{name}: long {row['long']:.0f}, longer than the {size['long_to']} minutes asked"
            )
        if start and not week["off"]:
            held = row["minutes"] + row["raced"].raced(template["sport"])
            most = rules["long_week_share"] * held + rules["long_week_slack_minutes"]
            if row["sessions"] > 1 and row["long"] > most + 1e-6:
                out.append(f"{name}: long {row['long']:.0f} of the week of {row['minutes']:.0f}")
            # A moment of the athlete can be all the running a small week holds.
            held, most = sum(m.minutes for m in row["raced"].moments), row["week_most"] or 1e9
            alone = held and (row["minutes"] + low > most or 2 * held > row["minutes"])
            whole = row["kind"] == "load" and not row["raced"].races and not alone
            if whole and row["sessions"] < min(rules["least_runs"], len(start.days) or DAYS_A_WEEK):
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
        days = [
            s["day"] for s in week["sessions"] if s["role"] not in (STRENGTH, template_events.FIXED)
        ]
        if len(set(days)) != len(days):
            out.append(f"{name}: two sessions on one day")
    hard = [
        7 * n + d
        for n, row in enumerate(rows)
        for d in sorted({*row["hard_days"], *row["long_days"]})
    ]
    past = 7 * sum(week["past"] for week in template["weeks"])
    held = template_events.heavy_days(start, len(rows))
    for a, b in pairwise(sorted({*hard, *held})):
        if {a, b} <= held:
            continue  # two of the athlete's own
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
    goal = kb["goals"][template["goal"]]
    block = bool(goal.get("block"))  # no race: no distance to be ready for
    enough = goal["enough"].get("minutes") or goal["enough"].get("average")
    enough = enough or size["week_minutes"][0]
    long_enough = whole and len(loads) > rules["long_window_weeks"]
    # Who starts below what the goal asks has to grow; few days are a limit the outlook names.
    few = start is not None and 0 < len(start.days) < size["days_min"]
    small = start is not None and not few and (start.week or 0) < enough
    small = small and not (start and any(m.sport for m in start.events.moments))
    if small and long_enough and not goal.get(MOST_WEEK) and max(loads) <= loads[0]:
        out.append("the weeks do not grow")
    # A swim is a number of lengths: a little less than its minutes.
    least = size["long_to"] - (rules["round_minutes"] if template["sport"] == "swim" else 0)
    if start is None and not block and max(r["long"] for r in rows) < least:
        out.append(f"the longest session is not {size['long_to']} minutes")
    if start is None and not block and not rows[-1]["pace"]:
        out.append("no race pace in the race week")
    if start is None and len(rows) >= usual:
        out += _lacking(kb, template, rows)
    return out


def _calm_weeks(rules: dict[str, Any]) -> int:
    """The first weeks from nothing without anything fast. An article of the athlete's own from
    before this rule has none, and its plans stay as they are."""
    return int(rules.get("easy_weeks_from_nothing", 0))


def _long_race(kb: dict[str, Any], method: str, goal: str, size: str) -> list[list[int]]:
    """The race pace a template asks in its last long runs, the last one before the taper last:
    the method's own for the goal, else that of the size or the goal."""
    g = kb["goals"][goal]
    own = method_of(kb, method, g["sport"]).get("long_race", {})
    return own.get(goal, g["sizes"][size].get("long_race", g["long_race"]))


def _lacking(kb: dict[str, Any], template: dict[str, Any], rows: list[dict[str, Any]]) -> list[str]:
    """What the knowledge base asks of a template at its own length and is not in it: race pace
    in the long runs, the strength of every week, and the taper."""
    g, out = kb["goals"][template["goal"]], []
    m = method_of(kb, template["method"], g["sport"])
    asked = _long_race(kb, template["method"], template["goal"], template["size"])
    before = [w for w in template["weeks"] if w["kind"] in ("load", "peak")]
    for blocks, week in zip(asked, before[-len(asked) :] if asked else [], strict=True):
        long = next((s["params"] for s in week["sessions"] if s["role"] == "long"), {})
        if [long.get("reps"), long.get("work_min")] != blocks:
            out.append(f"{week['to_race']} weeks to go: a long run without its race pace")
    for row in rows:
        kind = f"load_{row['phase']}" if row["kind"] == "load" else row["kind"]
        if row["strength"] != m["strength"][kind]:
            out.append(f"{row['to_race']} weeks to go: {row['strength']} times strength")
    shares = g.get("week_shares", {})
    top = max(r["minutes"] for r in rows if r["kind"] == "load")
    for row in rows:
        share = shares.get(f"{row['kind']}_{row['to_race']}")
        if share and abs(row["minutes"] / top - share) > kb["rules"]["taper_slack"]:
            out.append(f"{row['to_race']} weeks to go: {row['minutes'] / top:.0%} of a full week")
    return out


# --- the athlete -----------------------------------------------------------------------------


def size_for(kb: dict[str, Any], goal: str, start: Start) -> str:
    """The largest size whose days the athlete has and whose first week they already run;
    the smallest one for everybody else."""
    kb = for_swimmer(kb, start.css)
    sizes = kb["goals"][goal]["sizes"]
    order = sorted(sizes, key=lambda s: sizes[s]["week_minutes"][0])
    slack = 1 + rules_of(kb, goal)["week_growth"]
    fits = [
        s
        for s in order
        if (not start.days or len(start.days) >= sizes[s]["days_min"])
        and (start.longest or 0) >= sizes[s]["long_from"]
        and (start.week or 0) * slack >= sizes[s]["week_minutes"][0]
    ]
    return fits[-1] if fits else order[0]


def tight_share(kb: dict[str, Any], goal: str, under_way: bool = False) -> float:
    """From this share of what is enough for the goal it is tight, below it not enough. A goal
    can have a line of its own for who begins, and another one for a plan that is under way."""
    g, line = kb["goals"][goal], float(kb["rules"]["tight_share"])
    line = float(g.get("tight_share", line))
    return float(g.get("tight_share_under_way", line)) if under_way else line


def holiday_share(kb: dict[str, Any], goal: str) -> float | None:
    """The lower line of a goal for a new season that only a holiday keeps from its own line
    (``tight_share``); None for a goal without one."""
    line = kb["goals"][goal].get("tight_share_holiday")
    return None if line is None else float(line)


def outlook(
    kb: dict[str, Any], base: Method, template: dict[str, Any], share: float | None = None
) -> dict[str, Any]:
    """Whether the season brings the athlete to what the goal asks: ``on_course``, ``tight``
    or ``not_enough``, with the reasons as codes and numbers. The goal asks what is
    enough for its distance; a larger size is a choice, not a condition. Weeks that were
    missed just before the race count against it, whatever was reached before them.
    ``share``: another line between tight and not enough than the goal's own."""
    kb = for_swimmer(kb, template["start"].css if template["start"] else None)
    rows, rules = card(kb, base, template), rules_of(kb, template["goal"])
    g = kb["goals"][template["goal"]]
    reasons, worst = [], 1.0
    taper = g["taper_weeks"] - 1
    if share is None:
        share = tight_share(kb, template["goal"], template["under_way"])
    start, given = template["start"], len(template["weeks"])
    least = (g.get("least_weeks") or {}).get(
        "nothing" if template.get("from_nothing") else "running"
    )
    if start and least and given < least:  # growing fast enough is not all a long race asks
        reasons.append({"code": "weeks", "reached": given, "wanted": least})
        worst = 0.0
    run = g["sport"] == "run"
    for key, wanted in g["enough"].items():
        if key == "average":  # of the weeks the source asked about, recovery weeks and all
            near, far = g["average_weeks"]
            held = [  # with what another race itself holds: that is running too
                r["minutes"] + r["raced"].ran(template["sport"])
                for r in rows
                if near <= r["to_race"] <= far
            ]
            most = sum(held) / (far - near + 1)
        else:
            held = "reached" if key == "long" else key
            most = max(r[held] for r in rows if r["to_race"] <= rules["enough_weeks"])
        if most < wanted:
            code = g["sport"] if key == "long" and not run else key  # as a triathlon names it
            code = "whole_swim" if key == "continuous" else code
            reasons.append({"code": code, "reached": round(most), "wanted": wanted})
            worst = min(worst, most / wanted)
    last = [r for r in rows if r["to_race"] <= rules["enough_weeks"]]
    missed = sum(r["minutes"] < rules["missed_share"] * r["usual"] for r in last)
    if missed >= rules["missed_tight"]:
        reasons.append({"code": "missed", "weeks": missed})
        worst = min(worst, share if missed < rules["missed_most"] else 0.0)
    lost, left = race_pace_left(template, rules, share)
    reasons += lost
    worst = min(worst, left)
    if start and (0, start.race_day) in start.off:
        reasons.append({"code": "race_day"})
        worst = 0.0
    if template.get("from_nothing"):  # complete, and said: this is no plan for a first run
        said = {"minutes": rules["first_long_minutes"]} if run else {"sport": g["sport"]}
        reasons.append({"code": "from_nothing", **said})
        worst = min(worst, share)
    # Who starts from nothing runs easily for most of the season, as they should.
    elif not any(r["key_work"] or r["raced"].trained for r in last if r["to_race"] > taper):
        reasons.append({"code": "no_key"})
        worst = min(worst, share)
    block = bool(g.get("block"))
    if block and start and not _tested(template):
        # Its last week is too small to hold one, or the athlete wants none (``off``).
        reasons.append({"code": "no_test", **({"off": True} if start.never else {})})
    if block and g.get(NO_LIGHT):
        reasons.append({"code": NO_LIGHT, "what": g[NO_LIGHT]})
    if block and LESS_STRENGTH in g:
        reasons.append({"code": LESS_STRENGTH, "left": g[LESS_STRENGTH]})
    state = "on_course" if not reasons else "tight" if worst >= share else "not_enough"
    return {"state": state, "reasons": reasons, **({"block": True} if block else {})}


def _tested(template: dict[str, Any]) -> bool:
    """Whether the last week has its test, also one on a day that fell away."""
    last = template["weeks"][-1]
    return any(s["role"] == "test" for s in (*last["sessions"], *last["off"]))


RECENT_DAYS = 30  # the longest session is of these last days


def start_of(engine: Engine, today: date, sport: str = "run", **chosen: Any) -> Start:
    """Where the athlete is, from what they did: the longest session of the last 30 days and
    the usual week of the last four whole ones. How much threshold work they did is not read
    from the data: it is theirs to say, and without an answer the season starts without it.
    ``chosen`` goes before what they did: a length in it is the athlete's own answer."""
    from vibesynergy.query import recent_start

    monday = recent_start._monday(today)  # pyright: ignore[reportPrivateUsage]
    long = recent_start._longest(  # pyright: ignore[reportPrivateUsage]
        engine, today - timedelta(days=RECENT_DAYS), today, {sport}
    )
    weeks = recent_start._done(  # pyright: ignore[reportPrivateUsage]
        engine, monday - timedelta(weeks=4), monday - timedelta(days=1), {sport}
    )
    longest = max((w[sport] for w in long.values()), default=0.0)
    week = sum(w[sport] for w in weeks.values()) * 60 / 4
    # nothing done is a zero, and known
    return Start(**{"longest": longest, "week": week, **chosen})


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
