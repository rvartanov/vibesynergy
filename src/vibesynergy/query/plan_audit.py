"""The plan builder audit (#290, phase A): an option matrix, invariants and a report.

The plan builder must give a sound plan for every method and every option, and keep doing
so after a code or knowledge-base (KB) change. This module builds seasons for a matrix of
made-up athletes and checks each against the invariants in ``plan_invariants``; every
threshold an invariant uses is read from the KB the season was built with, never typed here.

- **Cases** (``Case``): one builder input: a method, a sport and distance, weekly hours,
  rhythm, taper, season length, add-ons and their placements, rest days, fixed moments,
  "sometimes" moments, day and time preferences, building on recent training, and B and C
  races (also in another sport). The values come from the method's own article (its
  sports, distances, hours, rhythms, taper and minimum season); a case also takes a few
  values just outside what the method declares, which the builder must refuse or name.
- **Matrix**: ``fast`` is a covering set (every method with every sport and distance it
  declares, its edge cases, and every pair of option levels at least once); ``full`` adds
  a seeded random sample of the whole cross product. Both are reproducible.
- **Runner** (``run``): builds each case in a scratch database that holds only a copy of
  the KB articles and the case's own made-up races and events. The installed database is
  only read (``installed_articles``, SQLite read-only mode); nothing is ever written to it.
- **Report** (``report_text``, ``report_json``): per method the cases that pass, warn or
  fail; per failing invariant its id, the smallest reproducing input and what was seen.

``vibesynergy plan audit`` runs it on a machine; ``tests/test_plan_audit.py`` runs the fast
set on the seed KB with the known failures of phase A listed there.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path
from typing import Any

# The audit's "today": a fixed Monday, so a run is the same on every day it runs.
TODAY = date(2026, 11, 9)
GOAL = "Hometown race"
# Weekly hours the builder accepts (``plan_builder.validate``); outside it is refused.
HOURS_RANGE = (1.0, 40.0)
# Season lengths in weeks besides the method's own minimum: a very short one, a usual one
# and a whole year. Inputs of the matrix, not coaching values.
VERY_SHORT_WEEKS = 3
USUAL_WEEKS = 20
YEAR_WEEKS = 52
FULL_SAMPLE = 400
SEED = 290

# Option levels of the pairwise set. Each is resolved per method in ``_resolve``.
LEVELS: dict[str, tuple[str, ...]] = {
    "spot": ("first", "last", "middle"),  # which declared sport and distance
    "hours": ("low", "mid", "high"),
    "rhythm": ("default", "other"),
    "taper": ("default", "min", "max"),
    "weeks": ("min", "usual", "year"),
    # Since #339 strength, mobility and core are ticks: the method places them, and two
    # sessions on one day are the method's.
    "strength": ("off", "method"),
    "core": ("off", "kb"),
    "mobility": ("off", "kb"),
    "tests": ("on", "off"),
    "rest": ("none", "one", "two"),
    "fixed": ("none", "counted", "not_counted", "optional", "biweekly", "hard"),
    "prefs": ("none", "days", "shape"),
    "recent": ("off", "on"),
    "races": ("none", "b_other", "c_same", "both"),
}
DEFAULTS = {name: values[0] for name, values in LEVELS.items()}
DEFAULTS.update({"spot": "first", "hours": "mid", "taper": "default", "weeks": "usual"})
# Edge cases: input outside what the method declares, which must be refused or named.
EDGES = ("sport", "distance", "hours_under", "hours_over", "rhythm", "taper", "short")
# Sample race distances per sport (km), for B and C races of a mixed season. A triathlete's
# B race is a swim race, so the swim race block (#254) is in the matrix.
RACE_KM = {"run": (10.0, 21.1), "ride": (100.0, 120.0), "swim": (1.5, 3.8)}
OTHER_SPORT = {"run": "ride", "ride": "run", "swim": "run", "triathlon": "swim"}


@dataclass(frozen=True)
class Race:
    """A B or C race of the season (made up), ``week`` weeks after the season's start."""

    name: str
    sport: str
    km: float | None
    priority: str
    week: int


CUSTOM_KM = {
    "run": {"run_km": 15.0},
    "ride": {"bike_km": 120.0},
    "swim": {"swim_km": 2.0},
    "triathlon": {"swim_km": 1.5, "bike_km": 40.0, "run_km": 10.0},
}


TEMPLATES = "VIBESYNERGY_AUDIT_TEMPLATES"  # "1": audit the plan templates too
TEN_MILES_KM = 16.1  # beside the 15 km of ``CUSTOM_KM``: the other custom distance with a template


@dataclass(frozen=True)
class Case:
    """One builder input for a made-up athlete."""

    method: str
    sport: str
    distance: str
    weeks: int
    hours: tuple[float, float]
    levels: tuple[tuple[str, str], ...] = ()  # the option levels it was made from
    rhythm: str | None = None
    taper: int | None = None
    strength: bool = True
    tests: bool = True
    mobility: dict[str, Any] | None = None
    core: dict[str, Any] | None = None
    rest_days: tuple[int, ...] = ()
    fixed: tuple[dict[str, Any], ...] = ()
    preferences: dict[str, Any] | None = None
    recent: bool = False
    races: tuple[Race, ...] = ()
    # What lies outside the method on purpose (EDGES): the builder must say so.
    expect: tuple[str, ...] = ()
    revise: bool = False  # also run the revision checks on this case
    hours_covers: str = "all"  # what the hours cover: "all" training or "endurance" only (#731)
    limit: str | None = None  # a limit with an empty reading, in force all season (#736)
    run_km: float | None = None  # a custom run of another length than ``CUSTOM_KM``
    # A holiday: how many weeks before the race its last week is, and its days (#1237).
    holiday: tuple[int, int] | None = None
    runs: tuple[int, int, int] | None = None  # minutes now: longest run, week, hard work

    @property
    def start(self) -> date:
        return TODAY + timedelta(days=(7 - TODAY.weekday()) % 7 or 7)

    @property
    def race_date(self) -> date:
        return self.start + timedelta(days=7 * (self.weeks - 1) + 6)

    def settings(self) -> dict[str, Any]:
        """The builder settings (``plan_builder.validate``'s shape). With ``TEMPLATES`` set, and
        plan templates switched on, every case asks for one first (``template_season``); not
        by the switch alone, as the cases also serve the tests of the week calculation."""
        from vibesynergy.query import template_season

        out = self._plain()
        if template_season.enabled() and os.environ.get(TEMPLATES) == "1":
            out[template_season.SETTING] = template_season.TEMPLATE
            # What the case left at its default is no choice of the athlete: a template has its
            # own rhythm and taper, and always builds on recent training.
            level = dict(self.levels)
            for key, name in (("rhythm", "rhythm"), ("taper", "taper_weeks"), ("recent", "recent")):
                if not self.expect and level.get(key, DEFAULTS[key]) == DEFAULTS[key]:
                    out.pop(name, None)
        return out

    def _plain(self) -> dict[str, Any]:
        sport_type = {"run": "road", "triathlon": "road", "ride": "road", "swim": "pool"}
        out: dict[str, Any] = {
            "goal": {"new": {"name": GOAL, "date": self.race_date.isoformat()}},
            "sport": self.sport,
            "distance": self.distance,
            "type": sport_type.get(self.sport, "road"),
            "method": self.method,
            "hours_min": self.hours[0],
            "hours_max": self.hours[1],
            "strength": self.strength,
            "tests": self.tests,
            "recent": self.recent,
            "training_days": [d for d in range(7) if d not in self.rest_days],
            "fixed": [dict(m) for m in self.fixed],
            "mobility": dict(self.mobility or {"on": False}),
            "core": dict(self.core or {"on": False}),
        }
        if self.hours_covers != "all":
            out["hours_covers"] = self.hours_covers  # the default stays out: ids stay as they were
        if self.distance == "custom":
            # The kilometres of a custom distance pick its band (#802), each within one.
            out["custom"] = {"run_km": self.run_km} if self.run_km else CUSTOM_KM[self.sport]
        if self.rhythm is not None:
            out["rhythm"] = self.rhythm
        if self.taper is not None:
            out["taper_weeks"] = self.taper
        if self.preferences:
            out["preferences"] = dict(self.preferences)
        if self.runs:
            said = dict(zip(("longest", "week", "quality"), self.runs, strict=True))
            out["starting_point"] = {"day": TODAY.isoformat(), "run": said}
        return out

    def described(self) -> dict[str, Any]:
        """The input as a reader needs it to reproduce the case: what is not a default."""
        out: dict[str, Any] = {
            "method": self.method,
            "sport": self.sport,
            "distance": self.distance,
            "weeks": self.weeks,
            "hours": list(self.hours),
        }
        # The option labels ("weeks": "year", "hours": "low") stay apart from the concrete
        # numbers above, which they would overwrite (#678 P02).
        options = {n: level for n, level in self.levels if level != DEFAULTS.get(n)}
        if options:
            out["options"] = options
        if self.hours_covers != "all":
            out["hours_covers"] = self.hours_covers
        if self.holiday:
            out["holiday"] = {"weeks_before": self.holiday[0], "days": self.holiday[1]}
        if self.runs:
            out["runs_now"] = list(self.runs)
        if self.expect:
            out["outside_method"] = list(self.expect)
        return out

    @property
    def size(self) -> int:
        """How much the case asks beyond the defaults (the report shows the smallest)."""
        described = self.described()
        options = described.pop("options", {})  # each option counts, however they are nested
        return len(described) + len(options) + len(self.races) + len(self.fixed)

    @property
    def id(self) -> str:
        """A stable id: the method, sport and distance, and a hash of the whole input."""
        settings = self._plain()  # the same case, whichever builder makes it
        if "custom" in settings:
            # The kilometres of a custom distance are fixed per sport (#802); the id stays what
            # it was before them, so the known failures keep their ids.
            settings["custom"] = {"run_km": self.run_km or 15.0} if self.sport == "run" else {}
        raw = json.dumps(
            {
                "settings": settings,
                "races": [r.__dict__ for r in self.races],
                **({"limit": self.limit} if self.limit else {}),
                **({"holiday": self.holiday} if self.holiday else {}),
            },
            sort_keys=True,
            default=str,
        )
        digest = hashlib.sha256(raw.encode()).hexdigest()[:8]
        return f"{self.method}:{self.sport}-{self.distance}:{digest}"


# --- the matrix -----------------------------------------------------------------------------


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def season_methods(defs: dict[str, Any]) -> list[str]:
    """The methods that can drive a season (complete, kind season), sorted."""
    return sorted(i for i, d in defs.items() if "season" in d.kinds and d.complete)


def declared(defn: Any, defs: dict[str, Any] | None = None) -> list[tuple[str, str]]:
    """Every (builder sport, distance) the method declares; a sport without a distance
    list has all the builder's distances of that sport. With ``defs`` (the KB methods) only
    the sports the method can plan as a whole goal (#801): a swim method declares a
    triathlon only as a sport method, which no season is built from."""
    from vibesynergy.query import plan_builder, plan_methods

    out: list[tuple[str, str]] = []
    distances = _dict(defn.method.get("distances"))
    for sport in defn.method.get("sports") or []:
        if sport not in plan_builder.SPORTS:
            continue
        if defs is not None and plan_methods.season_gaps(defn, defs, {"sport": sport})["gaps"]:
            continue
        found = distances.get(sport)
        names = found if isinstance(found, list) else plan_builder.SPORTS[sport]["distances"]
        out += [(sport, str(d)) for d in names if d in plan_builder.SPORTS[sport]["distances"]]
    return out


def _method_numbers(defn: Any, sport: str, distance: str) -> dict[str, Any]:
    """The method's own values a case is made from (its article, variants applied)."""
    from vibesynergy.query import plan_methods

    data = plan_methods.resolved(defn, sport, distance)
    method = _dict(data.get("method"))
    hours = method.get("hours")
    low, high = (
        (float(hours[0]), float(hours[1]))
        if isinstance(hours, list) and len(hours) == 2
        else (None, None)
    )
    season = _dict(data.get("season"))
    rhythm = _dict(season.get("rhythm"))
    taper = _dict(_dict(data.get("races")).get("A")).get("taper_weeks")
    if isinstance(taper, dict):
        tmin, tdef, tmax = taper.get("min"), taper.get("default"), taper.get("max")
    else:
        tmin = tdef = tmax = taper if isinstance(taper, int) else None
    min_weeks = season.get("min_weeks")
    return {
        "hours": (low, high),
        "rhythms": [r for r in rhythm.get("options") or [] if isinstance(r, str)],
        "rhythm": rhythm.get("default"),
        "taper": (tmin, tdef, tmax),
        "min_weeks": int(min_weeks) if isinstance(min_weeks, int) else None,
    }


def _hours(level: str, low: float | None, high: float | None) -> tuple[float, float]:
    """Weekly hours for a level within (or, for an edge, outside) the method's range. The
    quarters and the factor outside are sampling choices of the audit."""
    if low is None or high is None:
        low, high = 6.0, 10.0  # no hours in the method: the builder's own first plan
    span = high - low

    def r(x: float) -> float:
        return max(HOURS_RANGE[0], min(HOURS_RANGE[1], round(x * 2) / 2))

    return {
        "low": (r(low), r(low + span / 4)),
        "mid": (r(low + span / 4), r(low + span * 3 / 4)),
        "high": (r(low + span * 3 / 4), r(high)),
        "under": (r(low / 3), r(low / 2) if low / 2 > HOURS_RANGE[0] else r(low * 0.75)),
        "over": (r(high * 1.25), r(high * 1.5)),
    }[level]


def _fixed(level: str, sport: str, start: date) -> tuple[dict[str, Any], ...]:
    """A made-up fixed moment for a level (the athlete's own choice, not a coaching value)."""
    kind = {"triathlon": "swim", "run": "run", "ride": "ride", "swim": "swim"}[sport]
    base = {
        "day": 1,
        "kind": kind,
        "name": "Club session",
        "minutes": 60,
        "time": "evening",
        "load": "easy",
        "frequency": "weekly",
    }
    if level == "none":
        return ()
    if level == "counted":
        return ({**base, "counts_toward_hours": True},)
    if level == "not_counted":
        return ({**base, "kind": "yoga", "name": "Yoga class", "day": 3},)
    if level == "optional":
        return ({**base, "name": "Run group", "kind": "run", "frequency": "optional", "day": 2},)
    if level == "biweekly":
        return ({**base, "frequency": "biweekly", "start": start.isoformat(), "day": 4},)
    return ({**base, "load": "hard", "name": "Track session", "kind": "run", "day": 3},)


def _prefs(level: str, sport: str) -> dict[str, Any] | None:
    if level == "none":
        return None
    if level == "days":
        main = "ride" if sport == "ride" else "swim" if sport == "swim" else "run"
        return {f"long_{main}_days": [5]} if main != "swim" else {"swim_days": [0, 2, 4]}
    # The week's shape with the choices kept in #335: the long sessions in the weekend, the
    # swims on three weekdays.
    sports = ("swim", "ride", "run") if sport == "triathlon" else (sport,)
    out: dict[str, Any] = {}
    for one in sports:
        if one == "swim":
            out["swim_days"] = [0, 2, 4]
        else:
            out[f"long_{one}_days"] = [5, 6]
    return out


def _races(level: str, sport: str, weeks: int) -> tuple[Race, ...]:
    if level == "none" or weeks < 8:
        return ()
    other = OTHER_SPORT[sport]
    same = "run" if sport == "triathlon" else sport
    out: list[Race] = []
    if level in ("b_other", "both"):
        out.append(Race("Riverside race", other, RACE_KM[other][1], "B", weeks * 3 // 5))
    if level in ("c_same", "both"):
        out.append(Race("Parkside race", same, RACE_KM[same][0], "C", weeks * 2 // 5))
    return tuple(out)


def _light(level: str) -> dict[str, Any] | None:
    """Mobility or core: off, or on with the KB's defaults (#339: only a tick)."""
    return None if level == "off" else {"on": True}


def method_defaults(defn: Any) -> dict[str, str]:
    """The option levels of the method's own ``[defaults]`` (what the builder fills in when
    the method is chosen)."""
    found = _dict(defn.data.get("defaults"))
    row = dict(DEFAULTS)
    row["strength"] = "method" if found.get("strength", True) else "off"
    row["tests"] = "on" if found.get("tests", True) else "off"
    row["mobility"] = "kb" if found.get("mobility") else "off"
    row["core"] = "kb" if found.get("core") else "off"
    return row


def _resolve(defn: Any, row: dict[str, str], spots: list[tuple[str, str]]) -> Case:
    """A case from option levels and the method's own values."""

    pick = {"first": 0, "last": len(spots) - 1, "middle": len(spots) // 2}[row["spot"]]
    sport, distance = spots[pick]
    nums = _method_numbers(defn, sport, distance)
    tmin, tdef, tmax = nums["taper"]
    taper = {"default": tdef, "min": tmin, "max": tmax}[row["taper"]]
    rhythms = nums["rhythms"]
    rhythm = nums["rhythm"]
    if row["rhythm"] == "other":
        rhythm = next((r for r in rhythms if r != nums["rhythm"]), nums["rhythm"])
    min_weeks = nums["min_weeks"] or VERY_SHORT_WEEKS
    weeks = {"min": min_weeks, "usual": max(USUAL_WEEKS, min_weeks), "year": YEAR_WEEKS}[
        row["weeks"]
    ]
    case = Case(
        method=defn.id,
        sport=sport,
        distance=distance,
        weeks=weeks,
        hours=_hours(row["hours"], *nums["hours"]),
        levels=tuple(sorted(row.items())),
        rhythm=rhythm if isinstance(rhythm, str) else None,
        taper=int(taper) if isinstance(taper, int) else None,
        strength=row["strength"] != "off",
        tests=row["tests"] == "on",
        mobility=_light(row["mobility"]),
        core=_light(row["core"]),
        rest_days={"none": (), "one": (0,), "two": (0, 4)}[row["rest"]],
        preferences=_prefs(row["prefs"], sport),
        recent=row["recent"] == "on",
    )
    return replace(
        case,
        fixed=_fixed(row["fixed"], sport, case.start),
        races=_races(row["races"], sport, weeks),
    )


def base_cases(defs: dict[str, Any]) -> list[Case]:
    """Every season method with every sport and distance it declares, at its defaults."""
    out: list[Case] = []
    for ident in season_methods(defs):
        spots = declared(defs[ident], defs)
        for i in range(len(spots)):
            case = _resolve(defs[ident], method_defaults(defs[ident]), spots[i : i + 1])
            out.append(replace(case, revise=i == 0))
    return out


def ten_mile_cases(defs: dict[str, Any]) -> list[Case]:
    """Ten miles for every method with a template for it, when templates are audited."""
    from vibesynergy.query import plan_templates, template_season

    if os.environ.get(TEMPLATES) != "1":
        return []
    kb = plan_templates.load()
    return [
        replace(case, run_km=TEN_MILES_KM, revise=False)
        for case in base_cases(defs)
        if (case.sport, case.distance) == ("run", "custom")
        and template_season.has_template(kb, "10mi", case.method)
    ]


def edge_cases(defs: dict[str, Any], kinds: tuple[str, ...] = EDGES) -> list[Case]:
    """Input just outside what each method declares (``EDGES``): a sport or distance it
    does not declare, hours below or above its range, a rhythm it does not offer, a taper
    outside its range and a season shorter than its minimum."""
    from vibesynergy.query import plan_builder

    out: list[Case] = []
    for ident in season_methods(defs):
        defn = defs[ident]
        spots = declared(defn, defs)
        if not spots:
            continue
        base = _resolve(defn, method_defaults(defn), spots[:1])
        nums = _method_numbers(defn, base.sport, base.distance)
        for kind in kinds:
            case: Case | None = None
            if kind == "sport":
                other = next(
                    (s for s in plan_builder.SPORTS if s not in {x for x, _ in spots}), None
                )
                if other is not None:
                    dist = plan_builder.SPORTS[other]["default"]
                    case = replace(base, sport=other, distance=str(dist))
            elif kind == "distance":
                own = {d for s, d in spots if s == base.sport}
                other = next(
                    (d for d in plan_builder.SPORTS[base.sport]["distances"] if d not in own), None
                )
                if other is not None:
                    case = replace(base, distance=str(other))
            elif kind in ("hours_under", "hours_over") and nums["hours"][0] is not None:
                case = replace(base, hours=_hours(kind.split("_")[1], *nums["hours"]))
            elif kind == "rhythm":
                other = next((r for r in plan_builder.RHYTHMS if r not in nums["rhythms"]), None)
                if other is not None:
                    case = replace(base, rhythm=other)
            elif kind == "taper":
                tmin, _, tmax = nums["taper"]
                if isinstance(tmax, int) and tmax < 4:
                    case = replace(base, taper=tmax + 1)
                elif isinstance(tmin, int) and tmin > 1:
                    case = replace(base, taper=tmin - 1)
            elif kind == "short" and (nums["min_weeks"] or 0) > VERY_SHORT_WEEKS:
                case = replace(base, weeks=VERY_SHORT_WEEKS)
            if case is not None:
                out.append(replace(case, expect=(kind,), levels=(("edge", kind),)))
    return out


def pairwise(dims: dict[str, tuple[str, ...]], seed: int = SEED, tries: int = 40) -> list[dict]:
    """A covering set: every pair of values of two dimensions in at least one row
    (greedy: each new row the random candidate that covers the most open pairs)."""
    rng = random.Random(seed)
    names = list(dims)
    open_pairs = {
        (a, va, b, vb) for a, b in combinations(names, 2) for va in dims[a] for vb in dims[b]
    }
    rows: list[dict[str, str]] = []
    while open_pairs:
        a, va, b, vb = min(open_pairs)  # always cover one open pair: the loop ends
        best, gain = None, -1
        for _ in range(tries):
            row = {n: rng.choice(dims[n]) for n in names}
            row[a], row[b] = va, vb
            covered = sum(
                1 for x, y in combinations(names, 2) if (x, row[x], y, row[y]) in open_pairs
            )
            if covered > gain:
                best, gain = row, covered
        assert best is not None
        rows.append(best)
        open_pairs -= {(x, best[x], y, best[y]) for x, y in combinations(names, 2)}
    return rows


def _rows_to_cases(defs: dict[str, Any], rows: list[dict[str, str]]) -> list[Case]:
    out = []
    for row in rows:
        defn = defs[row.pop("method")]
        spots = declared(defn, defs)
        if spots:
            out.append(_resolve(defn, row, spots))
    return out


def fast(defs: dict[str, Any]) -> list[Case]:
    """The covering set: base cases, edge cases and the pairwise rows over all methods."""
    methods = season_methods(defs)
    rows = pairwise({"method": tuple(methods), **LEVELS}) if methods else []
    found = base_cases(defs) + edge_cases(defs) + _rows_to_cases(defs, rows)
    return _unique(found + ten_mile_cases(defs))


def full(defs: dict[str, Any], sample: int = FULL_SAMPLE, seed: int = SEED) -> list[Case]:
    """The fast set plus about ``sample`` seeded random cases from the whole cross product.

    Every method draws its own share from its own random stream (seeded by ``seed`` and the
    method), so adding a method does not redraw the cases of the others: their known
    failures in ``tests/test_plan_audit_full.py`` stay comparable, and only the new method
    needs its own lines."""
    methods = season_methods(defs)
    per_method = -(-sample // len(methods)) if methods else 0
    rows = []
    for method in methods:
        rng = random.Random(f"{seed}:{method}")
        rows += [
            {"method": method, **{n: rng.choice(v) for n, v in LEVELS.items()}}
            for _ in range(per_method)
        ]
    # Only a template has the outcome these are for.
    away = holiday_cases() if os.environ.get(TEMPLATES) == "1" else []
    return _unique(fast(defs) + _rows_to_cases(defs, rows) + away)


def holiday_cases() -> list[Case]:
    """Marathon plans with a planned holiday (#1237): as on course, tight by it and refused."""
    return [
        Case(method, "run", "marathon", 20, (2, 8), rest_days=(2, 4), holiday=(at, days), runs=runs)
        for method in ("8020", "polarised", "pyramidal")
        for runs in ((80, 230, 15), (105, 320, 25))
        for at, days in ((5, 7), (9, 7), (5, 14), (9, 14), (12, 21), (5, 21))
    ]


def _unique(cases: list[Case]) -> list[Case]:
    seen: dict[str, Case] = {}
    for case in cases:
        if case.id not in seen:
            seen[case.id] = case
        elif case.revise:
            seen[case.id] = replace(seen[case.id], revise=True)
    return list(seen.values())


# --- the knowledge base ---------------------------------------------------------------------

# The articles the builder reads; everything else of the KB is left out of the scratch copy.
ARTICLE_SLUGS = ("season-method", "workout-method", "form-zones", "plan-builder-help")
ARTICLE_PREFIX = "method-"


def installed_articles(db_path: Path) -> list[dict[str, Any]]:
    """The active KB articles the builder reads, from the installed database, opened in
    SQLite's read-only mode: nothing is written there."""
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT slug, title, topic, body_md, evidence_grade, status FROM kb_article "
            "WHERE status = 'active'"
        ).fetchall()
    finally:
        conn.close()
    return [
        dict(r) for r in rows if r["slug"] in ARTICLE_SLUGS or r["slug"].startswith(ARTICLE_PREFIX)
    ]


def current_articles(engine: Any) -> list[dict[str, Any]]:
    """The active KB articles the builder reads, from a runtime's own database (the KB-write
    gate's "before"). Only read."""
    from sqlalchemy import select

    from vibesynergy.store.schema import kb_article

    cols = (
        kb_article.c.slug,
        kb_article.c.title,
        kb_article.c.topic,
        kb_article.c.body_md,
        kb_article.c.evidence_grade,
    )
    with engine.connect() as conn:
        rows = conn.execute(select(*cols).where(kb_article.c.status == "active")).mappings()
        return [
            dict(r)
            for r in rows
            if r["slug"] in ARTICLE_SLUGS or r["slug"].startswith(ARTICLE_PREFIX)
        ]


def _repo_docs() -> Path | None:
    """The repository's ``docs`` folder in a checkout (the tests, CI); None in a wheel."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "docs" / "plan-methods").is_dir():
            return parent / "docs"
    return None


def repo_articles() -> list[dict[str, Any]]:
    """The builder's articles from the repository's seed texts, for a checkout without the
    product seed manifest (#331): the workout method (with the methods' shared templates of
    ``workout-method-additions.md`` while that file exists) and every ``method-*.md``."""
    import re

    from vibesynergy.query import plan_methods, workout_method

    out: list[dict[str, Any]] = []
    seed = workout_method.seed_body() or ""
    docs = _repo_docs()
    additions = docs / "plan-methods" / "workout-method-additions.md" if docs else None
    if seed and additions is not None and additions.is_file():
        found = re.search(r"```toml\n(.*?)```", additions.read_text(encoding="utf-8"), re.S)
        end = list(re.finditer(r"^```[ \t]*$", seed, re.M))
        if found and end:
            cut = end[-1].start()
            seed = seed[:cut] + found.group(1) + seed[cut:]
    if seed:
        out.append(
            {
                "slug": "workout-method",
                "title": "Trainingsmethode",
                "topic": "workout-method",
                "body_md": seed,
            }
        )
    # The seeded body (with its language sections, #273) when the manifest is there.
    seeds = product_seeds()
    seeded = {x.file: x.body_md for x in seeds.load()} if seeds is not None else {}
    for path in sorted((docs / "plan-methods").glob("method-*.md")) if docs else []:
        body = seeded.get(f"plan-methods/{path.name}") or path.read_text(encoding="utf-8")
        out.append(
            {
                "slug": path.stem,
                "title": body.splitlines()[0].lstrip("# "),
                "topic": plan_methods.TOPIC,
                "body_md": body,
            }
        )
    return out


def product_seeds() -> Any:
    """The product seed module (``kb_seeds``, #331) when this version has it and its
    manifest is found; else None."""
    try:
        from vibesynergy.query import kb_seeds  # pyright: ignore[reportAttributeAccessIssue]
    except ImportError:
        return None
    root = getattr(kb_seeds, "seed_root", lambda: None)()
    return kb_seeds if root is not None else None


@contextmanager
def fresh_install(
    where: Path | None = None, *, missing: list[dict[str, Any]] | tuple = ()
) -> Iterator[Any]:
    """A scratch database with the knowledge base a fresh install gets (#290 phase C).

    With the product seeds (``docs/kb/seeds.toml``, #331) it is exactly what ``vibesynergy
    init`` writes: every seed article with its rules and sources (``kb_seeds.sync`` with
    ``create_only``). Without them, the repository's seed texts (``repo_articles``).
    ``missing``: articles added only when the KB has no article of that slug (the tests'
    synthetic season method, until the product seeds hold one). Yields a Runtime."""
    seeds = product_seeds()
    base = [] if seeds is not None else repo_articles()
    with scratch(base, where) as rt:
        if seeds is not None:
            failed = seeds.problems(seeds.sync(rt.engine, create_only=True))
            if failed:
                raise RuntimeError("the knowledge base is not complete: " + "; ".join(failed))
        have = {a["slug"] for a in current_articles(rt.engine)}
        _add(rt.engine, [a for a in missing if a["slug"] not in have])
        yield rt


def _add(engine: Any, articles: list[dict[str, Any]]) -> None:
    from vibesynergy.query import knowledge

    for article in articles:
        # A scratch install's own setup: it may set a shipped article's text, as the seed
        # sync does (#331), so the gate can try a changed method.
        knowledge.upsert_article(
            engine.execution_options(kb_seed_slug=article["slug"]),
            slug=article["slug"],
            title=article.get("title") or article["slug"],
            topic=article.get("topic") or "",
            body_md=article.get("body_md") or "",
            evidence_grade=article.get("evidence_grade"),
            author="athlete",
            status="active",
        )


def _cache_dir() -> Path:
    import os

    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    path = Path(base) / "vibesynergy-audit"
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def scratch(articles: list[dict[str, Any]], where: Path | None = None) -> Iterator[Any]:
    """A fresh database with only these KB articles, in a temporary folder (under the user
    cache folder unless ``where`` is given) that is removed afterwards. Yields a Runtime."""
    from vibesynergy.core.config import Settings
    from vibesynergy.runtime import Runtime

    folder = Path(tempfile.mkdtemp(prefix="audit-", dir=where or _cache_dir()))
    try:
        config = folder / "config.toml"
        config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n')
        rt = Runtime.open(Settings(config_path=config, data_dir=folder / "data"))
        try:
            rt.migrate()
            _add(rt.engine, articles)
            yield rt
        finally:
            rt.close()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@contextmanager
def copy_of(rt: Any) -> Iterator[Any]:
    """A copy of a scratch runtime's database in its own folder (for the revision checks,
    which write a plan)."""
    from vibesynergy.core.config import Settings
    from vibesynergy.runtime import Runtime

    folder = Path(tempfile.mkdtemp(prefix="revise-", dir=rt.settings.data_dir.parent))
    try:
        (folder / "data" / "db").mkdir(parents=True)
        rt.engine.dispose()
        shutil.copy(rt.settings.db_path, folder / "data" / "db" / "vibesynergy.sqlite")
        other = Runtime.open(
            Settings(config_path=rt.settings.config_path, data_dir=folder / "data")
        )
        try:
            yield other
        finally:
            other.close()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@contextmanager
def with_races(engine: Any, case: Case) -> Iterator[None]:
    """The case's B and C races and its fixed moments (as events, #424) in the scratch
    database while it is built."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.store.schema import calendar_item

    ids = []
    now = utc_now()
    with engine.begin() as conn:
        if case.limit:
            from vibesynergy.query import limits
            from vibesynergy.store.schema import athlete_limit

            # A fixed id: the season carries it, and two builds of one case must be equal.
            conn.execute(
                athlete_limit.insert().values(
                    id="audit-limit",
                    subject_id=1,
                    text=case.limit,
                    reading=limits.parse(case.limit, TODAY),
                    read_by=limits.PARSER,
                    status=limits.ACTIVE,
                    started_on=TODAY,
                    created_at=now,
                    updated_at=now,
                )
            )
        for i, r in enumerate(case.races):
            ident = f"audit-{i}"
            conn.execute(
                calendar_item.insert().values(
                    id=ident,
                    subject_id=1,
                    name=r.name,
                    date=case.start + timedelta(days=7 * r.week + 6),
                    priority=r.priority,
                    sport=r.sport,
                    distance_m=r.km * 1000 if r.km else None,
                    links={},
                    origin="own",
                    created_at=now,
                    updated_at=now,
                )
            )
            ids.append(ident)
        # The case's fixed moments as the repeating events they are since #424
        # (``fixed_events``), each with its moment in ``links``.
        from vibesynergy.query import fixed_events, plan_builder, race_series

        for i, row in enumerate(case.fixed):
            moment = plan_builder.fixed_row(dict(row))
            values = fixed_events.values(moment, TODAY)
            first = date.fromisoformat(values["date"])
            ident = f"audit-fixed-{i}"
            conn.execute(
                calendar_item.insert().values(
                    id=ident,
                    subject_id=1,
                    name=values["name"],
                    kind=values["kind"],
                    date=first,
                    repeat=race_series.check(values["repeat"], first),
                    duration_min=values["duration_min"],
                    session=values["session"],
                    links={fixed_events.LINK: moment},
                    origin=fixed_events.ORIGIN,
                    created_at=now,
                    updated_at=now,
                )
            )
            ids.append(ident)
        if case.holiday:
            weeks, days = case.holiday
            first = case.race_date - timedelta(weeks=weeks + -(-days // 7) - 1, days=6)
            conn.execute(
                calendar_item.insert().values(
                    id="audit-holiday",
                    subject_id=1,
                    name="Holiday",
                    kind="unavailable",
                    date=first,
                    end_date=first + timedelta(days=days - 1),
                    links={},
                    origin="own",
                    created_at=now,
                    updated_at=now,
                )
            )
            ids.append("audit-holiday")
    try:
        yield
    finally:
        with engine.begin() as conn:
            for ident in ids:
                conn.execute(calendar_item.delete().where(calendar_item.c.id == ident))
            if case.limit:
                from vibesynergy.store.schema import athlete_limit

                conn.execute(athlete_limit.delete().where(athlete_limit.c.id == "audit-limit"))


# --- running ----------------------------------------------------------------------------------

# The invariants no input may break, even before phase B: a crash, a non-deterministic
# season, training on a rest or race day, a fixed moment off its day, a "sometimes" moment
# that holds something, a workout that leans on another one, does not read back, has a step
# without a length (#290 F5) or a target the watch cannot take, and a long session that
# jumps more than the KB's step or stays under the KB's build-up without a note (#290 F20).
ALWAYS = (
    "season.builds",
    "season.deterministic",
    "days.rest",
    "race.day_free",
    "fixed.optional_empty",
    "workout.self_contained",
    "workout.parses",
    "workout.step_length",
    "workout.targets",
    "long.step",
    "long.grow_start",
)


@dataclass
class Outcome:
    """What one case gave: the failures (each a ``plan_invariants.Failure``) and timing."""

    case: Case
    failures: list[Any] = field(default_factory=list)
    refused: str | None = None  # the builder's refusal of the input (validate), if any
    seconds: float = 0.0

    @property
    def status(self) -> str:
        if any(f.severity == "error" for f in self.failures):
            return "fail"
        return "warn" if self.failures else "pass"


def build(rt: Any, case: Case) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """(season, refusal, error) for a case: the builder's ``validate`` refusal of the input
    (a clear refusal is a fine answer to impossible input), or the season it builds, or the
    exception it raised. Nothing is written."""
    from vibesynergy.query import plan_builder

    settings = case.settings()
    try:
        plan_builder.validate(settings)
    except ValueError as exc:
        return None, str(exc), None
    with with_races(rt.engine, case), plan_builder.pending(settings):
        try:
            return plan_builder.draft(rt.engine, rt.settings.data_dir, TODAY), None, None
        except plan_builder.Stays:
            return None, None, None  # a template says there is not enough time: an answer
        except plan_builder.InputError as exc:
            return None, str(exc), None  # a clear refusal of this input, as ``validate``'s
        except Exception as exc:
            return None, None, f"{type(exc).__name__}: {exc}"


def run(
    rt: Any,
    cases: list[Case],
    *,
    revisions: bool = True,
    progress: Callable[[int, int, Case], None] | None = None,
) -> list[Outcome]:
    """Every case built and checked (``plan_invariants``); the revision checks on the
    cases marked ``revise``, each in a copy of the scratch database."""
    from vibesynergy.query import plan_invariants

    context = plan_invariants.Context.load(rt.engine)
    out: list[Outcome] = []
    for i, case in enumerate(cases):
        if progress is not None:
            progress(i, len(cases), case)
        began = time.monotonic()
        outcome = Outcome(case)
        season, refused, error = build(rt, case)
        outcome.refused = refused
        if error is not None:
            outcome.failures.append(plan_invariants.crash(case, error))
        elif season is not None:
            again, _, _ = build(rt, case)
            outcome.failures += plan_invariants.check(context, case, season, again)
        else:
            outcome.failures += plan_invariants.check_refusal(context, case, refused or "")
        if revisions and case.revise and season is not None:
            with copy_of(rt) as other:
                outcome.failures += plan_invariants.check_revisions(other, case, season)
        outcome.seconds = time.monotonic() - began
        out.append(outcome)
    return out


def kb_findings(rt: Any) -> list[Any]:
    """The checks of the KB itself (``plan_invariants.check_kb``)."""
    from vibesynergy.query import plan_invariants

    return plan_invariants.check_kb(plan_invariants.Context.load(rt.engine), rt.engine)


# --- the report -------------------------------------------------------------------------------

ERROR = "error"
WARNING = "warning"


def _day(where: Any) -> date | None:
    """The date a failure points at (``where`` is a date for week and session failures, a
    phase or a sport otherwise)."""
    try:
        return date.fromisoformat(str(where)[:10])
    except ValueError:
        return None


def _case_rows(outcome: Outcome) -> dict[str, dict[str, Any]]:
    """Per invariant of one case: its highest severity, the first date it shows, the largest
    deviation, the number of affected weeks and how often it was seen (#678 P02)."""
    rows: dict[str, dict[str, Any]] = {}
    days: dict[str, set[date]] = {}
    for f in outcome.failures:
        row = rows.setdefault(
            f.invariant,
            {"severity": f.severity, "first_date": None, "deviation": None, "weeks": 0, "seen": 0},
        )
        if f.severity == ERROR:
            row["severity"] = ERROR
        row["seen"] += 1
        day = _day(f.where)
        if day is not None:
            days.setdefault(f.invariant, set()).add(day - timedelta(days=day.weekday()))
            if row["first_date"] is None or day.isoformat() < row["first_date"]:
                row["first_date"] = day.isoformat()
        deviation = getattr(f, "deviation", None)
        if deviation is not None and (
            row["deviation"] is None or abs(deviation) > row["deviation"]
        ):
            row["deviation"] = round(abs(deviation), 4)
    for invariant, weeks in days.items():
        rows[invariant]["weeks"] = len(weeks)
    return rows


def summary(outcomes: list[Outcome], kb: list[Any] | None = None) -> dict[str, Any]:
    """Per method: cases, pass, warn and fail; per invariant its cases (``by_case``: the
    highest severity, first date, largest deviation and affected weeks of each), the cases
    that fail as an error and as a warning, and the smallest reproducing case of each
    severity, apart (a warning is never shown as the example of an error); and the KB's own
    findings."""
    from vibesynergy.query import plan_invariants

    methods: dict[str, dict[str, Any]] = {}
    for o in outcomes:
        m = methods.setdefault(
            o.case.method,
            {"cases": 0, "pass": 0, "warn": 0, "fail": 0, "case_ids": [], "invariants": {}},
        )
        m["cases"] += 1
        m[o.status] += 1
        m["case_ids"].append(o.case.id)
        for invariant, row in _case_rows(o).items():
            entry = m["invariants"].setdefault(
                invariant,
                {
                    "severity": WARNING,
                    "cases": 0,
                    "errors": 0,
                    "warnings": 0,
                    "seen": 0,
                    "first_date": None,
                    "max_deviation": None,
                    "weeks": 0,
                    "examples": {ERROR: None, WARNING: None},
                    "by_case": {},
                },
            )
            entry["cases"] += 1
            entry["seen"] += row["seen"]
            entry["weeks"] += row["weeks"]
            entry["by_case"][o.case.id] = {
                k: row[k] for k in ("severity", "first_date", "deviation", "weeks")
            }
            if row["severity"] == ERROR:
                entry["severity"] = ERROR
                entry["errors"] += 1
            else:
                entry["warnings"] += 1
            if row["first_date"] and (
                entry["first_date"] is None or row["first_date"] < entry["first_date"]
            ):
                entry["first_date"] = row["first_date"]
            if row["deviation"] is not None and (
                entry["max_deviation"] is None or row["deviation"] > entry["max_deviation"]
            ):
                entry["max_deviation"] = row["deviation"]
            for f in o.failures:
                if f.invariant != invariant:
                    continue
                shown = entry["examples"][f.severity]
                if shown is None or o.case.size < shown["size"]:
                    entry["examples"][f.severity] = {
                        "case": o.case.id,
                        "size": o.case.size,
                        "input": o.case.described(),
                        "seen": f.seen,
                        "where": f.where,
                    }
    for m in methods.values():
        m["invariants"] = dict(sorted(m["invariants"].items()))
    return {
        "today": TODAY.isoformat(),
        "cases": len(outcomes),
        "seconds": round(sum(o.seconds for o in outcomes), 1),
        "invariants": {
            i.id: {"severity": i.severity, "text": i.text}
            for i in plan_invariants.INVARIANTS.values()
        },
        "methods": dict(sorted(methods.items())),
        "kb": [f.as_dict() for f in kb or []],
    }


def report_json(
    outcomes: list[Outcome], kb: list[Any] | None = None, before: dict[str, Any] | None = None
) -> str:
    found = summary(outcomes, kb)
    if before is not None:
        found["overview"] = overview(before, found)
    return json.dumps(found, indent=2, ensure_ascii=False, default=str)


def comparable(report: Any) -> bool:
    """Whether an earlier report has what ``overview`` compares: per method the cases it ran
    and per invariant the severity of each failing case. A report of a version before those
    fields does not."""
    try:
        return all(
            isinstance(m["case_ids"], list)
            and all(
                isinstance(row["severity"], str)
                for entry in m["invariants"].values()
                for row in entry["by_case"].values()
            )
            for m in report["methods"].values()
        )
    except (AttributeError, KeyError, TypeError):
        return False


def _failing(report: dict[str, Any]) -> dict[tuple[str, str, str], str]:
    """``(method, invariant, case)`` to the highest severity of a report."""
    return {
        (method, invariant, case): row["severity"]
        for method, m in report["methods"].items()
        for invariant, entry in m["invariants"].items()
        for case, row in entry["by_case"].items()
    }


def overview(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[str]]:
    """What a change did to the audit, from two reports (``summary``), for a pull request
    (#678 P02). Identity and severity, not counts: a case that stopped failing is
    ``resolved`` and another that started is ``new`` even when the totals are equal; a
    warning that became an error is ``worse``, the other way round ``better``. A case that
    only the later report ran (a new combination) is listed apart as ``new_cases``, with the
    failures it brings in ``new_in_new_cases``, so it never reads as a regression."""
    was, now = _failing(before), _failing(after)
    ran_before = {c for m in before["methods"].values() for c in m["case_ids"]}
    ran_after = {c for m in after["methods"].values() for c in m["case_ids"]}
    fresh = ran_after - ran_before
    gone = ran_before - ran_after

    def line(key: tuple[str, str, str], severity: str) -> str:
        return f"{key[0]} {key[1]} {key[2]} ({severity})"

    out: dict[str, list[str]] = {
        "resolved": [],
        "new": [],
        "worse": [],
        "better": [],
        "new_in_new_cases": [],
        "new_cases": sorted(fresh),
        "dropped_cases": sorted(gone),
    }
    for key in sorted(set(was) | set(now)):
        a, b = was.get(key), now.get(key)
        case = key[2]
        if a and not b:
            if case not in gone:
                out["resolved"].append(line(key, a))
        elif b and not a:
            out["new_in_new_cases" if case in fresh else "new"].append(line(key, b))
        elif a and b and a != b:
            out["worse" if b == ERROR else "better"].append(
                f"{key[0]} {key[1]} {key[2]} ({a} -> {b})"
            )
    return out


def overview_text(found: dict[str, list[str]]) -> str:
    """The overview as readable lines: resolved first, then what got worse or is new."""
    titles = (
        ("resolved", "Resolved"),
        ("better", "Error became a warning"),
        ("worse", "Warning became an error"),
        ("new", "New failures"),
        ("new_in_new_cases", "Failures in new combinations"),
        ("new_cases", "New combinations"),
        ("dropped_cases", "Combinations no longer run"),
    )
    lines = []
    for key, title in titles:
        items = found.get(key) or []
        lines.append(f"{title}: {len(items)}")
        lines += [f"  {item}" for item in items[:50]]
        if len(items) > 50:
            lines.append(f"  ... {len(items) - 50} more")
    return "\n".join(lines)


def report_text(
    outcomes: list[Outcome], kb: list[Any] | None = None, before: dict[str, Any] | None = None
) -> str:
    """The readable report: per method pass, warnings and failures; per failing invariant
    its worst severity, first date, largest deviation and the smallest reproducing input of
    each severity, with what was seen."""
    found = summary(outcomes, kb)
    lines = [
        f"Plan builder audit: {found['cases']} cases, {found['seconds']} s "
        f"(today = {found['today']})",
        "",
    ]
    for method, m in found["methods"].items():
        lines.append(
            f"{method}: {m['cases']} cases, {m['pass']} pass, {m['warn']} with warnings, "
            f"{m['fail']} failing"
        )
        for ident, entry in m["invariants"].items():
            facts = [
                f"{entry['cases']} cases ({entry['errors']} error, {entry['warnings']} warning)"
            ]
            facts.append(f"{entry['seen']} times")
            if entry["first_date"]:
                facts.append(f"from {entry['first_date']}")
            if entry["max_deviation"] is not None:
                facts.append(f"up to {entry['max_deviation']:.0%} off")
            if entry["weeks"]:
                facts.append(f"{entry['weeks']} weeks")
            lines.append(f"  [{entry['severity']}] {ident}: " + ", ".join(facts))
            for severity in (ERROR, WARNING):
                s = entry["examples"][severity]
                if s is None:
                    continue
                lines.append(
                    f"      {severity} input: {json.dumps(s['input'], ensure_ascii=False)}"
                )
                where = f" ({s['where']})" if s["where"] else ""
                lines.append(f"      {severity} seen{where}: {s['seen']}")
        lines.append("")
    if found["kb"]:
        lines.append("Knowledge base:")
        for f in found["kb"]:
            lines.append(f"  [{f['severity']}] {f['invariant']} {f['where']}: {f['seen']}")
    if before is not None:
        lines += ["", "Compared with the earlier report:", overview_text(overview(before, found))]
    return "\n".join(lines).rstrip() + "\n"
