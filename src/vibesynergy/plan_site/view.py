"""A plan as a reader sees it: the one model that the page and every file draw from.

Nothing is decided here. The workouts are written out again from their templates, once in every
measure the plan has a threshold for and once by feel, and the steps of those are laid side by
side. Every text is in the language that is asked, in plain words: no zones, no codes and no
names of books, writers or brands. Numbers are there twice where a file needs them: as a value
and as a text.

Length goes by time (a swim by metres). The kilometres of a run are an estimate from the
threshold pace; without one there are none.
"""

from __future__ import annotations

import contextvars
import json
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from vibesynergy import i18n
from vibesynergy.core.user_datetime import format_user_date, format_user_short_day
from vibesynergy.plan_site import answers as ans
from vibesynergy.plan_site import words
from vibesynergy.plan_site.make import Plan, number
from vibesynergy.query import (
    exercise_library,
    garmin_strength,
    plan_preferences,
    plan_templates,
    plan_texts,
    swim_drills,
    workout_library,
    workout_method,
    workout_model,
)
from vibesynergy.query import template_season as ts

ZONE_SPORT = {"run": "run", "ride": "bike", "swim": "swim"}
TO, TIMES = "\u2013", "\u00d7"  # an en dash and a multiplication sign
# The kind of target a step has in each measure.
TARGET = {"pct_lthr": ans.HEART_RATE, "pct_pace": ans.PACE, "pct_ftp": ans.POWER}
ZONES = {ans.HEART_RATE: "hr", ans.PACE: "pace", ans.POWER: "power"}
SWIM_ZONE = "pace_zone"  # a swim step keeps its own target, a zone of the swim pace
SHORT_S = 30  # a shorter step says little about how a workout feels
EASY_LEVEL = 2
HARD_LEVEL = 4  # from here on the threshold is a word to know
WITH_VO2 = frozenset({"run_vo2", "ride_vo2"})
TESTS = frozenset({"run_test", "ride_ftp_test", "swim_css_test"})
AFTER_BIKE = frozenset({"run_brick", "run_brick_race", "ride_to_run", "ride_brick"})
EXERCISES = ("strength", "core", "mobility")  # these have exercises, not steps
RIDE_AND_RUN = "ride_brick"  # a count after this name would seem to be about the run
_RPE = re.compile(r"RPE (\d+)(?:-(\d+))?")
_RPE_TEXT = re.compile(r"[,;]?\s*\(?RPE \d+(?:-\d+)?\)?")


@dataclass(frozen=True)
class Range:
    """From the easy to the hard side, in beats a minute, watts, or seconds per km (run) or
    per 100 m (swim). So a pace begins with its slowest."""

    low: float
    high: float
    text: str


@dataclass(frozen=True)
class Step:
    what: str
    length: str
    seconds: int | None
    metres: int | None
    rest: bool  # a break: nothing to aim for
    level: int | None  # 1 to 7, as in the legend; None for a rest
    targets: dict[str, Range]  # per measure that is known
    effort: tuple[int, int] | None  # from 1 to 10
    feel: str  # "feel 6 to 7 of 10, short sentences still work"
    turns: str  # steps or turns of the pedals a minute, when the workout asks for it
    how: str = ""  # of a swimming exercise: how to do it


@dataclass(frozen=True)
class Group:
    times: int
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Exercise:
    """One line of a strength workout. ``id``: of the explanation in ``PlanView.exercises``."""

    id: str | None
    name: str
    amount: str  # "3 x 10", "2 x 30 s per side"
    sets: int
    reps: int | None
    seconds: int | None
    each_side: bool
    rest_s: int
    tip: str
    weight: bool  # choose a weight for it


@dataclass(frozen=True)
class Workout:
    id: str
    date: date
    day: str  # "Tue 05-01-2027"
    sport: str
    sport_name: str
    template: str
    name: str
    minutes: int
    length: str
    km: float | None
    distance: str  # "±5 km", empty when it is not known
    load: int
    key: bool
    hard: bool
    long: bool
    heavy_long: bool
    test: bool
    groups: tuple[Group, ...]
    exercises: tuple[Exercise, ...]
    feel: str
    how: str
    why: str


@dataclass(frozen=True)
class Week:
    number: int
    start: date
    end: date
    dates: str
    phase: str
    phase_name: str
    kind: str
    kind_name: str
    minutes: int
    length: str
    minutes_by: dict[str, int]  # per sport, in the order of ``PlanView.sports``
    km: float | None
    distance: str
    load: int
    load_by: dict[str, int]
    says: str
    days: tuple[tuple[str, ...], ...]  # seven times the ids of the workouts of that day
    workouts: tuple[Workout, ...]
    key: bool
    heavy_long: bool
    race: date | None


@dataclass(frozen=True)
class Phase:
    id: str
    name: str
    first: int  # week numbers
    last: int


@dataclass(frozen=True)
class Level:
    number: int
    word: str
    effort: tuple[int, int]
    talk: str
    ranges: dict[str, Range]


@dataclass(frozen=True)
class Legend:
    sport: str
    sport_name: str
    levels: tuple[Level, ...]


@dataclass(frozen=True)
class Explained:
    """How to do an exercise."""

    id: str
    name: str
    steps: tuple[str, ...]
    watch: tuple[str, ...]


@dataclass(frozen=True)
class Term:
    id: str
    name: str
    text: str


@dataclass(frozen=True)
class Fact:
    """A threshold the plan goes by."""

    sport: str
    sport_name: str
    measure: str
    name: str
    text: str
    estimated: bool


@dataclass(frozen=True)
class Outlook:
    state: str  # on_course, tight, distance; ``block`` without a race
    text: str
    notes: tuple[str, ...]


@dataclass(frozen=True)
class PlanView:
    language: str
    title: str
    sport: str
    sport_name: str
    goal: str
    goal_name: str
    method: str
    method_name: str
    method_text: str
    measures: dict[str, str]  # per sport what it is steered by
    start: date
    end: date
    race_date: date | None
    outlook: Outlook
    sports: tuple[str, ...]
    sport_names: dict[str, str]
    counts: dict[str, int]  # workouts per sport
    first_week: int  # minutes
    longest_week: int  # its number
    phases: tuple[Phase, ...]
    weeks: tuple[Week, ...]
    thresholds: tuple[Fact, ...]
    legend: tuple[Legend, ...]
    exercises: tuple[Explained, ...]
    glossary: tuple[Term, ...]

    @property
    def workouts(self) -> Iterator[Workout]:
        return (w for week in self.weeks for w in week.workouts)


def of(plan: Plan, language: str) -> PlanView:
    """The plan in ``language``. It reads nothing but the plan, in a context of its own."""
    if language not in ans.LANGUAGES:
        raise ValueError("language is nl or en")
    return contextvars.Context().run(lambda: _Writer(plan, language).view())


def length(minutes: float, tr: i18n.Translator) -> str:
    """ "45 min", "1 h 5 min"."""
    whole = _half_up(minutes)
    if whole < 60:
        return str(tr("{n} min", n=whole))
    if whole % 60:
        return str(tr("{h} h {m} min", h=whole // 60, m=whole % 60))
    return str(tr("{n} h", n=whole // 60))


def _half_up(x: float) -> int:
    return math.floor(x + 0.5)


def _clock(seconds: float) -> str:
    whole = _half_up(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def _first(text: str) -> str:
    return text[:1].upper() + text[1:]


def _folded(groups: list[Group]) -> tuple[Group, ...]:
    """A step and the rest after it in one group, and that as often as it comes in a row."""
    out: list[Group] = []
    for g in groups:
        before = out[-1] if out else None
        alone = before and before.times == g.times == 1 and len(before.steps) == len(g.steps) == 1
        if before and alone and g.steps[0].rest and not before.steps[0].rest:
            out[-1] = Group(1, before.steps + g.steps)
            if len(out) > 1 and out[-2].steps == out[-1].steps:
                done = out.pop()
                out[-1] = Group(out[-1].times + 1, done.steps)
        else:
            out.append(g)
    return tuple(out)


class _Writer:
    def __init__(self, plan: Plan, language: str) -> None:
        self.plan, self.language = plan, language
        self.tr = i18n.translator(language)
        self.base = replace(plan.base, lang=language)
        self.feels = plan.reading["feel"]
        self.written: dict[str, tuple[Group, ...]] = {}
        self.methods: dict[str, Any] = {}
        drills = plan.base.settings[workout_method.SWIM_DRILLS]
        self.drills = {
            cue: self.plain(text)
            for focus in drills["foci"]
            for cue, text in swim_drills.how(drills, focus, language)
        }
        self.used_exercises: dict[str, None] = {}
        self.used_levels: dict[str, set[int]] = {}

    def view(self) -> PlanView:
        plan, tr, a = self.plan, self.tr, self.plan.answers
        season = plan.season
        assert a.start and a.method
        css = plan.thresholds.get("swim", {}).get(ans.PACE)
        with workout_model.athlete_css(css.value if css else None):
            weeks = tuple(self.week(n, w) for n, w in enumerate(season["weeks"], 1))
        every = [w for week in weeks for w in week.workouts]
        order = (*a.parts, *EXERCISES)
        sports = tuple(s for s in order if any(w.sport == s for w in every))
        name, title = words.GOALS[a.sport, a.goal]
        method_name, method_text = words.METHODS[a.method]
        return PlanView(
            language=self.language,
            title=str(tr(title)),
            sport=a.sport,
            sport_name=str(tr(words.SPORTS[a.sport])),
            goal=a.goal,
            goal_name=str(tr(name)),
            method=a.method,
            method_name=str(tr(method_name)),
            method_text=str(tr(method_text)),
            measures={s: self.steered(s) for s in a.parts},
            start=a.start,
            end=weeks[-1].end,
            race_date=a.race_date,
            outlook=self.outlook(every),
            sports=sports,
            sport_names={s: str(tr(words.SPORTS[s])) for s in sports},
            counts={s: sum(w.sport == s for w in every) for s in sports},
            first_week=weeks[0].minutes,
            longest_week=max(weeks, key=lambda w: w.minutes).number,
            phases=_phases(weeks),
            weeks=weeks,
            thresholds=tuple(self.facts()),
            legend=tuple(self.legends()),
            exercises=tuple(self.explained()),
            glossary=tuple(self.terms(weeks, every)),
        )

    # --- weeks --------------------------------------------------------------------------------

    def week(self, number: int, w: dict[str, Any]) -> Week:
        tr, a = self.tr, self.plan.answers
        start = date.fromisoformat(w["start"])
        end = start + timedelta(days=6)
        rows = [s for s in self.plan.sessions if s["week"] == w["start"]]
        workouts = tuple(self.workout(s) for s in rows)
        sports = [s for s in (*a.parts, *EXERCISES) if any(x.sport == s for x in workouts)]
        minutes = {s: sum(x.minutes for x in workouts if x.sport == s) for s in sports}
        runs = [x.km for x in workouts if x.km is not None]
        known = all(x.km is not None for x in workouts if x.sport == "run")
        km = sum(runs) if runs and known else None
        race = a.race_date if a.race_date and start <= a.race_date <= end else None
        return Week(
            number=number,
            start=start,
            end=end,
            dates=f"{format_user_date(start)} {TO} {format_user_date(end)}",
            phase=w["phase"],
            phase_name=str(tr(words.PHASES[w["phase"]])),
            kind=w["kind"],
            kind_name=str(tr(words.KINDS[w["kind"]])),
            minutes=sum(minutes.values()),
            length=length(sum(minutes.values()), tr),
            minutes_by=minutes,
            km=km,
            distance=self.about(km),
            load=sum(x.load for x in workouts),
            load_by={s: sum(x.load for x in workouts if x.sport == s) for s in sports},
            says=self.says(w, workouts, race),
            days=tuple(
                tuple(x.id for x in workouts if x.date == start + timedelta(days=d))
                for d in range(7)
            ),
            workouts=workouts,
            key=any(x.key for x in workouts),
            heavy_long=any(x.heavy_long for x in workouts),
            race=race,
        )

    def says(self, w: dict[str, Any], workouts: tuple[Workout, ...], race: date | None) -> str:
        """The week in a sentence: what it is for, and its hardest training."""
        tr = self.tr
        main = list(dict.fromkeys(x.name for x in workouts if x.key or x.heavy_long or x.test))
        named = f" {tr('and')} ".join(f'"{n}"' for n in main[:2])
        if race:
            return str(tr("Short and easy, so that you start fresh. Your race is this week."))
        if w["kind"] == "taper":
            first = tr("You train less now, so that you start fresh.")
        elif w["kind"] == "recovery":
            first = tr("A lighter week, to recover and grow stronger.")
        elif not main:
            return str(tr("No hard training this week: everything is easy."))
        else:
            return str(tr("The most important training this week: {what}.", what=named))
        if main:
            return f"{first} {tr('The most important training this week: {what}.', what=named)}"
        return str(first)

    def about(self, km: float | None) -> str:
        if not km:
            return ""
        return f"±{self.number(km)} km"

    def number(self, x: float) -> str:
        return number(x, self.language)

    # --- workouts -----------------------------------------------------------------------------

    def workout(self, s: dict[str, Any]) -> Workout:
        tr, sport = self.tr, s["sport"]
        day = date.fromisoformat(s["date"])
        strength = sport in EXERCISES
        groups = () if strength else self.groups(s)
        said = words.WORKOUTS[s["template"]]
        flat = [(g.times, x) for g in groups for x in g.steps]
        km = self.km(sport, flat)
        role = s.get("role")
        race_pace = any(x.what == str(tr(words.RACE_PACE)) for _, x in flat)
        levels = {x.level for _, x in flat if x.level and not x.rest}
        self.used_levels.setdefault(sport, set()).update(levels)
        rendered = self.cue(s)
        return Workout(
            id=s["id"],
            date=day,
            day=format_user_short_day(day, self.language),
            sport=sport,
            sport_name=str(tr(words.SPORTS[sport])),
            template=s["template"],
            name=self.name(s, said),
            minutes=int(s["minutes"]),
            length=length(s["minutes"], tr),
            km=km,
            distance=self.about(km),
            load=_half_up(s["counts"]),
            key=plan_preferences.is_key(s),
            hard=bool(s["hard"]),
            long=role == "long",
            heavy_long=role == "long" and race_pace,
            test=s["template"] in TESTS,
            groups=groups,
            exercises=tuple(self.exercises(s)) if strength else (),
            feel=self.feels_like([x for _, x in flat]),
            how=rendered,
            why=str(tr(said.why)),
        )

    def name(self, s: dict[str, Any], said: words.Workout) -> str:
        """The plain name, with how often and how long: never ``3x6'``."""
        tr, p = self.tr, s.get("params") or {}
        name = str(tr(said.name))
        if s["sport"] in EXERCISES or s["template"] == RIDE_AND_RUN:
            return name
        if (metres := p.get("metres")) and p.get("reps"):
            return f"{name}, {tr('{n} times {m} metres', n=p['reps'], m=metres)}"
        if p.get("hundreds"):
            return f"{name}, {tr('{m} metres', m=int(p['hundreds']) * 100)}"
        if p.get("reps") and p.get("work_min"):
            work = self.number(float(p["work_min"]))
            return f"{name}, {tr('{n} times {m} minutes', n=int(p['reps']), m=work)}"
        return name

    def cue(self, s: dict[str, Any]) -> str:
        """The instruction of the template, in words for somebody without training language."""
        method = self.in_measure(s, ans.FEEL) if s.get(ts.MEASURED) else self.base
        text = str((method.values(s["template"]).get("cue") or {}).get(self.language) or "")
        return self.plain(text)

    def plain(self, text: str) -> str:
        for what, instead in words.PLAINER[self.language]:
            text = re.sub(what, instead, text)
        text = re.sub(r"\s+", " ", text).strip(" ;,")
        return re.sub(r"(?:^|(?<=[.!?] ))([a-z])", lambda m: m[1].upper(), text)

    def in_measure(self, s: dict[str, Any], measure: str) -> Any:
        """The workout method with every step in ``measure``, as the season has it."""
        stamp = {**s[ts.MEASURED], "measure": measure}
        key = json.dumps(
            [stamp[k] for k in ("sport", "measure", "race", "shift")] + [stamp.get(ts.PACE)],
            sort_keys=True,
        )
        if key not in self.methods:
            self.methods[key] = plan_templates.measured(
                self.plan.kb,
                self.base,
                stamp["sport"],
                measure,
                stamp["race"],
                float(stamp.get("shift") or 0.0),
                stamp.get(ts.PACE),
            )
        return self.methods[key]

    def groups(self, s: dict[str, Any]) -> tuple[Group, ...]:
        key = json.dumps([s["template"], s["params"], s[ts.MEASURED]], sort_keys=True, default=str)
        if key not in self.written:
            self.written[key] = self.write(s)
        return self.written[key]

    def write(self, s: dict[str, Any]) -> tuple[Group, ...]:
        sport = s["sport"]
        measures = (*self.plan.thresholds.get(sport, {}), ans.FEEL)
        found = {
            m: workout_library.steps_of(s["template"], s["params"], self.in_measure(s, m))
            for m in measures
        }
        if not all(found.values()):
            raise ValueError("a workout of the season has no steps")
        out: list[Group] = []
        for side_by_side in zip(*(found[m] or [] for m in measures), strict=True):
            row = dict(zip(measures, side_by_side, strict=True))
            felt = row[ans.FEEL]
            if felt["kind"] != "repeat":
                out.append(Group(1, (self.step(sport, row),)))
                continue
            inner = zip(*(row[m]["steps"] for m in measures), strict=True)
            steps = tuple(self.step(sport, dict(zip(measures, x, strict=True))) for x in inner)
            out.append(Group(int(felt["times"]), steps))
        return _folded(out)

    def step(self, sport: str, row: dict[str, dict[str, Any]]) -> Step:
        tr, felt = self.tr, row[ans.FEEL]
        kind, aim = felt["kind"], felt.get(plan_templates.EFFORT) or ""
        seconds, metres = felt.get("duration_s"), felt.get("distance_m")
        targets: dict[str, Range] = {}
        for measure, threshold in self.plan.thresholds.get(sport, {}).items():
            target = row[measure].get("target")
            if target and target["type"] == SWIM_ZONE:
                # Open on its slow side, so an easy step has the feel only.
                edges = self.plan.reading["upper_pct"]["pct_pace"]["swim"]
                number = int(target["low"])
                if 2 <= number <= len(edges):
                    low, high = edges[number - 2], edges[number - 1]
                    targets[measure] = self.range(sport, measure, threshold.value, low, high)
            elif target and TARGET.get(target["type"]) == measure:
                targets[measure] = self.range(
                    sport, measure, threshold.value, target["low"], target["high"]
                )
        level = self.level(sport, row)
        rest = kind == "rest" or level is None
        effort = None if rest else self.effort(felt, level or 1)
        how = self.drills.get(felt.get("cue") or "", "") if sport == "swim" else ""
        cadence = felt.get("cadence")
        turns = ""
        if cadence:
            span = self.span(str(cadence[0]), str(cadence[1]))
            turns = str(
                tr("{range} steps a minute", range=span)
                if sport == "run"
                else tr("{range} turns of the pedals a minute", range=span)
            )
        return Step(
            what=self.what(sport, kind, aim, level, felt.get("cue") or ""),
            length=self.step_length(seconds, metres),
            seconds=None if seconds is None else int(seconds),
            metres=None if metres is None else int(metres),
            rest=rest,
            level=None if rest else level,
            targets={} if rest or how else targets,  # a drill is about how, not how fast
            effort=effort,
            feel="" if effort is None else self.feel_text(effort, level or 1),
            turns=turns,
            how=how,
        )

    def level(self, sport: str, row: dict[str, dict[str, Any]]) -> int | None:
        """How hard, from 1 to 7: by the effort the template names, else by its target."""
        said = _RPE.search(row[ans.FEEL].get("cue") or "")
        if said:
            middle = (int(said[1]) + int(said[2] or said[1])) / 2
            below = [i for i, n in enumerate(self.feels["effort"], 1) if n <= middle]
            return below[-1] if below else 1
        if row[ans.FEEL].get(plan_templates.EFFORT) == "test":
            return len(self.feels["effort"])
        for step in row.values():
            target = step.get("target")
            if target and target["type"] == SWIM_ZONE:
                return int(target["low"])
            tables = self.plan.reading["upper_pct"].get((target or {}).get("type")) or {}
            edges = tables.get(ZONE_SPORT[sport])
            if target and edges:
                middle = (target["low"] + target["high"]) / 2
                above = [i for i, top in enumerate(edges, 1) if middle <= top]
                return above[0] if above else len(edges) + 1
        return None

    def effort(self, felt: dict[str, Any], level: int) -> tuple[int, int]:
        said = _RPE.search(felt.get("cue") or "")
        if said:
            return int(said[1]), int(said[2] or said[1])
        found = int(self.feels["effort"][level - 1])
        return found, found

    def what(self, sport: str, kind: str, aim: str, level: int | None, cue: str) -> str:
        """What to do, in a few words: the template's own, else how hard."""
        tr = self.tr
        own = self.plain(_RPE_TEXT.sub("", cue))
        own = own[:1].lower() + own[1:]
        if aim in words.STEPS:
            return str(tr(words.STEPS[aim]))
        if kind == "rest" or level is None:
            return own or str(tr("rest"))
        if kind in ("warmup", "cooldown"):
            return str(tr(words.EASY[kind][sport]))
        if kind == "recovery" and level <= EASY_LEVEL:
            return own or str(tr(words.EASY[kind][sport]))
        if level <= EASY_LEVEL:
            return own if own and sport == "swim" else str(tr(words.EASY["work"][sport]))
        return str(self.feels["words"][self.language][level - 1])

    def step_length(self, seconds: float | None, metres: float | None) -> str:
        tr = self.tr
        if metres is not None:
            return str(tr("{m} metres", m=int(metres)))
        assert seconds is not None
        if seconds < 60:
            return str(tr("{n} s", n=int(seconds)))
        if seconds % 60:
            return str(tr("{m} min {s} s", m=int(seconds) // 60, s=int(seconds) % 60))
        return length(seconds / 60, tr)

    def range(self, sport: str, measure: str, threshold: float, low: float, high: float) -> Range:
        """A share of the threshold as the reader's own numbers."""
        tr = self.tr
        if measure == ans.PACE:  # a share of the speed: the more, the fewer seconds
            slow, fast = threshold / (low / 100), threshold / (high / 100)
            return self.pace(sport, slow, fast)
        few, many = _half_up(threshold * low / 100), _half_up(threshold * high / 100)
        span = self.span(str(few), str(many))
        text = (
            tr("{range} beats a minute", range=span)
            if measure == ans.HEART_RATE
            else tr("{range} watts", range=span)
        )
        return Range(few, many, str(text))

    def pace(self, sport: str, slow: float, fast: float) -> Range:
        span = self.span(_clock(fast), _clock(slow))
        text = (
            self.tr("{range} per 100 m", range=span)
            if sport == "swim"
            else self.tr("{range} per km", range=span)
        )
        return Range(round(slow, 1), round(fast, 1), str(text))

    def span(self, low: str, high: str) -> str:
        return low if low == high else f"{low}{TO}{high}"

    def feel_text(self, effort: tuple[int, int], level: int) -> str:
        span = self.span(str(effort[0]), str(effort[1]))
        talk = self.feels["talk"][self.language][level - 1]
        return f"{self.tr('feel {n} of 10', n=span)}, {talk}"

    def feels_like(self, steps: list[Step]) -> str:
        """How the hardest part that lasts feels."""
        real = [x for x in steps if not x.rest]
        lasting = [x for x in real if x.seconds is None or x.seconds > SHORT_S] or real
        if not lasting:
            return ""
        return _first(max(lasting, key=lambda x: x.level or 0).feel)

    def km(self, sport: str, flat: list[tuple[int, Step]]) -> float | None:
        """A swim has its metres in its steps. A run is its time at the middle of the pace each
        step has; where a step has none (a short fast one), at the threshold pace."""
        if sport == "swim":
            metres = sum(n * (x.metres or 0) for n, x in flat)
            return metres / 1000 if metres else None
        threshold = self.plan.thresholds.get(sport, {}).get(ans.PACE)
        if sport != "run" or threshold is None:
            return None
        metres = 0.0
        for n, x in flat:
            found = x.targets.get(ans.PACE)
            speed = 1000 / threshold.value
            if found:
                speed = (1000 / found.low + 1000 / found.high) / 2
            metres += n * ((x.seconds or 0) * speed if x.metres is None else x.metres)
        return _half_up(metres / 500) / 2

    # --- strength -----------------------------------------------------------------------------

    def exercises(self, s: dict[str, Any]) -> Iterator[Exercise]:
        tr, library = self.tr, self.plan.library
        made = workout_library.render(
            s["template"], self.language, self.base, on=date.fromisoformat(s["date"]), **s["params"]
        )
        block = garmin_strength.parse_block(made["text"])
        for x in block.steps if block else ():
            code = f"{x.category}/{x.name}" if x.category else None
            found = exercise_library.resolve(library, code, x.label) if x.sets and code else None
            entry = library.get(found) if found else None
            if found:
                self.used_exercises[found] = None
            name, _, tip = x.label.partition(": ")
            if entry:
                name = entry["name"][self.language]
                tip = tip or x.label.partition(", ")[2]
            each = len(x.sides) > 1
            amount = f"{x.reps}" if x.reps else self.step_length(x.seconds or 0, None)
            if x.kind not in ("warmup", "cooldown"):
                amount = f"{x.sets} {TIMES} {amount}"
            yield Exercise(
                id=found,
                name=_first(name),
                amount=f"{amount} {tr('per side')}" if each else amount,
                sets=x.sets,
                reps=x.reps,
                seconds=x.seconds,
                each_side=each,
                rest_s=x.rest,
                tip=_first(self.plain(tip)),
                weight=bool(entry and entry.get("loaded")),
            )

    def explained(self) -> Iterator[Explained]:
        for ident in self.used_exercises:
            entry = self.plan.library.entries[ident]
            yield Explained(
                ident,
                _first(entry["name"][self.language]),
                tuple(self.plain(x) for x in entry["steps"][self.language]),
                tuple(self.plain(x) for x in (entry.get("mistakes") or {}).get(self.language, ())),
            )

    # --- around the weeks ---------------------------------------------------------------------

    def steered(self, sport: str) -> str:
        """What a sport goes by: the visitor's wish when its threshold is known, else the one
        of the way of training, else feel."""
        known = self.plan.thresholds.get(sport, {})
        wish = self.plan.answers.measure
        if wish in known or wish == ans.FEEL:
            return str(wish)
        found = str(self.plan.season[ts.RECORD]["measures"].get(sport) or ans.FEEL)
        return found if found in known else ans.FEEL

    def outlook(self, every: list[Workout]) -> Outlook:
        tr, season = self.tr, self.plan.season
        found = season["outlook"]
        reasons = [{k: v for k, v in r.items() if k != "minutes"} for r in found["reasons"]]
        block = not self.plan.goal.race
        said = ""
        if found["state"] != "on_course" or (block and reasons):
            flag = {"kind": "template_outlook", **found, "reasons": reasons}
            said = plan_texts.build(flag, self.language) or ""
        if block:
            first = tr(
                "This plan is a block of {n} weeks, without a race at the end.",
                n=len(season["weeks"]),
            )
            text = f"{first} {said}".strip()
        else:
            text = said or str(tr("You are on course for your goal."))
        notes = []
        if not block:
            notes.append(
                tr(
                    "This says whether you have enough time to build up. It says nothing about "
                    "your finish time."
                )
            )
            notes += self.longest(every)
        steps = plan_texts.first_steps(found["reasons"], self.language)
        if steps:
            notes.append(
                tr(
                    "Can you not run {n} minutes yet without a stop? First build up to that with "
                    "walking and running in turn.",
                    n=steps["minutes"],
                )
            )
        guessed = [f for f in self.facts() if f.estimated]
        if guessed:
            notes.append(
                tr(
                    "Your threshold is estimated from your result, not measured. Does a workout "
                    "feel too hard every time? Then take it easier."
                )
            )
        by_feel = [s for s in self.plan.answers.parts if self.steered(s) == ans.FEEL]
        if by_feel and self.plan.answers.measure not in (None, ans.FEEL):
            sports = f" {tr('and')} ".join(str(tr(words.SPORTS[s])).lower() for s in by_feel)
            notes.append(
                tr("For {sports} your threshold is not known, so you train by feel.", sports=sports)
            )
        state = "block" if block else str(found["state"])
        return Outlook(state, self.plain(text), tuple(str(n) for n in notes))

    def longest(self, every: list[Workout]) -> Iterator[str]:
        """What the goal asks of the longest workout per sport, and what it becomes."""
        tr = self.tr
        names = {
            "run": "Your goal asks for a longest run of at least {asks}; in your plan it "
            "becomes {makes}.",
            "ride": "Your goal asks for a longest ride of at least {asks}; in your plan it "
            "becomes {makes}.",
        }
        for sport, asks in (self.plan.season["goal"]["asks"] or {}).items():
            done = [w.minutes for w in every if w.sport == sport]
            if sport in names and done and asks:
                yield str(tr(names[sport], asks=length(asks, tr), makes=length(max(done), tr)))

    def facts(self) -> Iterator[Fact]:
        tr = self.tr
        for sport, found in self.plan.thresholds.items():
            for measure, threshold in found.items():
                yield Fact(
                    sport,
                    str(tr(words.SPORTS[sport])),
                    measure,
                    str(tr(words.THRESHOLDS[measure])),
                    self.range(sport, measure, threshold.value, 100, 100).text,
                    threshold.estimated,
                )

    def legends(self) -> Iterator[Legend]:
        for sport in self.plan.answers.parts:
            levels = sorted(self.used_levels.get(sport) or ())
            if levels:
                name = str(self.tr(words.SPORTS[sport]))
                yield Legend(sport, name, tuple(self.in_legend(sport, n) for n in levels))

    def in_legend(self, sport: str, level: int) -> Level:
        said = [
            x.effort
            for groups in self.written.values()
            for g in groups
            for x in g.steps
            if x.level == level and x.effort
        ]
        usual = int(self.feels["effort"][level - 1])
        return Level(
            level,
            str(self.feels["words"][self.language][level - 1]),
            (min(e[0] for e in said), max(e[1] for e in said)) if said else (usual, usual),
            str(self.feels["talk"][self.language][level - 1]),
            self.zone(sport, level),
        )

    def zone(self, sport: str, level: int) -> dict[str, Range]:
        """The numbers of a level, where the app has a zone that is closed on both sides."""
        out: dict[str, Range] = {}
        own = (self.plan.reading["own"].get(ZONE_SPORT[sport]) or {}).get("zones") or {}
        for measure in self.plan.thresholds.get(sport, {}):
            rows = own.get(ZONES[measure]) or []
            # Running power counts its zones in its own way.
            if level > len(rows) or (sport, measure) == ("run", ans.POWER):
                continue
            row = rows[level - 1]
            if measure == ans.PACE:
                if row.get("slow") and row.get("fast"):
                    out[measure] = self.pace(sport, row["slow"], row["fast"])
            elif row.get("low") and row.get("high"):
                out[measure] = self.beats(measure, row["low"], row["high"])
        return out

    def beats(self, measure: str, low: float, high: float) -> Range:
        return self.range("", measure, 100.0, low, high)

    def terms(self, weeks: tuple[Week, ...], every: list[Workout]) -> Iterator[Term]:
        steps = [x for w in every for g in w.groups for x in g.steps]

        def aims(what: str) -> bool:
            return any(x.what == str(self.tr(what)) for x in steps)

        used = {
            "load": True,
            "feel": bool(steps),
            "threshold": bool(any(self.plan.thresholds.values()))
            or any((x.level or 0) >= HARD_LEVEL for x in steps),
            "strides": aims(words.STEPS["strides"]),
            "intervals": any(g.times > 1 for w in every if w.key for g in w.groups),
            "vo2": any(w.template in WITH_VO2 for w in every),
            "race_pace": aims(words.RACE_PACE),
            "brick": any(w.template in AFTER_BIKE for w in every),
            "key": any(w.key for w in every),
            "heavy_long": any(w.heavy_long for w in every),
            "recovery": any(w.kind == "recovery" for w in weeks),
            "taper": any(w.kind == "taper" for w in weeks),
        }
        for ident, (name, text) in words.GLOSSARY.items():
            if used[ident]:
                yield Term(ident, str(self.tr(name)), str(self.tr(text)))


def _phases(weeks: tuple[Week, ...]) -> tuple[Phase, ...]:
    out: list[Phase] = []
    for w in weeks:
        if out and out[-1].id == w.phase:
            out[-1] = replace(out[-1], last=w.number)
        else:
            out.append(Phase(w.phase, w.phase_name, w.number, w.number))
    return tuple(out)
