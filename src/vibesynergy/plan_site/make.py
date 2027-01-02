"""The plan for a visitor's answers, by the season builder of the app.

The builder reads a database. A ``Maker`` holds one in memory with only the knowledge base, as a
fresh install has it. Every plan gets a copy of its own, also in memory, with the race and the
thresholds of this visitor; it is gone when the plan is made. So two visitors share nothing, and
nothing of them reaches a disk.

Three more things keep them apart and private. The builder runs in an empty context, so no
context variable of a caller or of another plan is seen. The data folder it asks for is a place
that cannot exist (``NOWHERE``). And what is logged while a plan is made loses its text, because
the builder names the race and the goal in its log (``_plain_record``); an unexpected error
comes out as a ``MakeError`` that says only where it happened.
"""

from __future__ import annotations

import contextvars
import logging
import os
import sqlite3
import tempfile
import threading
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import StaticPool

from vibesynergy import i18n
from vibesynergy.core import localisation
from vibesynergy.core.timeutil import utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.plan_site import answers as ans
from vibesynergy.plan_site import words
from vibesynergy.plan_site.answers import Answers
from vibesynergy.query import (
    exercise_library,
    kb_seeds,
    plan_blocks,
    plan_builder,
    plan_methods,
    plan_texts,
    planned_load,
    planning,
    race_predictions,
    start_answers,
    threshold_tests,
    thresholds,
    training,
    workout_library,
    workout_method,
    workout_reading,
)
from vibesynergy.query import plan_templates as pt
from vibesynergy.query import template_season as ts
from vibesynergy.store import db
from vibesynergy.store.schema import calendar_item

# No folder can be below the null device, so nothing is read there and nothing can be written.
NOWHERE = Path(os.devnull) / "none"
RACE = "race"  # the id of the visitor's race in their own copy
ROAD = {"run": "road", "ride": "road", "swim": "open_water", ans.TRIATHLON: "road"}
METRES = {
    "5k": 5000.0,
    "10k": 10_000.0,
    "half": 21_097.5,
    "marathon": 42_195.0,
    "750m": 750.0,
    "1500m": 1500.0,
    "3800m": 3800.0,
}
YEAR = timedelta(days=366)
WEEK = timedelta(days=7)

NUMBERS = {"nl": localisation.region_defaults("nl"), "en": localisation.region_defaults("uk")}


class MakeError(RuntimeError):
    """A plan that went wrong by our own fault. It says where in the code, and nothing of the
    answers."""


@dataclass(frozen=True)
class Goal:
    """What a visitor can train for. Without ``methods`` there is no template for it yet, and
    the site says that it is coming."""

    sport: str
    id: str
    race: bool
    methods: tuple[str, ...]  # the first one is the advice
    measures: tuple[str, ...]

    @property
    def coming(self) -> bool:
        return not self.methods


@dataclass(frozen=True, repr=False)
class Refused:
    """No plan: why, what would help, and the question it is about when it is about one."""

    reason: str
    helps: tuple[str, ...] = ()
    field: str | None = None


@dataclass(frozen=True, repr=False)
class Threshold:
    value: float
    estimated: bool  # worked out from a result, not given


@dataclass(frozen=True, repr=False)
class Plan:
    """A whole plan, in no language yet, with what ``view`` needs to write it out. ``answers``
    are the visitor's with what was filled in for them (the start, the way of training), so the
    same answers give the same plan on a later day."""

    answers: Answers
    goal: Goal
    season: dict[str, Any]
    sessions: tuple[dict[str, Any], ...]  # of the season, each with ``at`` and its load
    kb: dict[str, Any]
    base: workout_method.Method
    thresholds: dict[str, dict[str, Threshold]]  # per sport and measure
    reading: dict[str, Any]  # ``workout_reading.reading``
    library: exercise_library.Library


class Maker:
    """Makes plans from one knowledge base. Safe to use from several threads."""

    def __init__(self, database: bytes) -> None:
        self._database = database
        with self.copy() as engine:
            self.kb = pt.load(engine)
            self._goals = tuple(_goals(engine, self.kb))

    @classmethod
    def open(cls) -> Maker:
        """A maker with the knowledge base of a fresh install. The migrations need a file, so
        the empty database is made in a temporary folder that is gone before the first visitor."""
        if not ts.enabled():
            raise RuntimeError(f"the plan site makes its plans from templates: {ts.ENV} is off")
        _keep_logs_plain()
        with tempfile.TemporaryDirectory(prefix="plan-site-") as folder:
            path = Path(folder) / "knowledge.sqlite"
            engine = db.create_db_engine(path)
            try:
                db.upgrade(engine)
                kb_seeds.install(engine)
            finally:
                engine.dispose()
            file = sqlite3.connect(path)
            try:
                file.execute("PRAGMA journal_mode=DELETE")  # a copy in memory has no log file
                return cls(file.serialize())
            finally:
                file.close()

    def goals(self) -> tuple[Goal, ...]:
        """Every goal the builder knows, per sport; those without a template are ``coming``."""
        return self._goals

    def make(self, a: Answers, today: date) -> Plan | Refused:
        """The plan for these answers, or why there is none. Raises ``MakeError`` only."""
        try:
            return contextvars.Context().run(self._quietly, a, today)
        except Exception as exc:
            where = _where(exc)
        # Outside the handler: the error that caused it holds answers and must not come along.
        raise MakeError(where)

    def _quietly(self, a: Answers, today: date) -> Plan | Refused:
        _QUIET.set(True)
        return _Making(self, a, today).plan()

    @contextmanager
    def copy(self) -> Iterator[Engine]:
        """The knowledge base in a database of its own, in memory only."""
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        try:
            conn.deserialize(self._database)
            conn.execute("PRAGMA temp_store=MEMORY")  # a large sort would go to a file
            conn.execute("PRAGMA foreign_keys=ON")
            engine = create_engine(
                "sqlite://", creator=lambda: conn, poolclass=StaticPool, hide_parameters=True
            )
            try:
                yield engine
            finally:
                engine.dispose()
        finally:
            conn.close()


# --- what is offered ---------------------------------------------------------------------------


def _goals(engine: Engine, kb: dict[str, Any]) -> Iterator[Goal]:
    from_kb = plan_methods.definitions(engine)
    for (sport, name), _said in words.GOALS.items():
        race = name not in ans.NO_RACE
        found: list[str] = []
        first = ""
        if race:
            for key, goal in kb["goals"].items():
                if goal["sport"] == sport and goal.get("distance", goal["race"]) == name:
                    offered = plan_methods.offered(
                        engine, sport, _asked_distance(name), defs=from_kb
                    )
                    fits = {m["id"] for m in offered if m["offered"]}
                    found = [m for m in kb["methods"] if m in fits and ts.has_template(kb, key, m)]
                    first = goal.get("first_choice") or ""
        else:
            block = plan_blocks.goals(kb)[plan_blocks.ident(name, sport)]
            found, first = list(block["methods"]), block.get("first_choice") or ""
        found = [m for m in found if m in words.METHODS]
        found.sort(key=lambda m: m != first)
        yield Goal(sport, name, race, tuple(found), ans.measures(sport))


def _asked_distance(name: str) -> str:
    return "custom" if name in plan_builder.NAMED_KM else name


# --- one plan ----------------------------------------------------------------------------------


class _Making:
    def __init__(self, maker: Maker, a: Answers, today: date) -> None:
        self.maker, self.a, self.today = maker, a, today
        self.tr = i18n.translator(a.language)

    def plan(self) -> Plan | Refused:
        a, tr = self.a, self.tr
        goal = next((g for g in self.maker.goals() if (g.sport, g.id) == (a.sport, a.goal)), None)
        if goal is None:
            return Refused(tr("Choose a goal."), field="goal")
        if goal.coming:
            return Refused(
                tr("There is no plan for this goal yet."),
                (tr("Choose another goal."),),
                "goal",
            )
        method = a.method or goal.methods[0]
        if method not in goal.methods:
            return Refused(
                tr("This way of training does not fit this goal."),
                (tr("Choose one of the ways of training that the page offers for it."),),
                "method",
            )
        a = self.a = replace(a, method=method, start=a.start or ts.next_start(self.today))
        refused = self.dates(goal)
        if refused:
            return refused
        with self.maker.copy() as engine:
            return self.season(engine, goal)

    @property
    def on(self) -> date:
        """The day the builder takes for today: the one before the start, whatever day it
        really is. So a plan that is made again later is the same plan."""
        assert self.a.start
        return self.a.start - timedelta(days=1)

    def dates(self, goal: Goal) -> Refused | None:
        a, tr, start = self.a, self.tr, self.a.start
        assert start
        if start > ts.next_start(self.today) + WEEK or start < self.today - 2 * YEAR:
            return Refused(
                tr("This plan starts too far from now."),
                (tr("Start on Monday {date}.", date=_day(ts.next_start(self.today))),),
                "start",
            )
        if not goal.race:
            return None
        race = a.race_date
        other = tr('No race in sight? Choose "{fit}" or "{base}".', **self.without_race())
        no_race = (other,) if a.sport != ans.TRIATHLON else ()
        if race is None:
            return Refused(
                tr("A plan for a race needs the day of that race."),
                (tr("Fill in the date of a race you have in mind."), *no_race),
                "race_date",
            )
        if race < min(self.today, start):
            return Refused(
                tr("This date is in the past."),
                (tr("Fill in a race that is still to come."),),
                "race_date",
            )
        if race < start + WEEK:
            return Refused(
                tr(
                    "Your race is too soon: the plan starts on Monday {date} and there is no full "
                    "week of training before it.",
                    date=_day(start),
                ),
                (tr("Choose a later race."),),
                "race_date",
            )
        if race > start + YEAR:
            return Refused(
                tr("Your race is more than a year away. That is too far ahead for a good plan."),
                (tr("Choose a race on {date} or earlier.", date=_day(start + YEAR)), *no_race),
                "race_date",
            )
        return None

    def without_race(self) -> dict[str, str]:
        return {"fit": self.tr("Stay fit"), "base": self.tr("Build a base")}

    def season(self, engine: Engine, goal: Goal) -> Plan | Refused:
        a = self.a
        known = self.thresholds(engine)
        if isinstance(known, Refused):
            return known
        for sport, found in known.items():
            for measure, threshold in found.items():
                where, metric = ans.METRIC[sport, measure]
                thresholds.set_value(
                    engine,
                    sport=where,
                    metric=metric,
                    value=threshold.value,
                    method="estimate" if threshold.estimated else "manual",
                    date_set=self.on,
                    today=self.on,
                )
        if goal.race:
            self.add_race(engine)
        settings = plan_builder.validate(self.settings(engine, goal))
        try:
            with plan_builder.pending(settings):
                season = plan_builder.draft(engine, NOWHERE, self.on)
        except plan_builder.Stays as no:
            return self.refused(no.flag)
        except plan_builder.InputError as no:
            return Refused(str(no.say(self.tr)), self.always())
        if (season.get(ts.RECORD) or {}).get("kind") != ts.TEMPLATE:
            return Refused(
                self.tr("These answers together do not make a good plan."), self.always()
            )
        base = _without_swim_gear(workout_method.load(engine))
        kb = plan_blocks.load(engine, settings)
        return Plan(
            answers=a,
            goal=goal,
            season=season,
            sessions=tuple(_sessions(engine, season, base, self.on)),
            kb=kb,
            base=base,
            thresholds=known,
            reading=workout_reading.reading(engine, shared=False),
            library=exercise_library.load(engine),
        )

    def add_race(self, engine: Engine) -> None:
        now = utc_now()
        with engine.begin() as conn:
            conn.execute(
                calendar_item.insert().values(
                    id=RACE,
                    subject_id=1,
                    name=str(self.tr(words.GOALS[self.a.sport, self.a.goal][0])),
                    date=self.a.race_date,
                    priority="A",
                    sport=self.a.sport,
                    distance_m=self.metres(),
                    links={},
                    origin="vibesynergy",
                    created_at=now,
                    updated_at=now,
                )
            )

    def metres(self) -> float | None:
        if self.a.goal in plan_builder.NAMED_KM:
            return plan_builder.NAMED_KM[self.a.goal][2] * 1000
        return METRES.get(self.a.goal) if self.a.sport in ("run", "swim") else None

    def settings(self, engine: Engine, goal: Goal) -> dict[str, Any]:
        a = self.a
        assert a.start
        out: dict[str, Any] = {
            ts.SETTING: ts.TEMPLATE,
            "sport": a.sport,
            "method": a.method,
            "type": ROAD[a.sport],
            "strength": bool(a.strength),
            ts.START: {
                "day": self.on.isoformat(),
                **{sport: self.now(sport) for sport in a.parts},
            },
        }
        if goal.race:
            out = {**plan_builder.as_distance(out, a.goal), "goal": {"race": RACE}}
        else:
            until = plan_blocks.last_day(engine, a.start).isoformat()
            out["goal"] = {"none": True, plan_blocks.BLOCK: a.goal, "until": until}
        if a.days is not None:
            out["training_days"] = list(a.days)
        if a.long_day is not None and a.sport != "swim":
            key = "long_run_days" if a.sport == "run" else "long_ride_days"
            out["preferences"] = {key: [a.long_day]}
        if a.hours_max is not None:
            out["hours_max"] = a.hours_max
        return out

    def now(self, sport: str) -> dict[str, float | None]:
        now = self.a.of(sport)
        levels = start_answers.faster_levels(self.maker.kb, sport)
        return {
            "week": now.week_min,
            "longest": now.longest_min,
            "quality": levels[now.faster] if now.faster else None,
            ts.SESSIONS: now.sessions,
        }

    def thresholds(self, engine: Engine) -> dict[str, dict[str, Threshold]] | Refused:
        """What the visitor gave, and else what a result says."""
        out: dict[str, dict[str, Threshold]] = {}
        proto = threshold_tests.protocol(engine)
        for sport in self.a.parts:
            now = self.a.of(sport)
            found = {m: Threshold(v, estimated=False) for m, v in now.thresholds}
            if now.result:
                measure, value = _from_result(sport, now.result, proto)
                low, high = thresholds.RANGES[ans.METRIC[sport, measure][1]]
                if value is None or not low <= value <= high:
                    return Refused(
                        self.tr(
                            "We cannot work with this result: the time and the distance do not "
                            "fit together, or it was too short or too long."
                        ),
                        (self.tr("Fill in another result, or choose that you don't know."),),
                        f"now.{sport}.result",
                    )
                found.setdefault(measure, Threshold(value, estimated=True))
            out[sport] = found
        return out

    # --- why not ------------------------------------------------------------------------------

    def refused(self, flag: dict[str, Any]) -> Refused:
        """The builder's "no" for a visitor, who has no settings, calendar or other plan."""
        tr, helps = self.tr, flag.get("helps") or {}
        lacks = "; ".join(plan_texts.lacks(flag.get("lacks") or [], self.a.language))
        ways = self.helps(helps, flag.get("more"))
        steps = plan_texts.first_steps(flag.get("lacks") or [], self.a.language)
        if steps:
            ways.append(
                tr(
                    "Can you not run {n} minutes yet without a stop? First build up to that with "
                    "walking and running in turn.",
                    n=steps["minutes"],
                )
            )
        if flag["kind"] == "template_no_time":
            reason = {
                "time": tr("There is too little time until your race to build up well."),
                "days": tr("You have too few training days for this goal."),
                "hours": tr("You have too few hours a week for this goal."),
                "mix": tr("With these answers a plan does not get you ready for this goal."),
            }[plan_texts.short_of(helps)]
        elif flag.get("max"):
            reason = tr(
                "In its fullest week this goal asks for more than your {max} hours.",
                max=number(flag["max"], self.a.language),
            )
        else:
            reason = tr("These answers together do not make a good plan.")
        if lacks:
            reason = f"{reason} {tr('It would reach: {lacks}.', lacks=lacks)}"
        return Refused(str(reason), tuple(str(w) for w in ways) or self.always())

    def helps(self, helps: dict[str, Any], more: dict[str, Any] | None) -> list[str]:
        tr, out = self.tr, []
        if helps.get("from"):
            day = date.fromisoformat(helps["from"])
            out.append(tr("A race on {date} or later.", date=_day(day)))
        for given in (helps.get("more"), more, helps.get("days") and {"days": helps["days"]}):
            if given:
                out.append(self.more(given))
        if helps.get("goal"):
            name = words.GOALS.get((self.a.sport, helps["goal"]))
            if name:
                out.append(tr("Another goal on the same day: {goal}.", goal=tr(name[0])))
        return [str(x) for x in out]

    def more(self, given: dict[str, Any]) -> str:
        tr = self.tr
        what = []
        if given.get("days"):
            what.append(tr("{n} training days a week", n=given["days"]))
        if given.get("hours"):
            what.append(tr("{n} hours a week", n=number(given["hours"], self.a.language)))
        said = f" {tr('and')} ".join(str(w) for w in what)
        if given.get("from"):
            day = _day(date.fromisoformat(given["from"]))
            return str(tr("{what}, and a race on {date} or later.", what=said, date=day))
        return f"{said}."

    def always(self) -> tuple[str, ...]:
        tr = self.tr
        ways = (
            tr("More training days or more hours a week."),
            tr("A later race or a shorter distance.")
            if self.a.race_date
            else tr("Another goal or another way of training."),
        )
        return tuple(str(w) for w in ways)


def number(x: float, language: str) -> str:
    """A number as the visitor's language writes it, with at most one decimal."""
    return localisation.number(x, 0 if float(x).is_integer() else 1, NUMBERS[language])


def _without_swim_gear(method: workout_method.Method) -> workout_method.Method:
    """Nobody asked which swimming gear the visitor has: every drill in its plain form."""
    drills = {**method.settings[workout_method.SWIM_DRILLS], "equipment": []}
    return replace(method, settings={**method.settings, workout_method.SWIM_DRILLS: drills})


def _from_result(
    sport: str, result: tuple[float, ...], proto: dict[str, Any]
) -> tuple[str, float | None]:
    """The measure and the threshold that a race or a test tells."""
    if sport == "run":
        metres, seconds = result
        hour = race_predictions.hour_metres(seconds, metres)
        return ans.PACE, round(race_predictions.HOUR / hour * 1000, 1) if hour else None
    if sport == "ride":
        return ans.POWER, float(threshold_tests.ftp_from(result[0], proto))
    return ans.PACE, threshold_tests.css_from(result[0], result[1], proto)


def _sessions(
    engine: Engine, season: dict[str, Any], base: workout_method.Method, on: date
) -> Iterator[dict[str, Any]]:
    """Every workout in order, with its id, what it counts as load and whether it makes a hard
    day, by the rules of the app."""
    loads = planning.SessionLoads(
        inputs=training.threshold_timeline(engine).on(on), rates={}, recent=None
    )
    hard, methods = ts.HardDays(engine, base), ts.Methods(engine)
    for week in season["weeks"]:
        seen: dict[str, int] = {}
        for s in week["sessions"]:
            at = f"{s['date']}-{s['sport']}"
            seen[at] = seen.get(at, 0) + 1
            steps = None
            if s["sport"] in planned_load.ENDURANCE:
                steps = workout_library.steps_of(s["template"], s["params"], methods(s, base))
            found = planned_load.planned_load(
                steps or [],
                s["sport"],
                loads.inputs,
                seconds=60 * float(s["minutes"]),
                rate_per_hour=loads.per_hour,
            )
            yield {
                **s,
                "id": f"{at}-{seen[at]}",
                "week": week["start"],
                "counts": found[0] if found else 0.0,
                "hard": hard(s) if s.get(ts.MEASURED) else s.get("load") == "hard",
            }


def _day(day: date) -> str:
    return format_user_date(day)


# --- logs and errors ---------------------------------------------------------------------------

_QUIET: contextvars.ContextVar[bool] = contextvars.ContextVar("plan_site_quiet", default=False)
_LOGS = threading.Lock()
LEFT_OUT = "left out: about a visitor's plan"


def _keep_logs_plain() -> None:
    """From now on a log line that is written while a plan is made has no text of its own. Any
    other line of this process stays as it is."""
    with _LOGS:
        before = logging.getLogRecordFactory()
        if not isinstance(before, _PlainRecords):
            logging.setLogRecordFactory(_PlainRecords(before))


class _PlainRecords:
    def __init__(self, before: Callable[..., logging.LogRecord]) -> None:
        self.before = before

    def __call__(
        self,
        name: str,
        level: int,
        path: str,
        line: int,
        msg: Any,
        args: Any,
        exc: Any,
        *rest: Any,
        **more: Any,
    ) -> logging.LogRecord:
        if _QUIET.get():
            msg, args, exc = LEFT_OUT, (), None
        return self.before(name, level, path, line, msg, args, exc, *rest, **more)


def _where(exc: BaseException) -> str:
    """The kind of error and the line of our code it came from, without its message."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if "vibesynergy" in f.filename]
    last = f" at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else ""
    return f"the plan could not be made: {type(exc).__name__}{last}"
