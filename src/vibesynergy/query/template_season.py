"""A plan from a plan template, in the shape the plan builder stores
(docs/design/plan-templates.md, "A plan from a template").

:func:`answer` reads the builder's settings and gives the season as ``plan_builder._season``
does, made from a template, or the reasons (codes) why no template fits; then the week
calculation of before builds it. It is only asked with the builder setting
``builder = "template"``, which the plan form sets, and not at all with the environment variable
``VIBESYNERGY_PLAN_TEMPLATES=0``: a plan that is under way keeps the builder that made it.
When in doubt a template does not fit: a plan is whole or it is not made.

A workout of a template plan is made with :func:`plan_templates.measured`: an effort per step,
in the athlete's measure. Its stamp records that (``measured``), and :func:`method_for` gives
the workout method for a stamp, so a session is built, checked and recognised again the way it
was made. A stamp without it gets the method it was handed: nothing changes for it.

A plan that is under way is never made again from scratch. The revision that stored it holds
which builder made it, from which start and in which size (``builder`` in its cause);
the weeks behind the athlete go to ``season(done=...)`` as they were really done.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import cached_property, lru_cache
from itertools import combinations, pairwise, takewhile
from pathlib import Path
from typing import Any, NamedTuple

from sqlalchemy import Engine, func, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import (
    goal_time,
    plan_blocks,
    template_blocks,
    template_events,
    template_races,
    workout_model,
)
from vibesynergy.query import plan_templates as pt
from vibesynergy.query import template_match as tm
from vibesynergy.query import triathlon_templates as tt
from vibesynergy.query.stream_spans import MAX_GAP_S
from vibesynergy.query.workout_method import EFFORT, Method

log = logging.getLogger(__name__)

#: What an easy session of a sport is: its long one and any other.
CALM = {
    "run": ("run_long", "run_easy"),
    "ride": ("ride_long", "ride_endurance"),
    "swim": ("swim_long", "swim_technique"),
}
ROW = "row"  # with a session of a week behind: the stored row it was read from
RUNNING = "running"  # in a season: the days still to come of the week that is running

ENV = "VIBESYNERGY_PLAN_TEMPLATES"
SETTING = "builder"  # the builder setting: the plan's own choice
START = "starting_point"  # the builder setting: what the athlete says about where they are
AGAIN = "again"  # in those answers: the Monday from which the plan starts again with them
SHORT_OF_GOAL = "short_of_goal"  # the builder setting: the goal the athlete takes a plan short of
# The builder setting: what the athlete leaves out of the plan for one goal (``goal``: its key),
# because a template cannot hold it (``what``: codes of ``LEAVABLE``).
LEAVE_OUT = "leave_out"
# They do not exist while plan templates are switched off.
SETTINGS = (SETTING, START, SHORT_OF_GOAL, LEAVE_OUT)
TEMPLATE = "template"
WEEKS = "weeks"  # the week calculation of before
RUN_KM = "run_km"  # in the record of a custom run: the kilometres it was made for
BUILDERS = (TEMPLATE,)
LIGHTER = "lighter"  # in a replan: the weeks follow on what was done, also short of the goal
NO_OUTLOOK = "template_outlook"  # in a season of the week calculation: why no template's
WHY = "outlook"  # in that proposal: what the goal lacked when it was made
FOR = "for"  # in that proposal, and in the flag of a plan that stays: the plan's goal (its key)
PACE = "pace"  # in the record and a stamp: what race pace is next to the goal time
GOAL_TIME = "goal_time"  # in the record: the goal time race pace follows, in seconds, or None
SHORT = "short"  # in the record: what the goal lacked when the plan was stored short of it
TIGHT = "tight"  # in the record: what the goal lacked when only a holiday made the plan tight
BECAUSE = "because"  # in an outlook: what makes the season tight
HOLIDAY = "holiday"
RACE = "race"
AIMS = "aims"  # in the record: the plan was made with the aims for swimming (``tt.AIM``)
HOLIDAYS = "holidays"  # in the record: the holidays that made the plan tight, as first and end
OFFERED_BY = "builder"  # the author of a proposal the app makes by itself
ACTIVITIES = "activities"  # the dataset of a source that holds what was done
FOLLOWS_S = 1800.0  # a recording that begins this soon after the one before goes on with it
MEASURED = "measured"  # in a stamp and in a built session: how its workout was made
CHOICE = "choice"  # kept with a revision: the settings before and after the change that made it
COACH = "coach"  # in a record (``by``): the AI coach made the plan, from the plan form
RECORD = "builder"  # in a season and in the cause of the revision that stored it

# Why no template fits, as codes.
NOT_CHOSEN = "not_chosen"
NO_RACE = "no_race"
TOO_CLOSE = "too_close"
TOO_FAR = "too_far"
GOAL = "goal"
METHOD = "method"
SPORT_METHODS = "sport_methods"
ROAD_TYPE = "road_type"  # only in records of before: a trail race has a template too
RACE_BETWEEN = "race_between"
FIXED_MOMENTS = "fixed_moments"
EVENTS = "events"
RACE_BLOCKS = "race_blocks"
EQUIPMENT = "equipment"
RHYTHM = "rhythm"
BEGINS_CALM = (
    "begins_calm"  # of a sport in the record: from what it begins as easily as from nothing
)
LITTLE = 120  # minutes a week: who does more than this never got less than who does nothing
AIM_TRIES = 3  # how often the weeks above the hours get less swimming than the aim
ROUNDED = 0.01  # of the load of a season: so much is the rounding of whole workouts
BEGIN = "begin"  # of the record: the hours a week that the season's race blocks start from
TAPER = "taper_weeks"
RECENT = "recent"
CALM_START = "calm_start"
HOURS = "hours"
FAULTS = "faults"
NOT_ENOUGH = "not_enough"
RUNNING_PLAN = "running_plan"
REASONS = (
    NOT_CHOSEN,
    NO_RACE,
    TOO_CLOSE,
    TOO_FAR,
    GOAL,
    METHOD,
    SPORT_METHODS,
    ROAD_TYPE,
    RACE_BETWEEN,
    FIXED_MOMENTS,
    EVENTS,
    RACE_BLOCKS,
    EQUIPMENT,
    RHYTHM,
    TAPER,
    RECENT,
    CALM_START,
    HOURS,
    FAULTS,
    NOT_ENOUGH,
    RUNNING_PLAN,
)
# What stays in the calendar when a plan leaves it out, and the settings a plan can go without.
IN_CALENDAR = (RACE_BETWEEN, FIXED_MOMENTS, EVENTS)
UNUSED = (SPORT_METHODS, RACE_BLOCKS, RHYTHM, TAPER, RECENT, CALM_START)
LEAVABLE = (*IN_CALENDAR, *UNUSED)
NAMED_EVENTS = 3  # so many are named; more are "an event in these weeks"
LATER_WEEKS = 52  # so much later a race is looked at when there is not enough time
SOON_WEEKS = 12
# The template's roles as the builder names them.
ROLES = {"key": "key1", "css": "key1", "easy": "easy", "strides": "easy"}
# The measure of a sport needs one of these thresholds (``plan_templates.THRESHOLD``).
THRESHOLD_SPORT = {"run": "run", "ride": "bike", "swim": "swim"}
# The fields of the athlete's own starting point, with the most a form takes (input limits).
MOST_MINUTES = {"longest": 24 * 60, "week": 40 * 60, "quality": 4 * 60}

# And how many sessions a usual week has: the page and the AI coach use it, the season does not.
SESSIONS = "sessions"
MOST = {**MOST_MINUTES, SESSIONS: 21}
OWN_DAYS = "days"  # per field the day it was said, when that is not the day of all answers
MOST_KEY = 200  # the most characters of the key of a goal
ESTIMATED = "estimated"  # the fields the athlete did not say: worked out, and let stand
# Per measure the column of a recording that holds it, and the athlete's threshold for it.
RECORDED = {
    "run": {"heart_rate": ("hr", "lthr"), "pace": ("speed", "threshold_pace")},
    "ride": {"heart_rate": ("hr", "lthr"), "power": ("power", "ftp")},
}


def enabled() -> bool:
    """The switch: on unless the environment says 0."""
    return os.environ.get(ENV, "").strip() != "0"


def setting(value: Any) -> str:
    """The builder setting, checked."""
    if value not in BUILDERS:
        raise ValueError(f"plan_builder.{SETTING}: one of {', '.join(BUILDERS)}")
    return str(value)


def short_of_goal(value: Any) -> str:
    """The athlete's choice to have a plan although there is not enough time for the goal,
    checked: the goal it is about (its key, from the answer that there is not enough time).
    Another goal or date is another question."""
    return _goal_key(value, SHORT_OF_GOAL)


def _goal_key(value: Any, name: str) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= MOST_KEY or value.count(":") != 4:
        raise ValueError(f"plan_builder.{name}: the goal of the plan")
    date.fromisoformat(value.rpartition(":")[2])
    return value


def leave_out(value: Any) -> dict[str, Any]:
    """What the athlete leaves out of the plan for one goal, checked."""
    if not isinstance(value, dict) or set(value) != {"goal", "what"}:
        raise ValueError(f"plan_builder.{LEAVE_OUT}: a goal and what to leave out of its plan")
    what = value["what"]
    if not isinstance(what, list) or not what or not all(w in LEAVABLE for w in what):
        raise ValueError(f"plan_builder.{LEAVE_OUT}.what: some of {', '.join(LEAVABLE)}")
    return {"goal": _goal_key(value["goal"], LEAVE_OUT), "what": sorted(set(what))}


def _left_out(current: dict[str, Any], key: str) -> set[str]:
    chosen = current.get(LEAVE_OUT) or {}
    return set(chosen["what"]) if chosen.get("goal") == key else set()


def starting_point(value: Any) -> dict[str, Any]:
    """The athlete's own answers about where they are, checked: ``day`` (when they said it)
    and per sport ``longest`` (their longest session of the last month), ``week`` (a usual
    week) and ``quality`` (the most minutes at or above threshold in one session; 0: none),
    in minutes. A field that is left out is read from what they did; None says that they do
    not know, and the season then starts with care. ``sessions``: how many a usual week has.
    ``days`` has the day of a field that was said earlier than the others, and ``estimated``
    names the fields that are an estimate and no answer: the season starts from them too, and
    nothing says that the athlete said so. ``again``: a Monday; a plan that began before it is
    made again from there with these answers, instead of going on from its own start."""
    if not isinstance(value, dict) or set(value) - {"day", AGAIN, *THRESHOLD_SPORT}:
        raise ValueError(f"plan_builder.{START}: a day, and per sport the answers")
    if not isinstance(value.get("day"), str):
        raise ValueError(f"plan_builder.{START}.day: the day of the answers")
    out: dict[str, Any] = {"day": date.fromisoformat(value["day"]).isoformat()}
    if value.get(AGAIN) is not None:
        monday = date.fromisoformat(str(value[AGAIN]))
        if monday.weekday():
            raise ValueError(f"plan_builder.{START}.{AGAIN}: a Monday")
        out[AGAIN] = monday.isoformat()
    for sport in THRESHOLD_SPORT:
        if sport not in value:
            continue
        said = value[sport]
        if not isinstance(said, dict) or set(said) - {*MOST, OWN_DAYS, ESTIMATED}:
            raise ValueError(f"plan_builder.{START}.{sport}: {', '.join(MOST)}")
        fields = {k: v for k, v in said.items() if k in MOST}
        for key, minutes in fields.items():
            if minutes is None:
                continue
            number = isinstance(minutes, (int, float)) and not isinstance(minutes, bool)
            if not number or not 0 <= minutes <= MOST[key]:  # refuses not-a-number too
                unit = "" if key == SESSIONS else " minutes"
                raise ValueError(f"plan_builder.{START}.{sport}.{key}: 0 to {MOST[key]}{unit}")
        if fields:
            out[sport] = {
                **{k: None if v is None else float(v) for k, v in fields.items()},
                **_about(sport, fields, said),
            }
    return out


def _about(sport: str, fields: dict[str, Any], said: dict[str, Any]) -> dict[str, Any]:
    """What an answer says about its fields, checked: their own days, and which are estimates."""
    days, guessed = said.get(OWN_DAYS) or {}, said.get(ESTIMATED) or []
    if not isinstance(days, dict) or set(days) - set(fields):
        raise ValueError(f"plan_builder.{START}.{sport}.{OWN_DAYS}: a day per answer")
    if not isinstance(guessed, list) or not all(
        isinstance(k, str) and fields.get(k) is not None for k in guessed
    ):
        raise ValueError(f"plan_builder.{START}.{sport}.{ESTIMATED}: the fields that are one")
    out: dict[str, Any] = {}
    if days:
        out[OWN_DAYS] = {k: date.fromisoformat(str(v)).isoformat() for k, v in days.items()}
    if guessed:
        out[ESTIMATED] = sorted(set(guessed))
    return out


def said(current: dict[str, Any], sport: str, today: date) -> dict[str, float | None]:
    """What the athlete says in the settings about where they are in ``sport``. It goes before
    what was recorded, for as long as it is about the same days as that is."""
    found = (current.get(START) or {}).get(sport) or {}
    return {k: found[k] for k in _counting(current, sport, today) if k in MOST_MINUTES}


def answered(current: dict[str, Any], sport: str, today: date) -> dict[str, str]:
    """The fields of ``sport`` that are the athlete's own answer and still count, each with
    the day it was said. An estimate is none."""
    guessed = ((current.get(START) or {}).get(sport) or {}).get(ESTIMATED) or ()
    return {k: d for k, d in _counting(current, sport, today).items() if k not in guessed}


def _counting(current: dict[str, Any], sport: str, today: date) -> dict[str, str]:
    """The fields of ``sport`` in the settings that are recent enough, with their day."""
    found = current.get(START) or {}
    fields = found.get(sport) or {}
    days = {k: (fields.get(OWN_DAYS) or {}).get(k, found["day"]) for k in fields if k in MOST}
    return {
        k: day
        for k, day in days.items()
        if 0 <= (today - date.fromisoformat(day)).days <= pt.RECENT_DAYS
    }


# --- the method for a stamp -------------------------------------------------------------------


def _hard_block(s: dict[str, Any]) -> bool:
    """Whether a session is hard training of a race block."""
    return bool(s.get("block")) and s.get("load") == "hard"


def session_role(made: dict[str, Any]) -> str:
    """The role a template gave a session (``MEASURED`` of its stamp), as the builder names it."""
    role = str(made.get("role") or "")
    return "key2" if role == "key" and made.get("rank") == 4 else ROLES.get(role, role)


class HardDays:
    """Which sessions of a template make their day a hard one, by the template's own rules: a
    key session or a test, or so many minutes of hard work. A short set at CSS pace is none."""

    def __init__(self, engine: Engine | None, base: Any) -> None:
        self.base = base
        self.kb = pt.load(engine)
        self.methods = Methods(kb=self.kb)
        self.found: dict[str, bool] = {}

    def __call__(self, session: dict[str, Any]) -> bool:
        made, params = session[MEASURED], session.get("params") or {}
        if made.get("role") in ("key", "test") and session.get("role") != "easy":
            return True
        known = repr((session.get("template"), sorted(params.items()), sorted(made.items())))
        if known not in self.found:
            self.found[known] = self._hard(session, made, params)
        return self.found[known]

    def _hard(self, session: dict[str, Any], made: dict[str, Any], params: dict[str, Any]) -> bool:
        rules, own = self.kb["rules"], {"template": session.get("template"), "params": params}
        try:
            x = pt._session(  # pyright: ignore[reportPrivateUsage]
                self.methods({MEASURED: made}, self.base), own
            )
        except (KeyError, LookupError, TypeError, ValueError):  # no workout of a template now
            return session.get("load") == "hard"
        if made.get("sport") == "swim":
            return x["threshold"] >= rules["hard_swim_minutes"]
        return pt._hard(rules, x)  # pyright: ignore[reportPrivateUsage]


class Methods:
    """:func:`method_for` for many stamps: the article is read once."""

    def __init__(self, engine: Engine | None = None, kb: dict[str, Any] | None = None) -> None:
        self.engine, self.kb = engine, kb

    def __call__(self, stamp: Any, base: Any) -> Any:
        found = stamp.get(MEASURED) if isinstance(stamp, dict) else None
        if not isinstance(found, dict) or base is None:
            return base
        if self.kb is None:
            self.kb = pt.load(self.engine) if self.engine is not None else _shipped()
        try:
            return pt.measured(
                self.kb,
                base,
                str(found["sport"]),
                str(found["measure"]),
                str(found["race"]),
                float(found.get("shift") or 0.0),
                found.get(PACE),
            )
        except (KeyError, TypeError, ValueError):
            # An article or a method version that does not know it: as it was handed over.
            return base


@lru_cache(maxsize=1)
def _shipped() -> dict[str, Any]:
    """The article as shipped with the app, read once."""
    return pt.load(None)


def method_for(stamp: Any, base: Any, engine: Engine | None = None) -> Any:
    """The workout method that builds the workout of ``stamp`` (a stored stamp, or a session
    of the builder): ``base`` itself, or for a workout of a plan template ``base`` with the
    efforts of its steps in the measure, for the race and with the shift it was made with.
    Language, equipment and agreements of ``base`` stay."""
    return Methods(engine)(stamp, base)


# --- which builder a plan has -----------------------------------------------------------------


def stored(engine: Engine, plan_id: str | None) -> dict[str, Any] | None:
    """What the newest revision that says so holds about the plan's builder."""
    found = next(iter(_records(engine, plan_id)), None)
    if found is None or found.get("kind") == TEMPLATE:
        return found
    return _with_km(engine, plan_id, found)


def _with_km(engine: Engine, plan_id: str | None, record: dict[str, Any]) -> dict[str, Any]:
    """The record of a run the week calculation made for a custom distance, with the kilometres
    its goal note says it was made for (``RUN_KM``), and in its key the name of these. Not one
    the AI coach made: that has no such note."""
    from vibesynergy.query import plan_builder, plan_revision
    from vibesynergy.store.schema import plan_revision as table

    parts = str(record.get("key") or "").split(":")
    if parts[:2] != ["run", "custom"]:
        return record
    with engine.connect() as conn:
        rows = conn.execute(
            select(table.c.cause, table.c.flags)
            .where(table.c.plan_id == plan_id, table.c.status == plan_revision.APPLIED)
            .order_by(table.c.id.desc())
        )
        for cause, flags in rows:
            notes = [f for f in flags or [] if f.get("kind") == "goal_build"]
            if km := ((notes[0] if notes else {}).get("custom_km") or {}).get("run"):
                custom = {"sport": "run", "distance": "custom", "custom": {"run_km": km}}
                parts[1] = str(plan_builder.named_distance(custom))
                return {**record, "key": ":".join(parts), RUN_KM: km}
            if isinstance((cause or {}).get(RECORD), dict):
                break  # what is older is of a plan before this one
    return record


def taper_of(
    engine: Engine, plan_id: str | None, record: dict[str, Any], current: dict[str, Any]
) -> int | None:
    """The weeks of the taper in the plan from a template for the race these settings ask, the
    race week included; None without such a plan."""
    from vibesynergy.store.schema import plan_week as w

    if record.get("kind") != TEMPLATE or plan_blocks.is_key(str(record.get("key"))):
        return None
    race = _race_of(record)
    if not _same_goal(record, _key(current, race)):
        return None
    with engine.connect() as conn:
        phases = conn.execute(
            select(w.c.phase)
            .where(w.c.plan_id == plan_id, w.c.monday <= race)
            .order_by(w.c.monday.desc())
        ).scalars()
        return len([*takewhile(lambda phase: phase in ("taper", "race"), phases)]) or None


def _records(engine: Engine, plan_id: str | None) -> list[dict[str, Any]]:
    """What the plan's revisions hold about its builder, the newest first."""
    from vibesynergy.query import plan_revision
    from vibesynergy.store.schema import plan_revision as table

    if not plan_id:
        return []
    with engine.connect() as conn:
        rows = conn.execute(
            select(table.c.cause)
            .where(table.c.plan_id == plan_id, table.c.status == plan_revision.APPLIED)
            .order_by(table.c.id.desc())
        )
        found = [(cause or {}).get(RECORD) for (cause,) in rows]
    return [record for record in found if isinstance(record, dict)]


def _taken_back(engine: Engine, plan_id: str | None, key: str) -> dict[str, Any] | None:
    """The record of the plan from a template that the athlete took back for the same goal:
    choosing the template again goes on from it."""
    last, *before = _records(engine, plan_id) or [{}]
    if last.get("reasons") != [NOT_CHOSEN]:
        return None
    return next((r for r in before if r.get("kind") == TEMPLATE and _same_goal(r, key)), None)


def choice(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any] | None:
    """The settings before and after a change, for the undo of the plan it makes: only for a
    plan from a template. ``again`` is used up by that plan, so it is no part of them."""
    if not enabled() or after.get(SETTING) != TEMPLATE:
        return None
    return {"before": before, "after": _once(after)}


def _once(settings: dict[str, Any]) -> dict[str, Any]:
    """The settings without what counts for one plan: ``again``, and the choice of a plan that
    stays short of its goal."""
    out = {k: v for k, v in settings.items() if k != SHORT_OF_GOAL}
    point = out.get(START)
    if isinstance(point, dict) and AGAIN in point:
        out[START] = {k: v for k, v in point.items() if k != AGAIN}
    return out


def use_up(data_dir: Any) -> None:
    """The plan was made: ``again`` in the settings has done its work, whichever way the plan
    came, and so has ``short_of_goal``. A later change goes on with that plan."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder

    if data_dir is None or not enabled():
        return
    with prefs.LOCK:
        now = plan_builder.chosen_settings(data_dir)
        if (after := _once(now)) != now:
            prefs.save(data_dir, {"plan_builder": after})


def made_by_coach(
    engine: Engine, data_dir: Any, today: date, revision: int, before: dict[str, Any]
) -> None:
    """The athlete applied the plan the AI coach made from the plan form: its revision says so,
    and keeps the settings from ``before``. A later change of a setting then goes on with that
    plan; without this it would look like no plan of the builder, and a new season would take its
    place."""
    from vibesynergy.query import plan_builder, plan_revision

    info = plan_builder.settings(engine, data_dir, today)
    current = info["settings"]
    race = plan_builder._race_date(current, info["races"])  # pyright: ignore[reportPrivateUsage]
    kept: dict[str, Any] = {}
    if undo := choice(before, plan_builder.chosen_settings(data_dir)):
        kept[CHOICE] = undo
    weeks = plan_revision.get(engine, revision)["weeks"]
    if race is not None and weeks:
        first = min(w["monday"] for w in weeks)
        kept[RECORD] = {"kind": WEEKS, "by": COACH, "key": _key(current, race), "first": first}
    if kept:
        plan_revision.note(engine, revision, kept)


def restore(engine: Engine, data_dir: Any, revision: int) -> bool:
    """After the undo of a revision (``plan_revision.revert``): when it took back the choice
    for a template and the plan is one from a template again, the choice comes back too, or
    the next rebuild would undo the undo; and when it was the choosing again, that choice
    goes. What the plan form chose for the plan (``CHOICE``) goes back with it. A newer choice
    stays."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder, plan_changes
    from vibesynergy.store.schema import plan_revision

    if data_dir is None or not enabled():
        return False
    with engine.connect() as conn:
        row = conn.execute(
            select(plan_revision.c.cause, plan_revision.c.plan_id).where(
                plan_revision.c.id == int(revision)
            )
        ).first()
    if row and isinstance(kept := (row.cause or {}).get(CHOICE), dict):
        plan_changes.put_back(data_dir, kept["before"], kept["after"])
        return True
    made = (row.cause or {}).get(RECORD) if row else None
    if row is None or not isinstance(made, dict):
        return False
    left = stored(engine, row.plan_id) or {}
    again = made.get("kind") == TEMPLATE and left.get("reasons") == [NOT_CHOSEN]
    if not again and (made.get("reasons") != [NOT_CHOSEN] or left.get("kind") != TEMPLATE):
        return False
    with prefs.LOCK:
        now = plan_builder.chosen_settings(data_dir)
        if again:
            if now.get(SETTING) != TEMPLATE:
                return False
            kept = {k: v for k, v in now.items() if k != SETTING}
            prefs.save(data_dir, {"plan_builder": kept})
            return True
        if SETTING in now:
            return False
        prefs.save(data_dir, {"plan_builder": {**now, SETTING: TEMPLATE}})
    return True


# --- the answer -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    """A season from a template, or why none fits. ``record``: what the revision keeps when
    the week calculation builds the plan instead. ``notes``: what its season says about it.
    ``outlook``: of the season that was not made, because the goal is out of its reach."""

    season: dict[str, Any] | None = None
    reasons: tuple[str, ...] = ()
    record: dict[str, Any] | None = None
    notes: tuple[dict[str, Any], ...] = ()
    outlook: dict[str, Any] | None = None


@dataclass
class _Asked:
    """What the settings ask, read once."""

    current: dict[str, Any]
    chosen: set[str]
    race: date
    name: str  # of the race
    start: date  # the first Monday that is built
    goal: str
    method: str
    key: str
    upcoming: list[dict[str, Any]]
    # The other races before that of the goal, also those of the weeks behind the athlete.
    between: list[dict[str, Any]] = field(default_factory=list)
    left: set[str] = field(default_factory=set)  # what the athlete leaves out of this plan
    block: bool = False  # without a race (``plan_blocks``): ``race`` is then its last day
    no_holiday: bool = False  # a try: as if the athlete had planned no holiday

    @property
    def ends(self) -> date:
        """The first day without a session of this plan: the race, or the day after a block."""
        return self.race + timedelta(days=int(self.block))

    @property
    def last(self) -> date:
        return self.race - timedelta(days=self.race.weekday())

    @property
    def weeks(self) -> int:
        return (self.last - self.start).days // 7 + 1

    @property
    def three(self) -> bool:
        return self.current.get("sport") == "triathlon"

    @property
    def sports(self) -> tuple[str, ...]:
        return tt.SPORTS if self.three else (str(self.current.get("sport")),)


def _goal(kb: dict[str, Any], current: dict[str, Any]) -> str | None:
    """The template's goal for the plan's sport and distance, or its block without a race."""
    from vibesynergy.query import plan_builder

    if block := plan_blocks.asked(current):
        return block if block in kb["goals"] else None
    asked = plan_builder.named_distance(current)
    for name, g in kb["goals"].items():
        distance = g.get("distance", g["race"])  # a distance can be in two sports
        if g["sport"] == current.get("sport") and distance == asked:
            return str(name)
    return None


def _farthest(goal: dict[str, Any]) -> float:
    """The longest session a goal asks: minutes, and for a swim goal metres without a stop."""
    enough = goal["enough"]
    return float(enough["long"] if "long" in enough else enough["continuous"])


def has_template(kb: dict[str, Any], goal: str, method: str) -> bool:
    """Whether the knowledge base has the key sessions of ``method`` for ``goal``."""
    g = kb["goals"][goal]
    if method not in kb["methods"]:
        return False
    keys = pt.method_of(kb, method, g["sport"]).get("keys") or {}
    if g["sport"] == "triathlon":
        return set(g["sizes"]) <= set(keys)
    return pt.keys_for({"keys": keys}, goal, g) is not None


def _unfit(engine: Engine, kb: dict[str, Any], asked: _Asked) -> list[str]:
    """What the first version cannot place properly, so no template is used."""
    from vibesynergy.query import plan_builder

    current, out = asked.current, []
    named = plan_builder.named_distance(current) in plan_builder.NAMED_KM
    if current.get("custom") and not (asked.block or named):
        out.append(GOAL)
    if current.get("sport_methods"):
        out.append(SPORT_METHODS)
    # A second main race before this one asks a season of its own; two races on one day too.
    before = [r for r in asked.upcoming if r["date"] < asked.race]
    same = [r for r in asked.upcoming if r["date"] == asked.race]
    if any(r["priority"] == "A" for r in before) or len(same) > int(not asked.block):
        out.append(RACE_BETWEEN)
    kit = current.get("equipment") or {}
    # Everything else has a stand-in; without any pool there is no swim training at all.
    if "swim" in asked.sports and kit.get("off"):
        from vibesynergy.query import equipment, workout_method

        if equipment.lacks_pool(replace(workout_method.load(engine), equipment=kit)):
            out.append(EQUIPMENT)
    if _chosen(engine, asked)["every"] == 0:
        out.append(RHYTHM)
    if current.get("recent") is False:
        out.append(RECENT)
    if current.get("calm_start"):
        out.append(CALM_START)
    if asked.weeks > plan_builder.MAX_PLAN_WEEKS:
        out.append(TOO_FAR)
    return out


def unfit(engine: Engine, kb: dict[str, Any], info: dict[str, Any], today: date) -> list[str]:
    """Why no template fits what the builder settings in ``info`` ask, as codes, without
    making the season."""
    from vibesynergy.query import plan_builder

    current = info["settings"]
    race = plan_builder._race_date(current, info["races"])  # pyright: ignore[reportPrivateUsage]
    if race is None or race <= today:
        return [NO_RACE if race is None else TOO_CLOSE]
    asked = _read(engine, kb, info, race, next_start(today), _key(current, race), today)
    return [asked] if isinstance(asked, str) else _unfit(engine, kb, asked)


def _chosen(engine: Engine, asked: _Asked) -> dict[str, Any]:
    """The rhythm and the taper the athlete chose, within what the season method has, as the
    week calculation reads them (``plan_builder._segments``): ``every`` so many weeks a
    recovery week (0: a rhythm that has none), ``taper`` its weeks, and the ``shares`` of a
    full week in a taper. None for what is not chosen: that is the template's own."""
    from vibesynergy.query import plan_methods, workout_method

    current, out = asked.current, {"every": None, "taper": None, "shares": ()}
    if not asked.chosen & {"rhythm", "taper_weeks"}:
        return out
    plan, _notes = plan_methods.season_plan(engine, current, workout_method.load(engine))
    if "rhythm" in asked.chosen and (rhythm := current.get("rhythm")):
        rhythm = plan.rhythm_for(rhythm) if plan is not None else rhythm
        out["every"] = plan_methods.CYCLE.get(rhythm, 0)
    if "taper_weeks" in asked.chosen and (taper := current.get("taper_weeks")):
        rule = (plan.races().get("A") or {}) if plan is not None else {}
        most = rule.get("taper_weeks")
        if isinstance(most, dict) and {"min", "max"} <= set(most):
            taper = min(max(int(taper), int(most["min"])), int(most["max"]))
        out |= {"taper": int(taper), "shares": tuple(rule.get("taper_shares") or ())}
    return out


def _read(
    engine: Engine,
    kb: dict[str, Any],
    info: dict[str, Any],
    race: date,
    start: date,
    key: str,
    today: date,
) -> _Asked | str:
    """What the settings ask, or the reason why there is nothing to make a template for."""
    from vibesynergy.query import plan_builder
    from vibesynergy.query import races as own_races

    current = info["settings"]
    # Hours the builder reads back from the plan there is, are none the athlete gave.
    read = {"hours_min", "hours_max"} - set(info["chosen"])
    current = {k: v for k, v in current.items() if k not in read}
    goal, method = _goal(kb, current), str(current.get("method") or "")
    rows = own_races.rows(engine, today, until=race)
    if goal is None:
        return GOAL
    if method not in kb["methods"]:
        return METHOD
    asked = _Asked(
        current=current,
        chosen=set(info["chosen"]),
        race=race,
        name=plan_builder._race_name(current, info["races"]),  # pyright: ignore[reportPrivateUsage]
        start=start,
        goal=goal,
        method=method,
        key=key,
        upcoming=[r for r in own_races.rows(engine, today, since=start) if r["date"] >= start],
        between=[r for r in rows if r["date"] < race],
        left=_left_out(current, key),
        block=plan_blocks.asked(current) is not None,
    )
    return asked if asked.weeks >= 1 else TOO_CLOSE


def _race_of(record: dict[str, Any]) -> date:
    """The day of the race a record is about: the end of its key."""
    return date.fromisoformat(str(record["key"]).rpartition(":")[2])


def _same_goal(record: dict[str, Any], key: str) -> bool:
    """Whether two plans are for one goal, whatever the date of the race. Every block without
    a race is one of its own: the next one is a new plan."""
    if plan_blocks.is_key(key):
        return str(record["key"]) == key
    mine, asked = str(record["key"]).rpartition(":")[0], key.rpartition(":")[0]
    if record.get("kind") != TEMPLATE and RUN_KM not in record:
        # A custom distance of which the kilometres are not known: it can be this one.
        return mine in (asked, _as_custom(asked))
    return mine == asked


def _as_custom(key: str) -> str:
    from vibesynergy.query import plan_builder

    parts = key.split(":")
    if parts[0] == "run" and parts[1:2] and parts[1] in plan_builder.NAMED_KM:
        parts[1] = "custom"
    return ":".join(parts)


def _under_way(
    engine: Engine, plan_id: str | None, last: dict[str, Any] | None, key: str, start: date
) -> dict[str, Any] | None:
    """The record of the plan that has weeks before ``start``. A plan the builder made before
    there were records was made by the week calculation."""
    from vibesynergy.store.schema import plan_session as s

    if last is not None:
        return last if _begun(last, start) and _same_goal(last, key) else None
    with engine.connect() as conn:
        rows = conn.execute(select(s.c.date, s.c.workout).where(s.c.plan_id == plan_id)).all()
    days = [r.date for r in rows if (r.workout or {}).get("layer") == "season"]
    if not days or min(days) >= start or max(days) < start:
        return None
    monday = min(days) - timedelta(days=min(days).weekday())
    return {"kind": WEEKS, "key": key, "first": monday.isoformat()}


def _waiting(
    engine: Engine,
    plan_id: str | None,
    last: dict[str, Any] | None,
    race: date,
    key: str,
    start: date,
    own: bool,
    picked: bool,
) -> dict[str, Any] | None:
    """The record of a plan of the week calculation for this goal that has not begun: it keeps
    its builder at a replan too. Only the athlete moves it to a template: by choosing one now
    (``picked``), or by a setting (``own``) when no template was chosen as that plan was made."""
    from vibesynergy.store.schema import plan_session as s

    if last is not None and (last.get("kind") != WEEKS or not _same_goal(last, key)):
        return None
    if picked or (own and (last or {}).get("reasons") in (None, [NOT_CHOSEN])):
        return None
    with engine.connect() as conn:
        rows = conn.execute(
            select(s.c.date, s.c.workout).where(s.c.plan_id == plan_id, s.c.date >= start)
        ).all()
    days = [r.date for r in rows if (r.workout or {}).get("layer") == "season"]
    # Without a record the last week of the plan says whether it is for this race.
    if not days or (last is None and not 0 <= (race - max(days)).days < 7):
        return None
    known = {"kind": WEEKS, "key": key, "first": start.isoformat(), "reasons": [RUNNING_PLAN]}
    return last or known


def _begun(record: dict[str, Any], start: date) -> bool:
    """Whether a plan goes on instead of being made again: it has weeks before ``start``, or the
    AI coach made it with the athlete."""
    return record.get("by") == COACH or date.fromisoformat(str(record["first"])) < start


def _again(current: dict[str, Any], running: dict[str, Any] | None) -> bool:
    """Whether the athlete chose to start this plan again, from a Monday after it began. Once
    it has, the plan begins on that Monday and is simply under way."""
    monday = (current.get(START) or {}).get(AGAIN)
    if not monday or not running:
        return False
    return running.get("by") == COACH or str(running["first"]) < monday


def under_way(
    engine: Engine, today: date, current: dict[str, Any], race: date
) -> dict[str, Any] | None:
    """The record of the plan that is under way for what ``current`` asks: new answers about
    the start have no effect on it."""
    from vibesynergy.query import plan_model

    plan_id = plan_model.current_plan_id(engine)
    last = stored(engine, plan_id)
    if last is not None and _race_of(last) < today:
        last = None
    return _under_way(engine, plan_id, last, _key(current, race), next_start(today))


def next_start(today: date) -> date:
    """The Monday a new season starts."""
    return today + timedelta(days=(7 - today.weekday()) % 7 or 7)


def made_week(record: dict[str, Any], monday: str) -> bool:
    """Whether the template of ``record`` made the week of ``monday``: from its first week to
    its goal. What was before it is of the plan it took over, and the weeks after the goal
    (``_go_on``) are those of the week calculation."""
    goal_day = str(record.get("key") or "").rsplit(":", 1)[-1]
    return str(record.get("first") or "") <= monday <= goal_day


def _key(current: dict[str, Any], race: date) -> str:
    """What a plan is for: the goal, the method and the day of the race."""
    from vibesynergy.query import plan_builder

    if block := plan_blocks.key(current, race):
        return block
    parts = [current.get("sport"), plan_builder.named_distance(current), current.get("type")]
    return ":".join(str(p) for p in (*parts, str(current.get("method") or ""), race))


def is_block(season: dict[str, Any]) -> bool:
    """Whether a season is a block without a race (``plan_blocks``)."""
    record = season.get(RECORD) or {}
    return record.get("kind") == TEMPLATE and plan_blocks.is_key(str(record.get("key")))


def answers_only(engine: Engine, today: date, before: dict[str, Any], now: dict[str, Any]) -> bool:
    """Whether a change of the settings only says where the athlete is, and the plan there is
    does not follow from that: then nothing is built. A plan from a template that has not
    begun, or that has to start again, does follow from it."""
    from vibesynergy.query import plan_model

    changed = {k for k in {*before, *now} if before.get(k) != now.get(k)}
    if changed != {START} or not enabled():
        return False
    plan_id = plan_model.current_plan_id(engine)
    last = stored(engine, plan_id)
    again = bool((now.get(START) or {}).get(AGAIN))
    if plan_id is not None and now.get(SETTING) != TEMPLATE:
        return True
    if last is None or _race_of(last) < today:
        return not again
    return _begun(last, next_start(today)) and not _again(now, last)


def in_use(engine: Engine) -> bool:
    """Whether the plan there is was made from a template."""
    from vibesynergy.query import plan_model

    if not enabled():
        return False
    return (stored(engine, plan_model.current_plan_id(engine)) or {}).get("kind") == TEMPLATE


def short_text(engine: Engine, today: date, language: str) -> str | None:
    """That the plan there is stays short of its goal, or is tight because of a holiday, with
    what it lacks, as long as that is so; else None."""
    from vibesynergy.query import plan_model, plan_texts

    if not enabled():
        return None
    last = stored(engine, plan_model.current_plan_id(engine))
    if last is None or _race_of(last) < today:
        return None
    if lacks := last.get(SHORT):
        return plan_texts.short(lacks, language)
    if lacks := last.get(TIGHT):
        return plan_texts.tight_holiday(lacks, language, _still_there(engine, last))
    return None


def _overlap(one: Any, two: Any) -> bool:
    return bool(one[0] < two[1] and two[0] < one[1])


def _still_there(engine: Engine, record: dict[str, Any]) -> bool:
    """Whether every holiday that made the stored plan tight is in the calendar still: one that
    went is no reason any more, also when the plan could not be made again without it."""
    from vibesynergy.query import races as own_races

    first = date.fromisoformat(record["first"])
    now = own_races.holidays(own_races.event_rows(engine, first, _race_of(record)))
    return all(any(_overlap(was, one) for one in now) for was in record[HOLIDAYS])


def goal_outlook(engine: Engine, today: date, language: str) -> dict[str, Any]:
    """For an AI coach: ``{"goal_outlook": {"state", "because", "text"}}`` of a plan that a
    holiday made tight; nothing for any other plan. ``state``: ``tight``, or ``not_enough`` when
    it stays short of the goal since. ``because``: only while that holiday is there."""
    from vibesynergy.query import plan_model

    if not enabled():
        return {}
    last = stored(engine, plan_model.current_plan_id(engine)) or {}
    if not last.get(TIGHT) or _race_of(last) < today:
        return {}
    text = short_text(engine, today, language)
    if last.get(SHORT):
        return {"goal_outlook": {"state": NOT_ENOUGH, "text": text}}
    because = {BECAUSE: HOLIDAY} if _still_there(engine, last) else {}
    return {"goal_outlook": {"state": "tight", **because, "text": text}}


def offered_for(engine: Engine, arguments: dict[str, Any]) -> bool:
    """Whether a proposal of lighter weeks (its ``arguments``) is for the plan there is now:
    one from a template, for the same goal, whatever the date of the race."""
    from vibesynergy.query import plan_model

    record = stored(engine, plan_model.current_plan_id(engine))
    if not enabled() or record is None or record.get("kind") != TEMPLATE:
        return False
    return FOR not in arguments or _same_goal(record, str(arguments[FOR]))


def _stays(
    reasons: list[str],
    outlook: dict[str, Any] | None = None,
    key: str | None = None,
    again: bool = False,
) -> Exception:
    """``again``: the template was chosen again, so there is no plan from one that stays."""
    from vibesynergy.query import plan_builder

    if again:
        log.info("no template again: %s", ", ".join(reasons))
        return plan_builder.Stays(
            {"kind": "template_stays", "reasons": reasons, "again": True, FOR: key}
        )

    log.info("the plan from a template stays: %s", ", ".join(reasons))
    lacks = (outlook or {}).get("reasons") if NOT_ENOUGH in reasons else None
    flag = {"kind": "template_stays", "reasons": reasons, "outlook": lacks, FOR: key}
    return plan_builder.Stays(flag)


def _without_faults(reasons: list[str]) -> list[str]:
    """The faults of one size are no reason when another size is sound and lacks only this."""
    return [r for r in reasons if r != FAULTS or not {HOURS, NOT_ENOUGH} & set(reasons)]


def _blocked(
    asked: _Asked,
    reasons: list[str],
    outlook: dict[str, Any] | None = None,
    more: dict[str, Any] | None = None,
    helps: dict[str, Any] | None = None,
    events: list[str] | None = None,
) -> Exception:
    """There is a template for this goal and method, and something else keeps it from being
    used. The week calculation does not know the athlete's answers about the start, so it does
    not take over by itself: the athlete leaves that out (``LEAVE_OUT``) or chooses it. With
    the ``outlook`` of the season with it in: what that lacks, and what ``helps``
    (``_Maker.beside``).
    ``more``: with so many hours a week there is a plan (``_Maker.more``). ``events``: what the
    athlete calls the events that are in the way."""
    from vibesynergy.query import plan_builder

    log.info("no template for %s until the athlete chooses: %s", asked.key, ", ".join(reasons))
    flag = {"kind": "template_blocked", "reasons": reasons, FOR: asked.key}
    if outlook and set(reasons) <= {FIXED_MOMENTS, EVENTS, HOURS}:
        flag |= {"lacks": outlook["reasons"], "helps": helps or {}}
    elif reasons == [FAULTS]:
        flag |= {"helps": helps or {}}
    if more:
        flag |= {"more": more, "max": asked.current["hours_max"]}
    if events and EVENTS in reasons:
        flag["events"] = events
    return plan_builder.Stays(flag)


def blocked(flag: dict[str, Any], language: str) -> dict[str, Any] | None:
    """What a page shows when something keeps a template from being used, None for any other
    plan that stays: each in words, and the setting that leaves all of it out when a plan can
    do without (``leave_out``). ``calendar``: some of it stays in the calendar; ``settings``:
    some of it is a setting. ``more``: what of the athlete's time a week makes it work, and
    ``max`` the most hours they gave."""
    from vibesynergy.query import plan_texts

    reasons = flag["reasons"]
    if flag.get("kind") not in ("template_blocked", "template_stays") or flag.get("outlook"):
        return None
    can = flag.get(FOR) and all(r in LEAVABLE for r in reasons)
    alone = plan_blocks.is_key(str(flag.get(FOR) or ""))
    named = flag.get("events") or ()
    what = [plan_texts.unfit([r], language, alone=alone, events=named) for r in reasons]
    if flag.get("lacks"):
        what = [plan_texts.beside(", ".join(what), flag, language)]
    elif reasons == [FAULTS] and "helps" in flag:
        what = [plan_texts.unsound(flag, language)]
    return {
        "what": what,
        "leave_out": {"goal": flag[FOR], "what": sorted(reasons)} if can else None,
        "calendar": any(r in IN_CALENDAR for r in reasons),
        "settings": any(r in UNUSED for r in reasons),
        **{k: flag[k] for k in ("more", "max") if flag.get(k)},
    }


def _no_time(asked: _Asked, outlook: dict[str, Any], helps: dict[str, Any]) -> Exception:
    """There is a template for this goal and method, and not enough time to reach the goal:
    that is the answer, and no plan is made (``plan_builder.Stays``). ``helps``: what works."""
    from vibesynergy.query import plan_builder

    log.info("not enough time for %s", asked.key)
    flag = {"kind": "template_no_time", "reasons": [NOT_ENOUGH], "lacks": outlook["reasons"]}
    return plan_builder.Stays({**flag, "helps": helps, SHORT_OF_GOAL: asked.key})


def no_time(engine: Engine, flag: dict[str, Any], language: str) -> dict[str, Any] | None:
    """What a page shows when there is not enough time for the goal, None for any other plan
    that stays: what is lacking in words, from which day the distance does work, the distance
    that works on this day with how a race of it is stored (``race``) or, for a ride, which
    ``kind`` it is, and the plan of walking
    and running for who cannot run the first session yet."""
    from vibesynergy.query import plan_builder, plan_texts

    if flag.get("kind") != "template_no_time":
        return None
    helps = flag["helps"]
    out: dict[str, Any] = {
        "lacks": plan_texts.lacks(flag["lacks"], language),
        "short": plan_texts.short_of(helps),  # of what there is too little
    }
    if helps.get("from"):
        out["from"] = helps["from"]
        if "from" in helps.get(TIGHT, ()):
            out["from_tight"] = True
    if helps.get("more"):
        out["more"] = helps["more"]
    if helps.get("too_far"):
        out["too_far"] = True
    if distance := helps.get("goal"):
        three = flag[SHORT_OF_GOAL].startswith("triathlon:")
        out["shorter"] = {
            "name": plan_texts.shorter(distance, three, language),
            "race": _race_as(engine, distance, three),
        }
        if distance in plan_builder.SPORTS["ride"]["distances"]:
            out["shorter"]["kind"] = distance  # a ride of another kind: a choice in the form
    if steps := plan_texts.first_steps(flag["lacks"], language):
        out["first_steps"] = steps
    return out


def _race_as(engine: Engine, distance: str, three: bool) -> dict[str, Any] | None:
    """The fields of a race of this distance, as the race sheet holds them."""
    from vibesynergy.query import plan_builder, race_formats

    formats = race_formats.load(engine)
    if not three:
        presets = ((formats.get("sports") or {}).get("run") or {}).get("presets_m") or []
        as_run = (
            plan_builder.race_settings({"sport": "run", "distance_km": m / 1000}) for m in presets
        )
        names = zip(presets, map(plan_builder.named_distance, as_run), strict=True)
        fits = (m for m, name in names if name == distance)
        return next(({"distance_m": m} for m in fits), None)
    table = (formats.get("formats") or {}).get("triathlon") or {}
    metres = (table.get("standards") or {}).get(distance)
    if not metres:
        return None
    legs = [
        {"sport": s, "distance_m": None if s == "transition" else m, "goal_time": None}
        for s, m in zip(table["legs"], metres, strict=True)
    ]
    return {"sport": "multisport", "format": "triathlon", "legs": legs}


def _worse(rules: dict[str, Any], now: list[dict[str, Any]], then: list[dict[str, Any]]) -> bool:
    """Whether the goal clearly lacks more ``now`` than ``then`` (the reasons of an outlook):
    more weeks missed, or the least that is reached of what the goal asks is under
    ``done_share`` of what it was. A few minutes either way are the same shortfall."""

    def depth(lacks: list[dict[str, Any]]) -> tuple[float, int]:
        shares = [r["reached"] / r["wanted"] for r in lacks if r.get("wanted")]
        return min(shares, default=1.0), max((r.get("weeks") or 0 for r in lacks), default=0)

    (share, weeks), (was, missed) = depth(now), depth(then)
    return weeks > missed or share < rules["done_share"] * was - 1e-9


def _lighter_rows(conn: Any) -> list[Any]:
    """The proposals of lighter weeks, the newest first."""
    from vibesynergy.query import plan_proposals
    from vibesynergy.store.schema import plan_proposal as p

    rows = conn.execute(
        select(p).where(p.c.tool == plan_proposals.REPLAN_TOOL).order_by(p.c.id.desc())
    ).mappings()
    return [r for r in rows if r["author"] == OFFERED_BY and (r["arguments"] or {}).get(LIGHTER)]


def _asked(engine: Engine, key: str) -> bool:
    """Whether the athlete has the question of lighter weeks: a proposal of them waits, or
    the athlete said no to them for this plan and goal."""
    from vibesynergy.query import plan_proposals

    with engine.connect() as conn:
        rows = _lighter_rows(conn)
    waits = any(r["status"] == plan_proposals.OPEN for r in rows)
    return waits or _said_no(engine, key) is not None


def _said_no(engine: Engine, key: str) -> list[dict[str, Any]] | None:
    """What the goal lacked when the athlete last said no to lighter weeks for this plan and
    goal; None without such a no. A proposal the app took back itself is no answer."""
    from vibesynergy.query import plan_proposals

    with engine.connect() as conn:
        rows = _lighter_rows(conn)
    for r in rows:
        mine = r["arguments"].get(FOR) == key and not (r["result"] or {}).get("withdrawn")
        if mine and r["status"] == plan_proposals.REJECTED:
            return list(r["arguments"].get(WHY) or [])
    return None


def offer_lighter(
    engine: Engine, data_dir: Any, flag: dict[str, Any] | None, why: str = "gone"
) -> tuple[bool, list[int]]:
    """Keep the one proposal of lighter weeks in step with the plan, after every build of the
    whole season. ``flag``: of a plan that stays because its goal is out of reach
    (``_stays``); None after a season was stored. ``why`` such a season closes a proposal
    that waited: ``chosen`` (the athlete changed a setting and so made the choice),
    ``limit`` (a limit made the weeks again) or ``gone`` (any other build). A plan that
    stays for another reason is not brought here: nothing changed, so the proposal waits on.

    When the plan stays because its goal is out of reach, the weeks to come made again from
    what was done are the one proposal that waits for the athlete: the plan there is can ask
    far more than follows safely on missed weeks, and it is the athlete who decides. One that
    waits already is brought up to date. An open replan of the whole season by somebody else
    makes way, as a decision with its log and its reason: it can not be carried out. A no is
    remembered for this plan and goal, and asked again only when the goal clearly lacks more
    (``_worse``). In every other case a proposal that still waits no longer fits and is
    taken back, with the reason; not the one the athlete is approving at this moment, which
    that approval decides. Returns whether a proposal of lighter weeks waits now, and the
    proposals of others that were closed for it, so the result of the build can say so.

    Looking and writing are one transaction that starts with the write lock, so two builds
    at the same moment make one proposal."""
    from sqlalchemy import update

    from vibesynergy.mcp import roles
    from vibesynergy.query import plan_changes, plan_proposals, plan_texts
    from vibesynergy.store.schema import plan_proposal as p

    lacks, key = (flag or {}).get("outlook"), (flag or {}).get(FOR)
    language = plan_changes.plan_language(data_dir)
    tool, is_open = plan_proposals.REPLAN_TOOL, plan_proposals.OPEN
    arguments = {LIGHTER: True, WHY: lacks, FOR: key}
    text, summary = "", {}
    if lacks:
        text = plan_texts.build({"kind": "template_lighter", "outlook": lacks}, language) or ""
        summary = plan_proposals.describe(engine, tool, arguments)
    rules = pt.load(engine)["rules"]

    def said(kind: str) -> str:
        return plan_texts.build({"kind": kind}, language) or ""

    with engine.connect() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        mine = _lighter_rows(conn)
        waiting = [r for r in mine if r["status"] == is_open]
        # The one that is being decided at this moment is left to that decision; a claim
        # that a stopped process left behind has lapsed and counts as none.
        claimed = {r["id"] for r in waiting if plan_proposals.claimed(r["decided_at"])}
        if not lacks:
            for r in waiting:
                if r["id"] not in claimed:
                    result = {"withdrawn": True, "text": said(f"template_lighter_{why}")}
                    plan_proposals.close(conn, r["id"], result, OFFERED_BY)
            conn.commit()
            return False, []
        if waiting:
            row, made = waiting[0], waiting[0]["id"]
            if row["arguments"] != arguments and made not in claimed:
                conn.execute(
                    update(p)
                    .where(p.c.id == made, p.c.status == is_open)
                    .values(arguments=arguments, reason=text or row["reason"], summary=summary)
                )
        else:
            no = next(
                (
                    r
                    for r in mine
                    if r["arguments"].get(FOR) == key and not (r["result"] or {}).get("withdrawn")
                ),
                None,
            )
            declined = no is not None and no["status"] == plan_proposals.REJECTED
            if no and declined and not _worse(rules, lacks, no["arguments"].get(WHY) or []):
                conn.commit()
                return False, []
            made = conn.execute(
                p.insert()
                .values(
                    created_at=utc_now(),
                    author=OFFERED_BY,
                    author_name=None,
                    role=roles.PRIMARY,
                    tool=tool,
                    arguments=arguments,
                    reason=text or "lighter weeks",
                    summary=summary,
                    status=is_open,
                )
                .returning(p.c.id)
            ).scalar_one()
        others = conn.execute(
            select(p.c.id, p.c.author, p.c.arguments).where(p.c.tool == tool, p.c.status == is_open)
        ).all()
        closed = [
            r.id
            for r in others
            if r.author != OFFERED_BY and not (r.arguments or {}).get("to_date")
        ]
        for other in closed:
            result = {"replaced_by": made, "text": said("template_replaced")}
            plan_proposals.close(conn, other, result, OFFERED_BY)
        conn.commit()
    return True, closed


def answer(
    engine: Engine,
    data_dir: Any,
    today: date,
    from_day: date | None = None,
    *,
    limit: bool = False,
    partial: bool = False,
    lighter: bool = False,
    own: bool = False,
    picked: bool = False,
    release_agreed: bool = False,
) -> Answer:
    """The season from next Monday from a plan template, or why no template fits. A plan
    from a template that is under way is made from its own start with the weeks behind the
    athlete as they went; when that is not possible the plan stays (``plan_builder.Stays``).

    What the weeks to come may hold follows from what was done, whether or not the goal is
    still within reach. When it is not, the season is not stored by itself: the plan stays
    and the lighter weeks are offered (``offer_lighter``). ``lighter``: the athlete's yes to
    that offer, so the season is stored and its notes say what the goal lacks. A plan that
    was stored short of its goal like that goes on following what was done, until the goal
    clearly lacks more than it did then. ``own``: the athlete asks for this build by changing
    a setting; while the lighter weeks wait as a proposal, and after a no to them, that
    stores them all the same, with what the goal lacks in the notes: the settings are never
    locked, and the choice is then made by the athlete's own change. A template that is
    chosen again after it was taken back goes on from the start it had.

    A new plan with answers about the start (``START``) that a template cannot hold is not made
    by the week calculation either, which does not know them (``_blocked``): the athlete leaves
    that out (``LEAVE_OUT``) or takes the template back.

    A new plan for a goal there is not enough time for is not made at all, also not by the
    week calculation (``_no_time``), unless the athlete chose that (``SHORT_OF_GOAL``).

    ``limit``: a limit of the athlete holds at once, so the season is always made: without
    what a template cannot hold, and at worst by the week calculation; its notes say so.
    ``partial``: only a part of the season is stored, so the builder of the plan stays.
    ``release_agreed``: only what the athlete changed one by one stays (``_stays``)."""
    from vibesynergy.query import plan_builder, plan_model, plan_texts

    plan_id = plan_model.current_plan_id(engine)
    last = stored(engine, plan_id)
    if last is not None and _race_of(last) < today:
        last = None  # that season is over
    made = last is not None and last.get("kind") == TEMPLATE
    if not enabled() and not made:
        return Answer(reasons=(NOT_CHOSEN,))
    info = plan_builder.settings(engine, data_dir, today)
    current = info["settings"]
    chosen = enabled() and current.get(SETTING) == TEMPLATE
    if not chosen and not made:
        return Answer(reasons=(NOT_CHOSEN,))
    race = plan_builder._race_date(current, info["races"])  # pyright: ignore[reportPrivateUsage]
    if race is None or race <= today:
        return Answer(reasons=(NO_RACE,))
    start = next_start(today)
    if from_day is not None:  # a replan from a later week: the weeks before it stay as stored
        start = max(start, from_day - timedelta(days=from_day.weekday()))
    key = _key(current, race)
    if partial and made and enabled():
        assert last is not None
        if not _same_goal(last, key):
            raise _stays([GOAL])
        running = last
    else:
        running = _under_way(engine, plan_id, last, key, start)
        if chosen and _again(current, running):
            running = last = None
        elif running is None:
            # Starting again with new answers is a choice for the builder too.
            picked = picked or bool((current.get(START) or {}).get(AGAIN))
            running = _waiting(engine, plan_id, last, race, key, start, own, picked)
    # A plan that has not begun is made anew at a change of a setting: the athlete chose already
    # that this one stays short of its goal. Starting again asks again.
    agreed = None
    if made and last is not None and last["key"] == key:
        agreed = None if (current.get(START) or {}).get(AGAIN) else last.get(SHORT)
    kept = {"kind": WEEKS, "key": key, "first": (running or {}).get("first") or start.isoformat()}
    if not chosen and not (partial and enabled()):  # the week calculation takes the plan over
        # The athlete did not ask for another builder when the switch went off: the plan says so.
        off = () if enabled() else (plan_texts.with_text({"kind": "template_off"}),)
        return Answer(reasons=(NOT_CHOSEN,), record={**kept, "reasons": [NOT_CHOSEN]}, notes=off)
    again = own and last is not None and running is last and last.get("kind") != TEMPLATE
    if again and (was := _taken_back(engine, plan_id, key)):
        running = was  # chosen again: the season goes on from its own start
    if running is not None and running.get("kind") != TEMPLATE:  # it keeps what made it
        known = running is last and running["key"] == key
        return Answer(reasons=(RUNNING_PLAN,), record=None if known else {**running, "key": key})
    if partial and running is None:
        return Answer(reasons=(RUNNING_PLAN,))

    kb, outlook, made_now = plan_blocks.load(engine, current), None, None
    asked = _read(engine, kb, info, race, start, key, today)
    if asked == TOO_CLOSE and running is not None:
        raise plan_blocks.no_weeks(current) or plan_builder.too_close()
    unfit = [asked] if isinstance(asked, str) else _unfit(engine, kb, asked)
    reasons = unfit
    waits = [] if isinstance(asked, str) else [code for code in unfit if code not in asked.left]
    if not isinstance(asked, str) and (not waits or (limit and running is not None)):
        made_now = _Maker(engine, data_dir, today, kb, asked, running, plan_id)
        made_now.limit, made_now.partial, made_now.lighter = limit, partial, lighter
        made_now.release = release_agreed
        made_now.own = own and running is not None and _asked(engine, key)
        made_now.agreed = agreed
        reasons, outlook = _without_faults(made_now.make()), made_now.outlook
        unfit = list(dict.fromkeys([*unfit, *made_now.gone]))
        if reasons and all(code in LEAVABLE for code in reasons):
            reasons = list(dict.fromkeys([*reasons, *unfit]))  # with what is left out already
    note = {"kind": "template_unfit", "reasons": list(dict.fromkeys([*unfit, *reasons]))}
    if plan_blocks.is_key(key):
        note["alone"] = True
    if unfit and not waits:
        note["chosen"] = True
    if made_now is not None and not reasons:
        if unfit:
            made_now.season["notes"].append(plan_texts.with_text(note))
        assert not isinstance(asked, str)
        if not partial:
            _go_on(engine, data_dir, today, from_day, asked, made_now.season)
        return Answer(season=made_now.season)
    if made_now is not None and running is None and NOT_ENOUGH in reasons and not limit:
        assert not isinstance(asked, str) and outlook is not None
        raise _no_time(asked, outlook, made_now.helps())
    # A plan from a template that has not begun is the athlete's plan too: nothing but a limit
    # hands it to the week calculation, and then its notes say so.
    there = running is not None or (last is not None and made and _same_goal(last, key))
    answered = running is None and not limit and bool(current.get(START))
    if (
        answered
        and not isinstance(asked, str)
        and has_template(kb, asked.goal, asked.method)
        and not {GOAL, ROAD_TYPE, TOO_FAR} & set(reasons)
    ):
        more = made_now.more() if made_now and HOURS in reasons else None
        looked = made_now
        if waits and all(code in LEAVABLE for code in waits):
            # Without these too little time, too few hours or something else can be in the way:
            # said at once, so leaving out what is named here does give a plan.
            without = replace(asked, left=asked.left | {*waits})
            one = _Maker(engine, data_dir, today, kb, without, None, plan_id)
            reasons = _without_faults(list(dict.fromkeys([*reasons, *one.make()])))
            looked = one
        helps = None
        lacking = outlook and set(reasons) <= {FIXED_MOMENTS, EVENTS, HOURS} and not more
        if made_now and (lacking or reasons == [FAULTS]):
            helps = made_now.beside()
        named = looked.event_names() if looked and EVENTS in reasons else None
        raise _blocked(asked, reasons, outlook, more, helps, named)
    if (  # made, and short of the goal by this alone: never another plan without a word
        made_now is not None
        and not isinstance(asked, str)
        and not there
        and not limit
        and outlook is not None
        and {FIXED_MOMENTS, EVENTS} & set(reasons)
        and set(reasons) <= {FIXED_MOMENTS, EVENTS, HOURS}
    ):
        named = made_now.event_names() if EVENTS in reasons else None
        raise _blocked(asked, reasons, outlook, helps=made_now.beside(), events=named)
    log.info("no plan template for %s: %s", key, ", ".join(reasons))
    if there and (partial or not limit):
        raise _stays(reasons, outlook, key, again)
    said = (plan_texts.with_text({**note, "weeks": True}),) if there else ()
    record = {**kept, "reasons": note["reasons"]}
    return Answer(None, tuple(note["reasons"]), record, said, outlook)


def _go_on(
    engine: Engine,
    data_dir: Any,
    today: date,
    from_day: date | None,
    asked: _Asked,
    season: dict[str, Any],
) -> None:
    """The weeks after the goal, up to the athlete's last race. A template ends with its goal:
    recovery and the way to a later race are those of the week calculation, as in any plan."""
    from vibesynergy.query import plan_builder

    if asked.block or not any(r["date"] > asked.race for r in asked.upcoming):
        return  # nothing follows on a block by itself
    whole = plan_builder._season_weeks(  # pyright: ignore[reportPrivateUsage]
        engine, data_dir, today, from_day
    )
    rest = [w for w in whole["weeks"] if w["start"] > asked.race.isoformat()]
    season["weeks"] += rest
    season["end_date"] = whole["end_date"]
    season["notes"] += plan_builder.completeness_notes(rest, 0, {})


def shown(season: dict[str, Any], language: str) -> dict[str, Any] | None:
    """What a preview says about a season from a template, or about why there is none: where
    the athlete starts, what the goal asks (minutes per sport) and the outlook. ``fresh``:
    it does not go on from an earlier start, so the answers of the athlete count."""
    from vibesynergy.query import plan_texts

    record = season.get(RECORD)
    if not isinstance(record, dict) or record.get("reasons") == [NOT_CHOSEN]:
        return None
    of_template = record.get("kind") == TEMPLATE
    outlook = season.get("outlook") if of_template else season.get(NO_OUTLOOK)
    out: dict[str, Any] = {
        "kind": record["kind"],
        "first": record["first"],
        "fresh": record["first"] == season["start"],
        "starts": record.get("sports") or {},
        "asks": season["goal"]["asks"] if of_template else {},
        "outlook": None,
        "why": None,
    }
    if outlook and (steps := plan_texts.first_steps(outlook["reasons"], language)):
        out["first_steps"] = steps
    if outlook:
        text = None
        if outlook["state"] != "on_course":
            text = plan_texts.build({"kind": "template_outlook", **outlook}, language)
        if (said := season.get(GOAL_TIME)) and outlook["state"] != NOT_ENOUGH:
            text = plan_texts.goal_time_first(said, language, text)
        out["outlook"] = {"state": outlook["state"], "text": text}
    if of_template and plan_blocks.is_key(record["key"]):  # no race: how it ends
        tested = not any(r["code"] == "no_test" for r in (outlook or {}).get("reasons", ()))
        out["block"] = {"until": record["key"].rpartition(":")[2], "test": tested}
    if reasons := [r for r in record.get("reasons") or [] if r != NOT_ENOUGH]:
        alone = plan_blocks.is_key(record["key"])
        out["why"] = plan_texts.unfit(reasons, language, alone=alone)
    return out


# --- making it --------------------------------------------------------------------------------


def _thresholds(engine: Engine) -> dict[str, dict[str, float]]:
    """Per plan sport the athlete's own thresholds, by the names a measure asks for."""
    from vibesynergy.query import thresholds

    found = thresholds.current_values(engine)
    return {
        sport: {metric: float(row["value"]) for metric, row in (found.get(key) or {}).items()}
        for sport, key in THRESHOLD_SPORT.items()
    }


def _never(asked: _Asked, kb: dict[str, Any]) -> frozenset[str]:
    """The workouts the settings leave out: without tests, every test of the method. A block
    without a race ends with its test, unless the athlete turned tests off: that the method
    has none of its own (``plan_methods``) is about a season with a race."""
    if asked.current.get("tests", True) or (asked.block and "tests" not in asked.chosen):
        return frozenset()
    if not asked.three:
        return frozenset(pt.PLAIN[sport].test for sport in asked.sports)
    tests = kb["methods"][asked.method]["tests"]
    if not isinstance(tests, dict):  # no triathlon template in this method: ``make`` says so
        return frozenset()
    return frozenset(t for row in tests.values() for t in row)


def _seconds_of(said: Any) -> float | None:
    from vibesynergy.query import plan_builder

    minutes = plan_builder.race_minutes({"goal_time": str(said)}, {}) if said else None
    return 60 * minutes if minutes else None


def _goal_seconds(asked: _Asked) -> float | None:
    """The athlete's goal time for the race of the plan."""
    for r in () if asked.block else asked.upcoming:
        said = (r.get("extra") or {}).get("goal_time")
        if r["date"] == asked.race and said:
            return _seconds_of(said)
    return None


def _goal_then(engine: Engine, asked: _Asked, plan_id: str | None) -> float | None:
    """The goal time at the moment the plan was stored, for a record that does not hold it
    (made before race pace followed one): the goal time of now, unless the athlete changed it
    since; then what it was before the first such change."""
    from vibesynergy.query import race_events
    from vibesynergy.store.schema import audit_log
    from vibesynergy.store.schema import plan_revision as table

    names = [f"race:{r['source_id']}" for r in asked.upcoming if r["date"] == asked.race]
    with engine.connect() as conn:
        rows = conn.execute(
            select(table.c.cause, table.c.created_at)
            .where(table.c.plan_id == plan_id, table.c.status == "applied")
            .order_by(table.c.id.desc())
        )
        made = next((at for cause, at in rows if isinstance((cause or {}).get(RECORD), dict)), None)
        changes = conn.execute(
            select(audit_log.c.detail)
            .where(
                audit_log.c.actor == race_events.ACTOR,
                audit_log.c.target.in_(names),
                audit_log.c.at > made,
            )
            .order_by(audit_log.c.id)
        ).scalars()
        for detail in changes if made else ():
            was, now = ((detail or {}).get(k) or {} for k in ("before", "after"))
            if was and now and was.get("goal_time") != now.get("goal_time"):
                return _seconds_of(was.get("goal_time"))
    return _goal_seconds(asked)


def _long_day(current: dict[str, Any], key: str, own: str, days: tuple[str, ...]) -> str:
    """The day the athlete wishes for a long session: the method's own when it is one of
    them, else the last of them in the week. Empty without a wish: the method chooses."""
    from vibesynergy.query import plan_preferences

    wished = [pt.DAYS[d] for d in plan_preferences.stored(current).get(key) or []]
    wished = [d for d in wished if not days or d in days]
    return own if own in wished else wished[-1] if wished else ""


class _Act(NamedTuple):
    """What was done in one go: from when to when (``start`` and ``end``: moments), the
    stream it was recorded in, and of a swim its metres when those are known."""

    day: date
    minutes: float
    sport: str
    start: float
    stream: str | None
    end: float = 0.0
    metres: float = 0.0


def _more_days(days: list[int], least: int) -> list[int]:
    """These weekdays with more of them, each as far from the others as it can be."""
    out = list(days)
    while len(out) < least:
        free = [d for d in range(7) if d not in out]
        out.append(max(free, key=lambda d: min(min((d - o) % 7, (o - d) % 7) for o in out)))
    return sorted(out)


STATES = (NOT_ENOUGH, "tight", "on_course")
Brings = tuple[int, float, dict[str, float]]


def short_of(one: Brings, two: Brings) -> bool:
    """Whether a season reaches less than another of something the goal asks."""
    return any(x < two[2].get(code, 1.0) - 1e-9 for code, x in one[2].items())


def less(one: Brings, two: Brings) -> bool:
    """Whether a season brings less than another (``_Maker._brings``)."""
    return one[0] < two[0] or one[1] < two[1] * (1 - ROUNDED) or short_of(one, two)


def does_little(own: pt.Start, most: float = LITTLE) -> bool:
    """Whether the athlete does something in the sport, and not much."""
    return 0 < max(own.longest or 0, own.week or 0) <= most


def from_zero(own: pt.Start) -> pt.Start:
    return replace(own, longest=0.0, week=0.0, quality=0)


def calmer(own: pt.Start, first: float) -> tuple[pt.Start, pt.Start]:
    """The calmer beginnings of who does a little: from where they are, and from the first
    steps of the sport when that is less."""
    least = {k: min(getattr(own, k) or first, first) for k in ("longest", "week")}
    return replace(own, calm=True), replace(own, calm=True, **least)


class _Maker:
    """One season from a template, fitted to the athlete and written out."""

    def __init__(
        self,
        engine: Engine,
        data_dir: Any,
        today: date,
        kb: dict[str, Any],
        asked: _Asked,
        origin: dict[str, Any] | None,
        plan_id: str | None,
    ) -> None:
        from vibesynergy.query import (
            limits,
            plan_changes,
            standing_agreements,
            template_life,
            workout_method,
        )

        self.question = asked  # with all that is there, also what is left out of the plan
        if asked.block:  # no taper, so none to choose
            asked = replace(asked, chosen=asked.chosen - {"taper_weeks"})
        self.gone: list[str] = []  # what there is and the athlete leaves out of the plan
        # An A race just before the season is behind the athlete: that one is no choice.
        behind = [r for r in asked.between if r["priority"] == "A"]
        if self._without(asked, RACE_BETWEEN, [r for r in asked.between if r not in behind]):
            asked = replace(asked, between=behind)
        every = kb["methods"][asked.method]["recovery_every"]
        if self._without(asked, RHYTHM, _chosen(engine, asked)["every"] not in (None, every)):
            asked = replace(asked, chosen=asked.chosen - {"rhythm"})
        taper = _chosen(engine, asked)["taper"]
        if self._without(asked, TAPER, taper not in (None, kb["goals"][asked.goal]["taper_weeks"])):
            asked = replace(asked, chosen=asked.chosen - {"taper_weeks"})
        self.engine, self.today, self.kb, self.asked = engine, today, kb, asked
        self.data_dir = data_dir
        self.origin, self.plan_id = origin, plan_id
        self.parquet = Path(data_dir) / "parquet"
        self._bounds: dict[tuple[str, ...], float] = {}
        self.limit = self.partial = self.lighter = self.own = self.release = False
        self.starts: dict[str, pt.Start] = {}  # the athlete's own, of a sport that begins calmer
        # Of a block: the only size to try, the start to lay it out from, and what was laid out.
        self.size: str | None = None
        self.begins: pt.Start | None = None
        self.laid: dict[str, Any] = {}
        self.named: tuple[Any, ...] | None = None
        self.over_hours = False  # a block that cannot be smaller is made all the same
        self.only_whether = False  # a try: whether there is a season, not what is in its way
        self.agreed: list[dict[str, Any]] | None = None  # what the plan that waits lacks, by choice
        self.for_holiday = False  # whether the goal's lower line for a holiday counts
        self.cause: bool | None = None  # whether a holiday is all that is in the way, once known
        self.tight_needs: list[float] = []  # as ``needs``, of the sizes a holiday makes tight
        self.eased = False  # whether a plan that was tried is only tight by a holiday
        self.outlook: dict[str, Any] | None = None  # of the season that does not reach the goal
        self.easy_keys: list[str] = []  # the sports whose key sessions all look easy
        self.rows: list[dict[str, Any]] = []  # the stored sessions of the weeks behind
        self.anew: dict[str, list[dict[str, Any]]] = {}  # per sport the running week, lighter
        self.cut: list[dict[str, Any]] = []  # what a race or days away take from it
        self.lang = plan_changes.plan_language(data_dir)
        # The method as the athlete can carry it out, as a later rebuild of a workout has it.
        own = standing_agreements.athlete(engine, workout_method.load(engine), data_dir)
        self.base: Method = replace(own, lang=self.lang)
        self.own_kb, kb = kb, self._as_chosen(kb)  # the template's own rhythm and taper
        self.aims = asked.three and (origin is None or AIMS in origin)
        if asked.three and not self.aims:
            kb = tt.before_aims(kb, asked.method, asked.goal)
        self.kb = kb
        self.limits = limits.active_rows(engine)
        self.season: dict[str, Any] = {}
        self.first = date.fromisoformat(str(origin["first"])) if origin else asked.start
        self.total = (asked.last - self.first).days // 7 + 1
        known_now = _thresholds(engine)
        if set(workout_method.ride_kit(own)) & set((own.equipment or {}).get("off") or []):
            known_now["ride"].pop("ftp", None)  # no power to steer on: the next measure
        own_sport = asked.sports[0] if not asked.three else ""
        m = pt.method_of(kb, asked.method, own_sport)
        self.measures = dict((origin or {}).get("measures") or {}) or {
            sport: pt.choose(kb, asked.method, sport, known_now[sport]) for sport in asked.sports
        }
        self.goal_s = _goal_seconds(asked)
        self.goal_time = self._goal_time(known_now)
        self.shift = float((origin or {}).get("shift") or 0.0)
        before = (origin or {}).get(GOAL_TIME)
        if origin and GOAL_TIME not in origin:
            before = _goal_then(engine, asked, plan_id)
        # Race pace is a time over a distance: another length of a named one is another pace. A
        # record without kilometres is as now.
        km = self._run_km()
        anew = self.goal_s != before or (origin or {}).get(RUN_KM, km) != km
        if anew:  # new, or changed by the athlete
            self.shift = float((self.goal_time or {}).get("shift") or 0.0)
        race = kb["goals"][asked.goal]["race"]
        self.pace: dict[str, Any] | None = (origin or {}).get(PACE)
        known, held = known_now["run"].get("threshold_pace"), (self.pace or {}).get("threshold")
        # Steered by pace the blocks are a share of the threshold: with another one the share
        # is laid again, so race pace stays that of the goal time or what is feasible.
        other = self.measures.get("run") == "pace" and known and held and known != held
        if other and self.goal_time:
            self.shift = float(self.goal_time.get("shift") or 0.0)
        if origin is None or anew or (other and self.goal_time):
            # A swim's race pace follows CSS, whatever the goal time.
            run = asked.sports == ("run",)
            about = (self.goal_time, self.goal_s, race, self._metres())
            self.pace = goal_time.paced(*about) if run else None
            if self.pace and known:
                self.pace["threshold"] = known
        self.css = known_now["swim"].get("css") if "swim" in asked.sports else None
        self.kb = kb = pt.for_swimmer(kb, self.css)
        self.run_pace = known_now["run"].get("threshold_pace")  # seconds per km
        self.methods = {
            sport: pt.measured(
                kb, self.base, sport, self.measures[sport], race, self.shift, self.pace
            )
            for sport in asked.sports
        }
        self.plain = (
            tt.methods(kb, self.base, race)
            if asked.three
            else {s: pt.measured(kb, self.base, s, pt.FEEL, race) for s in asked.sports}
        )
        current = asked.current
        days = tuple(pt.DAYS[d] for d in sorted(current.get("training_days") or range(7)))
        self.days = () if len(days) == len(pt.DAYS) else days
        self.strength = None if current.get("strength", True) else 0
        self.never = _never(asked, kb)
        self.race_day = pt.DAYS[asked.race.weekday()]
        own_day = str(m["week"].get("long") or "")
        self.long_days = {
            sport: _long_day(
                current, f"long_{sport}_days", own_day if own_sport == sport else "", days
            )
            for sport in ("run", "ride")
        }
        self.races, self.race_notes = template_life.races(
            engine, current, self.base, asked.between, asked.race, self.first, kb["rules"]
        )
        side, main = [] if asked.three else asked.between, asked.sports[0]
        self.blocks = template_blocks.Blocks(engine, current, self.base, side, main)
        if self._without(asked, RACE_BLOCKS, self.blocks.on):
            self.blocks = template_blocks.Blocks(engine, current, self.base, [], main)
        # The hours a block takes its share of rise from the athlete's training before the season:
        # kept with it, so a later change does not make the same weeks again from other hours.
        self.begin: dict[str, Any] | None = (self.origin or {}).get(BEGIN)
        if self.blocks.on and BEGIN not in (self.origin or {}):
            day = min(today, self.first)
            self.begin = template_blocks.begin_of(
                engine, current, self.blocks.kb, day, self.first, asked.sports[0]
            )
        self.events, self.moments = template_life.events(
            engine,
            current,
            self.base,
            kb,
            asked.goal,
            asked.race,
            self.first,
            today,
            {r["date"] for r in asked.between},
            lambda sport, day: sport in limits.paused_sports(self.limits, day),
            asked.no_holiday,
        )
        if self._without(asked, FIXED_MOMENTS, self.moments):
            self.moments, self.events = [], replace(self.events, moments=())
        found = self.events
        if self._without(asked, EVENTS, found.off or found.quiet or found.hard):
            self.events = replace(template_events.NONE, moments=found.moments, room=found.room)
        if self.origin and (behind := self._kept_rhythm()):
            self.events = replace(self.events, behind=behind)
        swim = [pt.DAYS[d] for d in self._prefs().get("swim_days") or []]
        self.swim_days = tuple(d for d in swim if d in days)

    def _kept_rhythm(self) -> tuple[tuple[int, bool], ...]:
        """Per week behind, in weeks to the race, whether it was a recovery week: they keep the
        rhythm they had when a week off comes in, moves or goes. Nothing when the season has the
        same of its own."""
        asked = self.asked
        monday = asked.race - timedelta(days=asked.race.weekday())
        found = {
            (monday - date.fromisoformat(d)).days // 7: rest
            for d, rest in self._rested(self.first).items()
        }
        if not self.events.off:
            m = pt.method_of(self.kb, asked.method, "" if asked.three else asked.sports[0])
            taper = self.kb["goals"][asked.goal]["taper_weeks"]
            kinds = pt._kinds(m, taper, self.total)  # pyright: ignore[reportPrivateUsage]
            kinds = template_races.rhythm(kinds, self.races, m["recovery_every"])
            if all(found.get(n, k == "recovery") == (k == "recovery") for n, k, _ in kinds):
                return ()
        return tuple(found.items())

    def _rested(self, first: date) -> dict[str, bool]:
        """Per week of the plan behind, from ``first``: whether it was a recovery week."""
        from vibesynergy.store.schema import plan_week as w

        with self.engine.connect() as conn:
            rows = conn.execute(
                select(w.c.monday, w.c.kind)
                .where(w.c.plan_id == self.plan_id, w.c.monday >= first)
                .where(w.c.monday < self.asked.start)
            ).all()
        return {r.monday.isoformat(): r.kind == "recovery" for r in rows}

    def _as_chosen(self, kb: dict[str, Any]) -> dict[str, Any]:
        """The knowledge base with the rhythm and taper the athlete chose. After another
        choice under way the weeks behind keep the rhythm they were stored with."""
        asked, chosen = self.asked, _chosen(self.engine, self.asked)
        own = kb["methods"][asked.method]["recovery_every"]
        every = chosen["every"] or own
        record = self.origin or {}
        was = record.get(RHYTHM) or {}
        if record and was.get("every", own) != every:
            first = date.fromisoformat(str(record["first"]))
            was = {"behind": self._rested(first)}
        behind = was.get("behind") or {}
        self.rhythm = {"every": every, **({"behind": behind} if behind else {})}
        if every == own and not behind:
            self.rhythm = None
        if self.rhythm is None and not chosen["taper"]:
            return kb
        monday = asked.race - timedelta(days=asked.race.weekday())
        rested = {(monday - date.fromisoformat(d)).days // 7: rest for d, rest in behind.items()}
        names = (asked.method, asked.goal)
        return pt.adapted(kb, *names, every, chosen["taper"], chosen["shares"], rested)

    def _goal_time(self, known: dict[str, dict[str, float]]) -> dict[str, Any] | None:
        """The judgement on the athlete's goal time (``goal_time.assess``, for a swim from
        CSS); None without one, and for a race for which there is no prediction."""
        from vibesynergy.query import plan_builder, race_predictions

        asked = self.asked
        if self.goal_s is None or not self._judged():
            return None
        if asked.sports == ("swim",):
            css = known["swim"].get("css")
            if not css or self._css_old():
                return None
            race = self.kb["goals"][asked.goal]["race"]
            lengths = plan_builder._STANDARD_KM["swim"]  # pyright: ignore[reportPrivateUsage]
            km = lengths[str(asked.current.get("distance"))]
            dates = (self.today, asked.race)
            return goal_time.assess_swim(self.kb, css, race, km * 1000, *dates, self.goal_s)
        return goal_time.assess(
            self.kb,
            race_predictions.evidence(self.engine, self.parquet, self.today),
            self.kb["goals"][asked.goal]["race"],
            self.today,
            asked.race,
            self.goal_s,
            known["run"].get("threshold_pace"),
            self._metres(),
        )

    def _metres(self) -> float | None:
        km = self._run_km()
        return None if km is None else km * 1000

    def _run_km(self) -> float | None:
        """The kilometres of a race that has the name of a distance but can be a little shorter or
        longer (``plan_builder.NAMED_KM``): its time is judged over its own."""
        from vibesynergy.query import plan_builder

        current = self.asked.current
        named = plan_builder.named_distance(current) in plan_builder.NAMED_KM
        if self.asked.block or not named:
            return None
        return float(current["custom"]["run_km"])

    def _css_old(self) -> bool:
        """Whether the athlete's CSS is too old to judge a time by: as an old run is."""
        from vibesynergy.query import race_predictions, thresholds

        row = (thresholds.current_values(self.engine).get("swim") or {}).get("css") or {}
        if not row.get("date_set"):
            return True
        age = (self.today - date.fromisoformat(str(row["date_set"])[:10])).days
        return race_predictions.certainty(1.0, age) not in self.kb["goal_time"]["band"]

    def _judged(self) -> bool:
        """Whether a time can be predicted for this kind of race at all: not for a triathlon,
        a bike race or a trail run."""
        sports = self.asked.sports
        return sports == ("swim",) or (
            sports == ("run",) and self.asked.current.get("type") != "trail"
        )

    def _goal_time_said(self) -> dict[str, Any] | None:
        """What the preview says first about the goal time: that it is easy, ambitious or not
        realistic, or that it was not judged, and why. None without one, and for one that is
        within reach: then "on course for your goal" is true."""
        if self.goal_s is None:
            return None
        if self.goal_time and self.goal_time["now"]:
            note = self._goal_time_note()
            return note if note and note["said"] != "pace" else None
        why = "little" if self._judged() else "kind"
        if self.asked.sports == ("swim",):
            why = "css_old" if self.css else "css"
        return {"said": "not_judged", "why": why, "goal_s": round(self.goal_s)}

    def _goal_time_note(self) -> dict[str, Any] | None:
        """What is said about the goal time: when it is easier than what the athlete can do
        now, when it is more than training is likely to bring, and when race pace in the
        sessions is not that of the goal for another reason."""
        found = self.goal_time
        if found is None or self.goal_s is None or not found["now"]:
            return None
        source = (self.pace or {}).get("from")  # what the workouts say, kept with the plan
        if self.goal_s > found["now"]["slow"]:
            said = "easy"
        elif found["state"] in ("ambitious", "too_far"):
            said = found["state"]
        elif found["pace_from"] == "method" and source != "goal":
            said = "pace"
        else:
            return None
        return {
            "kind": "template_outlook",
            "state": GOAL_TIME,
            "reasons": [],
            "said": said,
            "goal_s": round(self.goal_s),
            "now_s": [round(found["now"][k]) for k in ("fast", "slow")],
            "likely_s": round(found["feasible"]["normal"]),
            **({"pace_from": source, "pace": self.pace.get("pace")} if self.pace else {}),
        }

    def _prefs(self) -> dict[str, Any]:
        from vibesynergy.query import plan_preferences

        return plan_preferences.stored(self.asked.current)

    # --- the athlete ---

    def _start(self, sport: str) -> pt.Start:
        """Where the athlete is in ``sport``: as the plan's own start said, else from what
        they did; their days and limits as they are now."""
        was = ((self.origin or {}).get("sports") or {}).get(sport)
        off = pt.days_off(self.limits, self.asked.race, self.total, sport)
        chosen: dict[str, Any] = {
            "off": off | self._no_pool() if sport == "swim" else off,
            "long_day": self.long_days.get(sport, ""),
            "css": self.css if sport == "swim" else None,
        }
        if not self.asked.three:
            chosen |= {
                "days": self.days,
                "never": self.never,
                "strength": self.strength,
                "strength_open": "strength" not in self.asked.chosen,
                "race_day": self.race_day,
                "races": self.races,
                "events": self.events,
            }
        if sport == "swim" and self.swim_days:  # the pool's days go before the training days
            chosen["days"] = self.swim_days
        if was is not None:
            laid = was.get(BEGINS_CALM) or was  # what the season was laid out from
            return pt.Start(
                longest=laid.get("longest"),
                week=laid.get("week"),
                quality=was.get("quality"),
                calm=BEGINS_CALM in was,
                **chosen,
            )
        found = pt.start_of(self.engine, self.today, sport, **chosen | self._said(sport))
        # Hard work is a part of a session: without any there is none, whatever was answered.
        longest = found.longest or found.week or 0.0
        return replace(found, quality=min(found.quality, longest)) if found.quality else found

    def _pool_gone(self, day: date) -> bool:
        from vibesynergy.query import equipment, workout_method

        return equipment.missing(workout_method.pool_kit(self.base), self.base.equipment, day)

    def _no_pool(self) -> frozenset[tuple[int, str]]:
        """The days on which the athlete has no pool, as ``Start.off``: no swim then, and what
        is left gets no heavier for it. The race itself needs none."""
        return frozenset(
            (left, on)
            for left in range(self.total)
            for n, on in enumerate(pt.DAYS)
            if (day := self.asked.last + timedelta(days=n - 7 * left)) < self.asked.ends
            and self._pool_gone(day)
        )

    def _said(self, sport: str) -> dict[str, float | None]:
        """What the athlete says about where they are in ``sport`` (:func:`said`)."""
        return said(self.asked.current, sport, self.today)

    def _own(self, sport: str) -> dict[str, str]:
        return answered(self.asked.current, sport, self.today)

    def _athlete(self) -> Any:
        if not self.asked.three:
            own = self._start(self.asked.sports[0])
            if (x := self.begins) is None:
                return own
            return replace(own, longest=x.longest, week=x.week, quality=x.quality, calm=x.calm)
        return tt.Athlete(
            sports={sport: self._start(sport) for sport in tt.SPORTS},
            days=self.days,
            never=self.never,
            strength=self.strength,
            race_day=self.race_day,
            css=self.css,
            races=self.races,
            events=self.events,
            # Whether there is a plan at all never depends on more than what is enough.
            lean=frozenset(range(self.total) if self.only_whether else ()),
        )

    def _never_less(self, size: str, athlete: Any) -> Any:
        """The athlete a new season is laid out for. Hard work from the first weeks can keep a
        small week from growing, so who does a little would get less than who does nothing. Then
        the season begins as calmly as from nothing, from their own start when that is enough and
        else from the first steps. Never when the goal would read worse for it, or when another
        sport of a triathlon would reach less."""
        if self.origin is not None or self.asked.block:
            return athlete  # laid out as it began; a block is compared as a whole
        for sport in self.asked.sports:
            own = athlete.start(sport) if self.asked.three else athlete
            if not does_little(own):
                continue

            def begins(start: pt.Start, sport: str = sport, all_of: Any = athlete) -> Any:
                if not self.asked.three:
                    return start
                return replace(all_of, sports={**all_of.sports, sport: start})

            none = self._brings(self._template(size, begins(from_zero(own)), ()))
            has = self._brings(self._template(size, athlete, ()))
            if not less(has, none):
                continue
            one = not self.asked.three
            rules = pt.rules_of(self.kb, self.asked.goal) if one else tt._rules(self.kb, sport)  # pyright: ignore[reportPrivateUsage]
            for start in calmer(own, float(rules["first_long_minutes"])):
                now = self._brings(self._template(size, begins(start), ()))
                worse = now[0] < has[0] or (self.asked.three and short_of(now, has))
                if not worse and not less(now, none):
                    athlete, self.starts[sport] = begins(start), own
                    break
        return athlete

    def _brings(self, found: dict[str, Any]) -> Brings:
        """What a season brings: how its outlook reads, its training load, and the share it
        reaches of what it lacks for the goal."""
        module: Any = tt if self.asked.three else pt
        outlook = module.outlook(self.kb, self.base, found)
        load = 0.0
        for s in (s for week in found["weeks"] for s in week["sessions"]):
            if s["role"] != pt.STRENGTH:
                plain = self.plain[s.get("sport") or self.asked.sports[0]]
                load += pt._session(plain, s, self.css)["load"]  # pyright: ignore[reportPrivateUsage]
        reached = {
            f"{r['code']}:{r.get('sport')}": r["reached"] / r["wanted"]
            for r in outlook["reasons"]
            if r.get("wanted")
        }
        return STATES.index(outlook["state"]), load, reached

    def _sizes(self, athlete: Any) -> list[str]:
        """The sizes to try, the biggest that fits the athlete's start first; for a plan under
        way its own size, and then the smaller ones."""
        if self.size:
            return [self.size]
        sizes = self.kb["goals"][self.asked.goal]["sizes"]
        module: Any = tt if self.asked.three else pt
        first = "week_from" if self.asked.three else "week_minutes"

        def least(name: str) -> float:
            found = sizes[name][first]
            return float(found[0] if isinstance(found, list) else found)

        order = sorted(sizes, key=least)
        fits = (self.origin or {}).get("size") or module.size_for(self.kb, self.asked.goal, athlete)
        return order[: order.index(fits) + 1][::-1]

    def _template(
        self, size: str, athlete: Any, done: pt.Past, kb: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        kb, names = kb or self.kb, (self.asked.method, self.asked.goal, size)
        if self.asked.three:
            return tt.season(kb, self.base, *names, weeks=self.total, athlete=athlete, done=done)
        return pt.season(kb, self.base, *names, weeks=self.total, start=athlete, done=done)

    # --- the weeks ---

    def _safe_first(self, outlook: dict[str, Any]) -> bool:
        """Whether the season is stored also when it does not reach its goal: for a new plan
        when the athlete chose that for this goal, and after a limit, which holds at once; for
        one under way also when the athlete chose the lighter weeks or changes a setting
        after a no to them, and when the plan there is was stored short of its goal already
        and the goal lacks no more than it clearly did then."""
        if self.origin is None:
            chosen = self.asked.current.get(SHORT_OF_GOAL) == self.asked.key
            if self.limit or chosen:
                return True
            then = self.agreed
        else:
            if self.limit or self.lighter or self.own:
                return True
            then = self.origin.get(SHORT)
        return then is not None and not _worse(self.kb["rules"], outlook["reasons"], then)

    def _by_holiday(self, found: dict[str, Any]) -> dict[str, Any] | None:
        """The outlook of a season with a holiday that is between the goal's lower line for one
        and the line of every new plan: tight, with the holiday as the reason. None for any
        other season, and for a goal without such a line."""
        line = pt.holiday_share(self.kb, self.asked.goal)
        if line is None or not self.events.holidays:
            return None
        usual = pt.tight_share(self.kb, self.asked.goal)
        if pt.outlook(self.kb, self.base, found, usual)["state"] != NOT_ENOUGH:
            return None
        eased = pt.outlook(self.kb, self.base, found, line)
        return {**eased, BECAUSE: HOLIDAY} if eased["state"] == "tight" else None

    def _its_holidays(self) -> list[tuple[str, str]]:
        """The holidays that made the plan under way tight and are still there; none for any
        other plan."""
        stored = (self.origin or {}).get(HOLIDAYS) or []
        return [h for h in self.events.holidays if any(_overlap(h, was) for was in stored)]

    def _only_holiday(self) -> bool:
        """Whether a holiday is all that keeps a new plan from the usual line: without it there
        is a plan. Asked of every plan that has not begun, also one that was tight before."""
        if self.cause is None:
            self.cause = self._works(no_holiday=True)
        return self.cause

    def _tight_by_holiday(self) -> bool:
        """Fills ``season`` with a new plan on the line for a holiday, when that holiday is all
        that keeps it from the usual one."""
        if self.origin is not None or self.for_holiday or not self._only_holiday():
            return False
        self.for_holiday = True
        made = not self._make()
        self.for_holiday = False
        return made

    def make(self) -> list[str]:
        """Fill ``season``, or say why not (:meth:`_make`). A block without a race stays within
        the athlete's hours: there is no goal that asks more."""
        return plan_blocks.make(self) if self.asked.block else self._make()

    def _make(self) -> list[str]:
        """Fill ``season``, or say why not. A plan under way keeps its size, unless its weeks
        are above the athlete's most hours: then the first smaller one within them, else the
        smallest that reaches the goal, and the weeks still above them are named.

        A new plan that no size brings to the goal's line is tried again with the lower line
        for a holiday, when without that holiday there is a plan: nothing else is short then."""
        from vibesynergy.query import plan_builder, plan_texts, plan_week_hours

        module: Any = tt if self.asked.three else pt
        behind = (self.asked.start - self.first).days // 7
        done = self._behind(behind) if behind else []
        # A moment new in a week that is stored already changes nothing in it.
        there = {r["date"] for r in self.rows if _is_moment(r)}
        self.moments = [x for x in self.moments if x[0] >= self.asked.start or x[0] in there]
        self.events = replace(self.events, moments=tuple(m for _, m, _ in self.moments))
        athlete = self._athlete()
        self.easy_keys = self._easy_keys(done)
        given = self.asked.current.get("hours_max")  # None: no limit was given
        # A block has no goal that asks more: it keeps to the hours, to the minute.
        more = plan_blocks.ROUNDING if self.asked.block else plan_builder.HOURS_TOLERANCE
        most = float(given) + more if given else math.inf
        why: list[str] = []
        self.needs: list[float] = []  # the fullest week of each size that is above those hours
        # Of the last size tried: the hours of the fullest week to come, and the most minutes
        # a week in the sport itself.
        self.fullest = self.in_sport = 0.0
        own: tuple[Any, ...] | None = None  # a plan under way above the athlete's hours
        short = False  # whether a size lacks something for the goal
        near = False  # whether a size is on the line for a holiday
        plain = athlete
        for size in self._sizes(athlete):
            try:
                athlete, found = self._lending(size, self._never_less(size, plain), done)
                if self.aims and given and not self.only_whether:
                    athlete, found = self._within(float(given), size, athlete, found, done)
            except pt.Unknown:
                return [METHOD]
            faults = module.faults(self.kb, self.base, found)
            outlook = module.outlook(self.kb, self.base, found)
            if eased := self._by_holiday(found):
                near = True
                # A plan under way that its holiday made tight says so as long as it is, and a
                # limit holds at once.
                on = self._its_holidays() or (
                    self.origin is None and self.limit and self._only_holiday()
                )
                if self.for_holiday or on:
                    outlook = eased
            lacking = outlook["state"] == "not_enough"
            if faults:
                log.info("the %s template has faults: %s", size, "; ".join(faults[:5]))
                why.append(FAULTS)
            elif lacking and (own is not None or not self._safe_first(outlook)):
                short = True
                self.outlook = self.outlook or outlook
                why.append(NOT_ENOUGH)
                if eased and self.origin is None:  # with more hours it can be tight, and made
                    fullest = max(w["hours"] for w in self._weeks(found, behind)[0])
                    self.tight_needs += [fullest] if fullest > most else []
            else:
                weeks, notes = self._weeks(found, behind)
                hours = {
                    w["start"]: plan_blocks.full(self, w) if self.asked.block else w["hours"]
                    for w in weeks
                }
                over = [start for start, n in hours.items() if n > most]
                self.fullest = max(hours.values(), default=0.0)
                if self.asked.block:
                    if beside := plan_blocks.on_top(self, weeks):
                        state = "tight" if outlook["state"] == "on_course" else outlook["state"]
                        said = [*outlook["reasons"], *beside]
                        outlook = {**outlook, "state": state, "reasons": said}
                    self.in_sport = max(r["minutes"] for r in pt.card(self.kb, self.base, found))
                if self.aims and not self.only_whether:
                    outlook, more = self._beside_race(found, outlook, size, athlete, done)
                    notes += [plan_texts.with_text(n) for n in more]
                running = self._running(found, behind)
                notes += self._running_lost(found, behind)
                made = (found, size, athlete, weeks, notes, outlook, running)
                if not over:
                    self._finish(*made)
                    return []
                why.append(HOURS)
                self.needs.append(self.fullest)
                if self.origin is not None or self.over_hours:
                    own = (made, over)  # the smallest one comes closest
            if self.origin is not None and (own is None or self.partial):
                break  # a smaller size is only for fewer hours
        if own is None:
            if near and self._tight_by_holiday():
                return []
            new = self.origin is None and not self.only_whether and not self.for_holiday
            tried = (short or FAULTS in why) and new and HOURS not in why
            if tried and (taken := self._in_the_way()):
                return taken  # there is time enough: the rest of the season takes it
            return list(dict.fromkeys(why))
        made, over = own
        flag = {
            "kind": "template_hours",
            "weeks": over,
            "max": plan_builder.high_hours(self.asked.current),
            "covers": plan_week_hours.covers_of(self.asked.current),
        }
        if self.asked.block:
            flag["alone"] = True
        if not self.partial:
            made[4].append(plan_texts.with_text(flag))
        self._finish(*made)
        return []

    def _lending(self, size: str, athlete: Any, done: Any) -> tuple[Any, dict[str, Any]]:
        """The season, and the athlete it is for: with what its weeks lend to race blocks."""
        found = self._template(size, athlete, self._to_come(size, athlete, done))
        if not self.blocks.on:
            return athlete, found
        kinds = [w["kind"] for w in found["weeks"]]
        if self.asked.current.get("hours_max"):
            hours = self.blocks.hours(found["weeks"], self.begin)
            room = [  # without what the races of a week take, as the week calculation has it
                template_events.week(athlete, w["to_race"]).minutes(60 * h)
                for w, h in zip(found["weeks"], hours, strict=True)
            ]
        else:  # no limit was given: the weeks are as long as the plan makes them
            least = 60 * float(self.asked.current.get("hours_min") or 0)
            room = [
                max(row["minutes"], least if row["kind"] in ("load", "peak") else 0.0)
                for row in pt.card(self.kb, self.base, found)
            ]
        lent = self.blocks.lend(self.first, kinds, room)
        if not lent:
            return athlete, found
        athlete = replace(athlete, events=replace(athlete.events, lent=lent))
        return athlete, self._template(size, athlete, self._to_come(size, athlete, done))

    def _within(
        self, most: float, size: str, athlete: Any, found: dict[str, Any], done: Any
    ) -> tuple[Any, dict[str, Any]]:
        """The season with what is enough to swim, and no more, in the weeks that would be above
        the athlete's most hours with the swimming the plan aims for."""
        for _ in range(AIM_TRIES):
            weeks = self._weeks(found, len(done))[0]
            to_race = [w["to_race"] for w in found["weeks"][-len(weeks) :]]
            full = {n for n, w in zip(to_race, weeks, strict=True) if w["hours"] > most}
            if full <= athlete.lean:
                break
            athlete = replace(athlete, lean=athlete.lean | full)
            found = self._template(size, athlete, self._to_come(size, athlete, done))
        return athlete, found

    def _beside_race(
        self, found: dict[str, Any], outlook: dict[str, Any], size: str, athlete: Any, done: Any
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """The outlook, with the other races as the reason when those are all that makes it
        tight, and a note when the season has less swimming than it aims for, with why: the
        hours, those races, the training days, or the time there is."""
        short, tight = tt.short_of_aim(self.kb, self.base, found), outlook["state"] == "tight"

        def without(**left_out: Any) -> dict[str, Any]:
            other = replace(athlete, **left_out)
            return self._template(size, other, self._to_come(size, other, done))

        why = "hours" if athlete.lean else None
        if athlete.races and (tight or (short and not why)):
            alone = without(races=())
            if tight and tt.outlook(self.kb, self.base, alone)["state"] == "on_course":
                outlook = {**outlook, BECAUSE: RACE}
            if not why and not tt.short_of_aim(self.kb, self.base, alone):
                why = "race"
        if not short:
            return outlook, []
        if not why and athlete.days:
            why = None if tt.short_of_aim(self.kb, self.base, without(days=())) else "days"
        return outlook, [{"kind": "template_aim", "why": why or "time", **short}]

    def _in_the_way(self) -> list[str]:
        """What keeps a new season from its goal, when there is a plan without it: the fixed
        moments, the events or the other races of the athlete, the blocks for those, or a rhythm
        or taper other than the template's. One of them when that is enough, else no more of them
        than it takes. Each plan is really made, as it is once the athlete leaves that out. When
        that one asks more hours than the athlete has, those are named too (``HOURS``)."""
        chosen, goal = _chosen(self.engine, self.asked), self.own_kb["goals"][self.asked.goal]
        every = self.own_kb["methods"][self.asked.method]["recovery_every"]
        found = self.events
        there = {
            RACE_BLOCKS: self.blocks.on,
            FIXED_MOMENTS: bool(self.moments),
            EVENTS: bool(found.off or found.quiet or found.hard),
            # An A race just before the season is behind the athlete: that one is no choice.
            RACE_BETWEEN: any(r["priority"] != "A" for r in self.asked.between),
            RHYTHM: chosen["every"] not in (None, every),
            TAPER: chosen["taper"] not in (None, goal["taper_weeks"]),
        }
        codes = [code for code, is_there in there.items() if is_there]

        full: list[list[str]] = []  # without these only the hours are too few

        def works(out: list[str]) -> bool:
            lacks = self._lacks(left=self.asked.left | {*out})
            if HOURS in lacks:
                full.append([*out, HOURS])
            return not lacks

        if one := next((code for code in codes if works([code])), None):
            return [one]
        if len(codes) < 2 or not works(codes):
            return full[0] if full else []
        for code in tuple(codes):  # what may stay in, stays in
            less = [c for c in codes if c != code]
            if len(codes) > 2 and works(less):
                codes = less
        return codes

    def event_names(self) -> list[str]:
        """What the athlete calls the events that take days of this season, each once; none when
        they are more than a sentence holds."""
        from vibesynergy.query import races as own_races

        monday = self.asked.race - timedelta(days=self.asked.race.weekday())
        taken = self.events.off | self.events.quiet | self.events.hard
        found: dict[str, None] = {}
        for event in own_races.event_rows(self.engine, self.first, self.asked.race):
            until = date.fromisoformat(event["extra"]["end"])
            first = (event["date"] - monday).days
            if taken & {*range(first, first + (until - event["date"]).days)} and event["title"]:
                found[str(event["title"])] = None
        return [*found] if len(found) <= NAMED_EVENTS else []

    def beside(self) -> dict[str, Any]:
        """What does work with the athlete's moments and events in it: one training day more
        (``days``, how many that makes) and a later race (``from``, which day). Both were really
        made; what does not help is not in it. ``tight``: which of them give a plan that is only
        tight because of a holiday."""
        out: dict[str, Any] = {}
        days = self.asked.current.get("training_days") or list(range(7))
        tight = []
        self.eased = False
        if len(days) < 7 and self._on_any_days(len(days) + 1, self.asked.race, {}):
            out["days"] = len(days) + 1
            tight += ["days"] if self.eased else []
        # Beside a fixed training more weeks can be worse: a day soon is looked at first.
        if first := self._from({}, SOON_WEEKS) or self._from({}):
            out["from"] = first
            tight += ["from"] if self._only_tight(race=date.fromisoformat(first)) else []
        return {**out, TIGHT: tight} if tight else out

    def helps(self) -> dict[str, Any]:
        """What does work when there is not enough time: from which day a race of this distance
        has a plan (``from``), what more days or hours a week give (``more``), without either
        whether the start is too low for it (``too_far``), and the longest
        shorter distance that has one on this day (``goal``). Each was really made, with the
        rest of the athlete's days, hours and start."""
        from vibesynergy.query import plan_builder

        works = self._works
        out: dict[str, Any] = {}
        if first := self._from({}):
            out["from"] = first
            if self._only_tight(race=date.fromisoformat(first)):
                out[TIGHT] = ["from"]
        if more := self.more(later="from" not in out):
            out["more"] = more
        if not out and self._start_too_low():
            out["too_far"] = True
        goals = self.kb["goals"]
        mine = goals[self.asked.goal]

        def now(goal: str) -> dict[str, Any]:
            g = goals[goal]
            return plan_builder.as_distance(self.asked.current, g.get("distance", g["race"]))

        def long(goal: dict[str, Any]) -> float:
            return float(goal["enough"]["ride"]) if self.asked.three else _farthest(goal)

        shorter = [
            g
            for g, x in goals.items()
            if x["sport"] == mine["sport"]
            and has_template(self.kb, g, self.asked.method)
            and long(x) < long(mine)
        ]
        shorter.sort(key=lambda g: -long(goals[g]))
        if found := next((g for g in shorter if works(goal=g, current=now(g))), None):
            out["goal"] = goals[found]["race"]
        return out

    def _other(self, **other: Any) -> _Maker:
        """The same question with something else in it, as a new season."""
        about = (self.engine, self.data_dir, self.today, self.own_kb)
        return _Maker(*about, self._question(**other), None, self.plan_id)

    def _question(self, **other: Any) -> _Asked:
        asked = self.question
        race = other.get("race", asked.race)
        if race != asked.race and not asked.block:  # the race of this plan moves along
            moved = [{**r, "date": race} if r["date"] == asked.race else r for r in asked.upcoming]
            other = {"upcoming": moved, **other}
        if race > asked.race:  # the races after this one come before it then
            after = [r for r in asked.upcoming if asked.race < r["date"] < race]
            other = {"between": [*asked.between, *after], **other}
        if race != asked.race or other.get("goal", asked.goal) != asked.goal:
            other = {"left": set(), **other}  # that was chosen for this goal and day only
        return replace(asked, **other)

    def _works(self, **other: Any) -> bool:
        return not self._lacks(**other)

    def _lacks(self, **other: Any) -> list[str]:
        """Why there is no plan for that question; nothing when there is one."""
        asked = self._question(**other)
        if waits := [c for c in _unfit(self.engine, self.own_kb, asked) if c not in asked.left]:
            return waits
        one = self._other(**other)
        one.only_whether = True
        lacks = one.make()
        if not lacks and one.season["outlook"].get(BECAUSE) == HOLIDAY:
            self.eased = True
        return lacks

    def _only_tight(self, **other: Any) -> bool:
        """Whether the plan for that question is only tight because of a holiday."""
        self.eased = False
        return self._works(**other) and self.eased

    def _start_too_low(self) -> bool:
        """Whether it is where the athlete starts that keeps this distance out of reach, also
        for a race ``LATER_WEEKS`` later: without a limit, and with all left out that could
        stand in the way, there still is not enough time."""
        race = self.asked.race + timedelta(weeks=LATER_WEEKS)
        one = self._other(race=race, left=set(LEAVABLE))
        return not self.limits and one.make() == [NOT_ENOUGH]

    def _from(self, more: dict[str, Any], within: int = LATER_WEEKS) -> str | None:
        """From which day a race of this distance has a plan with these settings; None when it
        has none ``within`` so many weeks later."""
        race, current = self.asked.race, {**self.asked.current, **more}

        def works(weeks: int) -> bool:
            return self._works(race=race + timedelta(weeks=weeks), current=current)

        least, most = 0, self._weeks_later(within)
        if not most or not works(most):
            return None
        while most - least > 1:  # more weeks are never worse: halve
            middle = (least + most) // 2
            least, most = (least, middle) if works(middle) else (middle, most)
        return (race + timedelta(weeks=most)).isoformat()

    def _weeks_later(self, within: int = LATER_WEEKS) -> int:
        """How many weeks later the race can be: it stays before the athlete's next main race."""
        race = self.asked.race
        main = [r["date"] for r in self.asked.upcoming if r["priority"] == "A"]
        return min([within, *(((day - race).days - 1) // 7 for day in main if day > race)])

    def more(self, *, later: bool = False) -> dict[str, Any] | None:
        """What the athlete has to give more of a week for this goal: training ``days``, when
        there are fewer than the smallest plan has, and ``hours`` at most, when its fullest
        week has more. None when that does not help on the day of the race; ``later``: then
        also whether it does for a later race, and ``from`` which day. ``tight``: the plan is
        then only tight because of a holiday."""
        days = self.asked.current.get("training_days") or list(range(7))
        sizes = self.kb["goals"][self.asked.goal]["sizes"].values()
        least = min(int(size["days_min"]) for size in sizes)
        race = self.asked.race
        for weeks in (0, self._weeks_later()) if later else (0,):
            # Only how many days is said: so many that it holds whichever the athlete adds.
            for count in range(least, 8) if len(days) < least else (0,):
                give: dict[str, Any] = {}
                if count:
                    give["training_days"] = _more_days(days, count)
                hours = self._hours_for(race + timedelta(weeks=weeks), give)
                if hours is None:
                    continue
                out: dict[str, Any] = {"days": count} if count else {}
                if hours:
                    out["hours"] = give["hours_max"] = hours
                day = race
                if weeks:
                    if not (first := self._from(give)):
                        continue
                    out["from"], day = first, date.fromisoformat(first)
                self.eased = False
                if not count or self._on_any_days(count, day, give):
                    asks = {"race": day, "current": {**self.asked.current, **give}}
                    if self.eased or (give and not count and self._only_tight(**asks)):
                        out[TIGHT] = True
                    return out if give else None
        return None

    def _on_any_days(self, count: int, race: date, give: dict[str, Any]) -> bool:
        """Whether there is a plan with so many training days a week, whichever days the athlete
        adds: only how many is said."""
        days = self.asked.current.get("training_days") or list(range(7))
        more = combinations([d for d in range(7) if d not in days], count - len(days))
        current = {**self.asked.current, **give}
        return all(
            self._works(race=race, current={**current, "training_days": sorted([*days, *x])})
            for x in more
        )

    def _hours_for(self, race: date, give: dict[str, Any]) -> float | None:
        """The most hours a week a plan for this day needs, in half hours: 0 when it is made
        with the hours there are, None when no number of hours makes it. No week is above it,
        though a few minutes would be let through."""
        one = self._other(race=race, current={**self.asked.current, **give})
        if not one.make():
            return 0.0
        for need in (*sorted(one.needs)[:1], *sorted(one.tight_needs)[:1]):
            first = math.ceil(need * 2) / 2
            for hours in (first, first + 0.5):  # other races take a share of the hours
                current = {**self.asked.current, **give, "hours_max": hours}
                if self._works(race=race, current=current):
                    return hours
        return None

    def _far_note(self, weeks: list[dict[str, Any]]) -> dict[str, Any] | None:
        """What the longest run of the plan is in kilometres, when the goal says that a run
        under so many of them (``say_under_km``) leaves much of the race new. A plan with a
        longest run in minutes is as good for a slow runner, and shorter in distance."""
        under = self.kb["goals"][self.asked.goal].get("say_under_km")
        if not under:
            return None
        long = max(s["minutes"] for w in weeks for s in w["sessions"] if s.get("role") == "long")
        flag = {"kind": "template_outlook", "state": "distance", "reasons": [], "minutes": long}
        if not self.run_pace:
            return {**flag, "under": under}
        low, high = self.kb["measures"]["run"]["easy"]["pace"]
        km = long * 60 / self.run_pace * (low + high) / 200
        return {**flag, "km": round(km)} if km < under else None

    def _hard_dates(self, found: dict[str, Any]) -> set[date]:
        """The hard days of a season in one sport, with those of the race blocks in the weeks
        that are stored already."""
        sport, rules = self.asked.sports[0], self.kb["rules"]

        def hard(s: dict[str, Any]) -> bool:
            if s["role"] in ("key", "test"):
                return True
            if s["role"] in (pt.STRENGTH, template_events.FIXED) or sport == "swim":
                return False
            return pt._hard(rules, pt._session(self.methods[sport], s))  # pyright: ignore[reportPrivateUsage]

        out = {
            self.first + timedelta(days=7 * n + pt.DAYS.index(s["day"]))
            for n, week in enumerate(found["weeks"])
            for s in week["sessions"]
            if hard(s)
        }
        for r in self.rows:
            stamp = (r["workout"] or {}).get("template") or {}
            load = (self.base.values(str(stamp.get("id"))) or {}).get("load")
            if stamp.get("block") and load == "hard":
                out.add(r["date"])
        return out

    def _weeks(
        self, found: dict[str, Any], behind: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The weeks from the first Monday that is built, in the builder's shape."""
        from vibesynergy.query import (
            equipment,
            limits,
            plan_builder,
            plan_week_hours,
            template_life,
        )

        covers = plan_week_hours.covers_of(self.asked.current)
        light = template_life.Light(
            plan_blocks.light_of(self) if self.asked.block else self.asked.current, self.base
        )
        counts: dict[str, dict[str, int]] = {}
        race_days = {self.asked.ends, *(r["date"] for r in self.asked.between)}
        out, hard = [], self._hard_dates(found) if self.blocks.on else set[date]()
        for n, week in enumerate(found["weeks"]):
            if n < behind:
                continue
            monday = self.first + timedelta(days=7 * n)
            sunday = monday + timedelta(days=6)
            sessions = [
                self._session(monday, s)
                for s in week["sessions"]
                if s["role"] != template_events.FIXED
            ]
            sessions = [s for s in sessions if date.fromisoformat(s["date"]) < self.asked.ends]
            own = [x for x in self.moments if monday <= x[0] <= sunday]
            sessions += [
                plan_builder._moment_session(row, day.isoformat(), self.base)  # pyright: ignore[reportPrivateUsage]
                for day, _, row in own
            ]
            near = template_events.week(found["start"], week["to_race"])
            away = {monday + timedelta(days=pt.DAYS.index(d)) for d in near.away}
            sessions = self.blocks.add(n, monday, sessions, near, hard)
            hard |= {date.fromisoformat(s["date"]) for s in sessions if _hard_block(s)}
            sessions, dry = equipment.without_pool(sessions, self.base)  # those of a block
            sessions = light.add(monday, sessions, race_days | away, [x[:2] for x in own])
            sessions, counted, _cut = limits.apply_week(
                sessions, self.limits, self.base, Methods(self.engine, self.kb)
            )
            for ident, numbers in counted.items():
                mine = counts.setdefault(ident, {"dropped": 0, "changed": 0})
                for key, value in numbers.items():
                    mine[key] = mine.get(key, 0) + value
            sessions.sort(key=_order)
            # The swims of the days without a pool: stored, so they can come back with it.
            no_pool = [
                self._session(monday, s)
                for s in week.get("off") or []
                if s.get("sport") == "swim"
                and (day := monday + timedelta(days=pt.DAYS.index(s["day"]))) < self.asked.ends
                and self._pool_gone(day)
                and "swim" not in limits.paused_sports(self.limits, day)
            ]
            no_pool += [
                s
                for s in dry
                if "swim" not in limits.paused_sports(self.limits, date.fromisoformat(s["date"]))
            ]
            blocks = [s["sport"] for s in (*sessions, *dry) if s.get("block")]
            sports = plan_week_hours.per_sport(sessions, (*self.asked.sports, *blocks), covers)
            counted_min = sum(
                s["minutes"] for s in sessions if plan_week_hours.counts(s, (), covers, True)
            )
            hours = round(counted_min / 60, 2)
            out.append(
                {
                    "start": monday.isoformat(),
                    "phase": week["phase"],
                    # A peak week is a load week in its own phase, as the builder stores it.
                    "kind": "load" if week["kind"] == "peak" else week["kind"],
                    "hours": hours,
                    "planned_hours": hours,
                    "line_hours": hours,
                    "sports": sports,
                    "sessions": sessions,
                    "left_out": no_pool,
                    "checks": [self._gave(monday, s) for s in week.get(template_races.GAVE, ())],
                    "races": [
                        {
                            "title": r["title"],
                            "date": r["date"].isoformat(),
                            "priority": r["priority"],
                        }
                        for r in self.asked.upcoming
                        if monday <= r["date"] <= sunday
                    ],
                    "race_load": [
                        {"priority": r.priority, "minutes": r.minutes or None} for r in near.races
                    ],
                    "race_hours": round(near.beside(counted_min) / 60, 2),
                    "own_lengths": True,
                    "hours_detail": plan_week_hours.week_hours(
                        hours, sessions, None, (), covers, True
                    ),
                }
            )
        notes = [plan_builder.goal_note(self.asked.current, None, self._named())]
        notes += self.race_notes + plan_builder.completeness_notes(out, 0, {})
        self.blocks.count_eased(out)
        notes += self.blocks.notes(self.lang)
        return out, notes + light.notes() + limits.season_notes(self.limits, counts)

    def _named(self) -> Any:
        """The training method for the note on the goal of a plan without a race."""
        from vibesynergy.query import plan_methods

        if not self.asked.block:
            return None
        if self.named is None:  # read once: a block is laid out many times
            self.named = plan_methods.season_plan(self.engine, self.asked.current, self.base)[:1]
        return self.named[0]

    def _running_lost(self, found: dict[str, Any], behind: int) -> list[dict[str, Any]]:
        """The long and hard sessions of the running week on a day the athlete is away: that
        week stays as it is stored, so it is said that they are still there. And those that a
        race or days away, new in that week, take out of it."""
        from vibesynergy.query import plan_builder

        if self.partial or not behind:
            return []
        monday, week = self.first + timedelta(days=7 * (behind - 1)), found["weeks"][behind - 1]
        away = template_events.week(found["start"], week["to_race"]).away
        stay = [
            {"kind": "away_stays", "sport": s["sport"], "role": ROLES.get(s["role"], s["role"])}
            for s in week["sessions"]
            if s["day"] in away
            and s["role"] in template_races.NAMED
            and "at" not in s  # not done yet
            and monday + timedelta(days=pt.DAYS.index(s["day"])) >= self.today
        ]
        return plan_builder.completeness_notes(
            [
                {
                    "start": monday.isoformat(),
                    "checks": [*stay, *(self._gave(monday, s) for s in self.cut)],
                }
            ],
            0,
            {},
        )

    def _gave(self, monday: date, s: dict[str, Any]) -> dict[str, Any]:
        """A session that made way for a race, an event or a fixed moment, as the week
        calculation names one."""
        from vibesynergy.query import plan_builder

        done = {**self._session(monday, s), "role": ROLES.get(s["role"], s["role"])}
        why = str(s.get(template_races.WHY) or "race")
        kind = "race_dropped" if why == "race" else "dropped"
        if s.get(template_races.AS_LONG):
            kind = "race_long" if why == "race" else "fixed_long"
        elif s.get(template_races.AS_KEY):
            kind = "fixed_key"
        return plan_builder._problem(done, kind, why)  # pyright: ignore[reportPrivateUsage]

    def _session(self, monday: date, s: dict[str, Any]) -> dict[str, Any]:
        """One session of the template as the builder writes it."""
        from vibesynergy.query import equipment, plan_builder, workout_library

        strength = s["role"] == pt.STRENGTH
        sport = "strength" if strength else s.get("sport") or self.asked.sports[0]
        method = self.base if strength else self.methods[sport]
        n, ident, params = pt.DAYS.index(s["day"]), s["template"], s["params"]
        if not strength:
            params = pt.in_metres(self.plain[sport], ident, params, self.css)
        # A test of power on a day without a power meter: an easy ride of the same length.
        stand_in = workout_library.without_power(ident, params, method, monday + timedelta(days=n))
        ident, params = stand_in or (ident, params)
        done = plan_builder._render(  # pyright: ignore[reportPrivateUsage]
            monday, n, sport, ident, params, method
        )
        role = session_role(s)
        out = {**done, "role": "easy" if stand_in else role}
        if strength and method.agreements:  # with what gave way to them, so it can come back
            out = equipment.refit([out], method)[0]
        if stand_in:
            out["instead_of"] = {"id": s["template"], "params": s["params"]}
        if not strength:
            out[MEASURED] = {
                "sport": sport,
                "measure": self.measures[sport],
                "race": self.kb["goals"][self.asked.goal]["race"],
                "shift": self.shift,
                "role": s["role"],
                "rank": s["rank"],
                **({PACE: self.pace} if self.pace else {}),
            }
        return out

    def _finish(
        self,
        found: dict[str, Any],
        size: str,
        athlete: Any,
        weeks: list[dict[str, Any]],
        notes: list[dict[str, Any]],
        outlook: dict[str, Any],
        running: dict[str, Any] | None,
    ) -> None:
        from vibesynergy.query import (
            brick_pairs,
            plan_goal,
            plan_texts,
            plan_week_hours,
        )

        asked, current = self.asked, self.asked.current
        self.laid = found
        starts = {s: athlete.start(s) if asked.three else athlete for s in asked.sports}
        own = {**starts, **self.starts}
        record = (
            {
                **self.origin,
                "key": asked.key,
                "size": size,
                "weeks": self.total,
                "shift": self.shift,
            }
            if self.origin is not None
            else {
                "kind": TEMPLATE,
                "key": asked.key,
                "method": asked.method,
                "goal": asked.goal,
                "size": size,
                "first": self.first.isoformat(),
                "weeks": self.total,
                "measures": self.measures,
                "shift": self.shift,
                "sports": {
                    sport: {
                        "longest": own[sport].longest,
                        "week": own[sport].week,
                        "quality": x.quality,
                        **({BEGINS_CALM: {"longest": x.longest, "week": x.week}} if x.calm else {}),
                        # Which of them are the athlete's own answers.
                        **(
                            {"said": told}
                            if (told := sorted(set(self._own(sport)) & set(MOST_MINUTES)))
                            else {}
                        ),
                    }
                    for sport, x in starts.items()
                },
            }
        )
        # Stored short of the goal, by the athlete's choice or a limit: what it lacked then.
        gone = (SHORT, TIGHT, HOLIDAYS, RHYTHM, PACE, RUN_KM)
        record = {k: v for k, v in record.items() if k not in gone}
        if self.aims:
            record[AIMS] = True
        record |= {GOAL_TIME: self.goal_s, **plan_blocks.kept(self.kb, asked.goal)}
        if self.pace:
            record[PACE] = self.pace
        if km := self._run_km():
            record[RUN_KM] = km
        if self.rhythm:
            record[RHYTHM] = self.rhythm
        if self.blocks.on:
            record[BEGIN] = self.begin
        if outlook["state"] == NOT_ENOUGH:
            record[SHORT] = outlook["reasons"]
        by_holiday = outlook.get(BECAUSE) == HOLIDAY
        mine = self._its_holidays()
        if by_holiday or (SHORT in record and mine):  # short for now: it can be tight again
            record[TIGHT] = outlook["reasons"]
            record[HOLIDAYS] = [[*h] for h in mine or self.events.holidays]
        wanted = self._asks(found["under_way"], by_holiday)
        pair = self._pair()
        race = asked.race.isoformat()
        if outlook["state"] != "on_course":
            notes.append(plan_texts.with_text({"kind": "template_outlook", **outlook}))
        if (
            self.origin is None
            and outlook["state"] != NOT_ENOUGH
            and (far := self._far_note(weeks))
        ):
            notes.append(plan_texts.with_text(far))
        if note := self._goal_time_note():
            notes.append(plan_texts.with_text(note))
        if self.easy_keys:
            flag = {"kind": "template_threshold", "sports": self.easy_keys}
            notes.append(plan_texts.with_text(flag))
        if self.own and outlook["state"] == NOT_ENOUGH:
            # The athlete's own change stores the lighter weeks: the preview says so first.
            notes.append(plan_texts.with_text({"kind": "template_lighter_own"}))
        made = None
        if pair is not None:
            raced = tt.raced_bricks(self.kb, self.base, found)  # those are no sessions
            pair["count_min"] = max(pair["count_min"] - raced, 0)
            n, _why = brick_pairs.count({"race_date": race, "weeks": weeks}, pair)
            made = {"made": n, "asked": int(pair["count_min"])}
            if any(r["code"] == "bricks" for r in outlook["reasons"]):
                # Fewer is tight, and its note says so: no reason to refuse the season it is in.
                pair["count_min"] = min(n, pair["count_min"])
        self.season = {
            "race_date": race,
            "race_name": asked.name or plan_blocks.name(current, self.lang),
            "end_date": race,
            "hours_cap": {
                "max": current.get("hours_max"),
                "covers": plan_week_hours.covers_of(current),
            },
            "race_sim": None,
            "race_sim_tests": None,
            "start": asked.start.isoformat(),
            "language": self.lang,
            "start_point": None,
            "weeks": weeks,
            "notes": notes,
            "goal": {"asks": wanted, "gaps": plan_goal.gaps(weeks, wanted, made), "pair": pair},
            "blocks": self.blocks.found["blocks"],
            "block_methods": {s: self.blocks.methods.get(s) for s in self.blocks.found["sports"]},
            "method": {
                "season_method": None,
                "workout_method": self.base.version,
                "plan_method": None,
                "template": {k: record[k] for k in ("method", "goal", "size")},
            },
            RECORD: record,
            "outlook": outlook,
            GOAL_TIME: self._goal_time_said(),
            "kept": found["kept"],
        }
        if running is not None:
            self.season[RUNNING] = running

    # --- what the goal asks ---

    def _asks(self, under_way: bool, by_holiday: bool = False) -> dict[str, float]:
        """Per sport the minutes its longest session has to reach: where the template's own
        judgement turns from tight to not enough (``by_holiday``: on the line for a holiday)."""
        if self.asked.block:
            return {}  # no distance to be ready for
        enough = self.kb["goals"][self.asked.goal]["enough"]
        share = pt.tight_share(self.kb, self.asked.goal, under_way)
        if by_holiday:
            share = min(share, pt.holiday_share(self.kb, self.asked.goal) or share)
        if self.asked.three:
            return {sport: enough[sport] * share for sport in ("ride", "run")}
        sport = self.asked.sports[0]
        if "continuous" in enough:  # metres: the time this swimmer needs for that session
            return {
                sport: pt.whole_minutes(self.plain[sport], enough["continuous"] * share, self.css)
            }
        return {sport: enough["long"] * share}

    def _pair(self) -> dict[str, Any] | None:
        """The long bricks the goal asks, as ``brick_pairs`` counts them."""
        g = self.kb["goals"][self.asked.goal]
        rule = g.get(tt.BRICK)
        if not self.asked.three or not isinstance(rule, dict):
            return None
        low, high = rule["run_minutes"]
        return {
            "last_weeks": rule["last_weeks"],
            "count_min": g["enough"]["bricks"],
            "count_max": rule["count"][1],
            "ride_min": rule["ride_minutes"],
            "ride_max": max(z["ride"][1] for z in g["sizes"].values()),
            "run_min": low,
            "run_max": high,
            "days_before_race": 7 * rule["last_before_weeks"],
            "ride_templates": [tt.RACE_RIDE],
            "run_templates": [tt.PLAIN_RUN, tt.RACE_RUN],
        }

    # --- the weeks behind the athlete ---

    def _behind(self, weeks: int) -> list[list[dict[str, Any]]]:
        """The first ``weeks`` weeks of the plan as they really went: every stored session
        of the plan's sports with what was done of it, and what was done besides. A day that
        is still to come counts as planned, and so does a day of which nothing is known: one
        with nothing from any source on it or after it (``_done``). Not known is not the same
        as not done; an empty week with training or a reading of the watch after it was
        missed."""
        from vibesynergy.query import plan_model
        from vibesynergy.query.plan import family
        from vibesynergy.store.schema import plan_session

        last = self.first + timedelta(days=7 * weeks - 1)
        with self.engine.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    select(plan_session)
                    .where(
                        plan_session.c.plan_id == self.plan_id,
                        plan_session.c.date.between(self.first, last),
                        plan_session.c.status != plan_model.SKIPPED,
                    )
                    .order_by(plan_session.c.date, plan_session.c.id)
                ).mappings()
            ]
        self.rows = rows
        did, seen = self._done(self.first, last)
        known = max(seen, default=None)  # the last day of which anything is known
        out = []
        for n in range(weeks):
            monday = self.first + timedelta(days=7 * n)
            days = [monday + timedelta(days=i) for i in range(7)]
            held: list[dict[str, Any]] = []
            for sport in self.asked.sports:
                mine = [r for r in rows if r["date"] in days and family(r["sport"]) == sport]
                acts = [x for x in did if x.day in days and x.sport == sport]
                held += self._held(sport, mine, acts, known)
            # In the order in which they were done; what is still to come by its rank.
            held.sort(key=lambda s: (pt.DAYS.index(s["day"]), s.get("at", 0.0), s["rank"]))
            out.append(held)
        return out

    def _easy_keys(self, done: list[list[dict[str, Any]]]) -> list[str]:
        """The sports of which every key session that was done for its full time counts as easy
        by its recording, so the next ones stay small: the athlete held back, or the threshold
        is set too high. One that counts, or a threshold that was changed since, ends it."""
        rules, out = self.kb["rules"], []
        for sport in self.asked.sports:
            metrics = [
                metric
                for measure, (_, metric) in RECORDED.get(sport, {}).items()
                if measure != "pace"  # speed never says that a session was easy
            ]

            def now(day: date, sport: str = sport, metrics: list[str] = metrics) -> bool:
                values = [
                    [self._timeline.value(sport, m, d) for m in metrics] for d in (day, self.today)
                ]
                return values[0] == values[1]

            counted = [
                pt.achieved(self.plain[sport], s, "work", rules, self.css)
                for n, week in enumerate(done)
                for s in week
                if s["sport"] == sport
                and s["role"] == "key"
                and "at" in s  # done, and not still to come
                and s["planned"]["work"] > 0
                and s["did"]["minutes"] >= rules["done_share"] * s["planned"]["minutes"]
                and now(self.first + timedelta(days=7 * n + pt.DAYS.index(s["day"])))
            ]
            if counted and not any(counted):
                out.append(sport)
        return out

    def _to_come(
        self, size: str, athlete: Any, done: list[list[dict[str, Any]]]
    ) -> list[list[dict[str, Any]]]:
        """The weeks behind, with the days still to come at no more than what follows from the
        weeks before them. The stored week can be far too much after weeks that were missed;
        a season that builds on it as if it were done would go on from training nobody did."""
        now = (self.today - self.first).days // 7
        out = [[dict(s) for s in week] for week in done]
        self.anew, self.cut = {}, []
        for n in range(max(now, 1), len(done)):
            fits = self._template(size, athlete, out[:n])["weeks"][n]["sessions"]
            from_day = self.today.weekday() if n == now else 0
            # The week that runs is stored lighter too, when all the weeks after it are made.
            if n == now == len(done) - 1 and not self.partial:
                self.anew = self._lighter_week(out[n], fits)
                stored = list(out[n])
                out[n] = [s for s in out[n] if s["sport"] not in self.anew or not self._open(s)]
                out[n] += [s for sessions in self.anew.values() for s in sessions]
                out[n].sort(key=lambda s: (pt.DAYS.index(s["day"]), s.get("at", 0.0), s["rank"]))
                near = template_events.week(athlete, self.total - 1 - n)
                self.cut = template_races.gone(stored, out[n], near)
            for sport in self.asked.sports:
                pool = self._pool(sport, fits)
                work = sum(s["did"]["work"] for s in pool)
                mine = [s for s in out[n] if s["sport"] == sport]
                still = [s for s in mine if pt.DAYS.index(s["day"]) >= from_day]
                behind = [s for s in mine if pt.DAYS.index(s["day"]) < from_day]
                self._take_all(pool, behind, len(still))
                for s in behind:
                    work -= min(s["did"]["work"], s["planned"]["work"])
                lengths = sorted(s["did"]["minutes"] for s in pool)
                for s in sorted(still, key=lambda s: -s["did"]["minutes"]):
                    most = lengths.pop() if lengths else 0.0
                    s["did"] = _share(s["did"], min(s["did"]["minutes"], most))
                asked, work = sum(s["did"]["work"] for s in still), max(work, 0.0)
                for s in still:
                    if asked > work + 1e-6:
                        s["did"] = self._worked(s["did"], s["did"]["work"] * work / asked)
        return out

    @cached_property
    def _stays(self) -> set[str]:
        """The stored sessions that a rebuild leaves as they are (``plan_builder.merge``):
        agreed with the athlete, a fixed moment, or written by hand."""
        from vibesynergy.query import chat_approval, plan_builder, workout_method

        assert self.plan_id is not None
        is_agreed = plan_builder.agreed_on(self.engine, self.plan_id, release=self.release)
        single, _, undone = plan_builder.own_edits(self.engine, self.plan_id)
        with self.engine.connect() as conn:
            asked = chat_approval.asked_sessions(conn, self.plan_id)
        methods = workout_method.versions(self.engine)
        return {
            r["id"]
            for r in self.rows
            if is_agreed(r["version"], "session", r["id"])
            or r["id"] in asked
            or (r["version"] in undone and r["id"] in single)
            or _is_moment(r)
            or plan_builder._hand_made(self.engine, r, methods)  # pyright: ignore[reportPrivateUsage]
        }

    def _open(self, s: dict[str, Any]) -> bool:
        """Whether a session of the running week can still be made another one: it is after
        today, and nothing holds it."""
        later = pt.DAYS.index(s["day"]) > self.today.weekday()
        return later and s.get(ROW) not in self._stays

    def _lighter_week(
        self, week: list[dict[str, Any]], fits: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        """Per sport the sessions for the days after today, when those that are stored are more
        than follows on the weeks before (``fits``: this week as it follows on them); a sport
        that fits is left out and stays as it is stored. What was done already, and what
        stays, takes the place of the session most like it; when that leaves one of a day that
        is gone, it goes to a day still to come, easy. Never more sessions, longer ones or more
        hard work than was stored."""
        found: dict[str, list[dict[str, Any]]] = {}
        heavy: set[str] = set()
        rules = {**self.kb["rules"], **self.kb["goals"][self.asked.goal].get("rules", {})}
        for sport in self.asked.sports:
            mine = [s for s in week if s["sport"] == sport]
            open_, held = [s for s in mine if self._open(s)], [s for s in mine if not self._open(s)]
            pool = self._pool(sport, fits)
            work = sum(s["did"]["work"] for s in pool) - sum(s["did"]["work"] for s in held)
            work = max(min(work, sum(s["did"]["work"] for s in open_)), 0.0)
            self._take_all(pool, held, len(open_))
            pool = [s for s in pool if s["role"] != template_events.FIXED]
            pool = self._on_open_days(pool, open_)
            hard = [
                pt.DAYS.index(s["day"])
                for s in held
                if pt._demanding(rules, s["did"], sport)  # pyright: ignore[reportPrivateUsage]
            ]
            pool.sort(key=lambda s: s["rank"])
            new = self._no_longer(pool[: len(open_)], open_)
            new = self._calmer(new, work, hard)
            found[sport] = new
            was, now = (
                sorted((s["did"]["minutes"] for s in x), reverse=True) for x in (open_, new)
            )
            less = len(now) < len(was) or any(b < a - 1e-6 for a, b in zip(was, now, strict=True))
            asked = sum(s["did"]["work"] for s in open_)
            if less or sum(s["did"]["work"] for s in new) < asked - 1e-6:
                heavy.add(sport)
        # A long ride and the run after it are one whole: both are made again, or neither.
        both = [*week, *(s for sessions in found.values() for s in sessions)]
        if heavy & {"ride", "run"} and any(s["role"] == tt.BRICK for s in both):
            heavy |= {"ride", "run"}
        return {sport: found[sport] for sport in self.asked.sports if sport in heavy}

    def _without(self, asked: _Asked, code: str, there: Any) -> bool:
        """Whether the athlete leaves this out of the plan, and it is there to leave out."""
        if code not in asked.left or not there:
            return False
        self.gone.append(code)
        return True

    def _as_planned(self, sport: str, s: dict[str, Any]) -> dict[str, Any]:
        """A session of the template as one that is still to be done, with what it holds: read
        from its steps, also when it was another session before."""
        s = {k: v for k, v in s.items() if k not in ("did", "planned")}
        held = pt._session(self.plain[sport], s, self.css)  # pyright: ignore[reportPrivateUsage]
        return {**s, "sport": sport, "did": held, "planned": held}

    def _pool(self, sport: str, fits: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The sessions of ``sport`` in a week of the template, with what each holds."""
        mine = [s for s in fits if s["role"] != pt.STRENGTH and s.get("sport", sport) == sport]
        # A moment of the athlete's own has no workout to read: it comes with what it holds.
        return [
            s if s["role"] == template_events.FIXED else self._as_planned(sport, s) for s in mine
        ]

    def _take_all(
        self, pool: list[dict[str, Any]], gone: list[dict[str, Any]], to_come: int
    ) -> None:
        """Takes the places of ``gone`` out of ``pool``: first of what was done or stays, then
        of what was skipped, as long as the ``to_come`` sessions after them keep a place each.
        The stored week can have more sessions than this one, so a skipped one is not always a
        session of this week."""
        for s in sorted(gone, key=lambda s: not s["did"]["minutes"]):
            if s["did"]["minutes"] or len(pool) > to_come:
                self._take(pool, s)

    def _on_open_days(
        self, pool: list[dict[str, Any]], open_: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """``pool`` on the days still to come. A session of a day that is gone takes the day of a
        stored session that has none, as an easy one: its hard work had its room elsewhere."""
        out = [s for s in pool if self._open(s)]
        days = [s["day"] for s in open_ if s["day"] not in {x["day"] for x in out}]
        late = sorted((s for s in pool if not self._open(s)), key=lambda s: s["rank"])
        for s, day in zip(late, days, strict=False):
            out.append(self._calm({**s, "day": day}))
        return out

    @staticmethod
    def _take(pool: list[dict[str, Any]], s: dict[str, Any]) -> None:
        """Takes the session out of ``pool`` whose place the stored one ``s`` has: of the same
        kind, else on the same day, else about as long. One that was not done takes only its
        own place: a week with fewer sessions than the stored one keeps its long one."""
        was = s["planned"]["minutes"]

        def unlike(x: dict[str, Any]) -> tuple[Any, ...]:
            other = (x["rank"], x["role"]) != (s["rank"], s["role"])
            return other, x["day"] != s["day"], abs(x["did"]["minutes"] - was)

        if not pool or not was:
            return
        like = min(pool, key=unlike)
        if s["did"]["minutes"] or not all(unlike(like)[:2]):
            pool.remove(like)

    def _no_longer(
        self, new: list[dict[str, Any]], was: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """``new`` with none longer than the stored session of its place, by length."""
        to = self.kb["rules"]["round_minutes"]
        lengths = sorted((s["did"]["minutes"] for s in was), reverse=True)
        out = []
        by_length = sorted(new, key=lambda s: -s["did"]["minutes"])
        for s, most in zip(by_length, lengths, strict=False):
            if s["did"]["minutes"] > most + 1e-6 and set(s["params"]) == {"minutes"}:
                minutes = int((most + 1e-6) / to) * to
                s = self._as_planned(s["sport"], {**s, "params": {"minutes": minutes}})
            out.append(s)
        return out

    def _calmer(
        self, new: list[dict[str, Any]], work: float, hard: list[int]
    ) -> list[dict[str, Any]]:
        """``new`` with easy sessions in the place of hard ones until it holds no more than
        ``work`` hard minutes, and none without room after a hard day that was done."""
        room, out = self.kb["rules"]["hours_between"], list(new)

        def close(s: dict[str, Any]) -> bool:
            return any(24 * (pt.DAYS.index(s["day"]) - day) < room for day in hard)

        while paced := [s for s in out if s["did"]["work"]]:
            near = [s for s in paced if s["role"] != "long" and close(s)]
            if not near and sum(s["did"]["work"] for s in paced) <= work + 1e-6:
                break
            s = max(near or paced, key=lambda s: (s["role"] != "long", s["did"]["work"]))
            out[out.index(s)] = self._calm(s)
        return out

    def _calm(self, s: dict[str, Any]) -> dict[str, Any]:
        """The session without hard work, as long as it was."""
        sport, to = s["sport"], self.kb["rules"]["round_minutes"]
        params = {"minutes": max(int((s["did"]["minutes"] + 1e-6) / to), 1) * to}
        role = s["role"] if s["role"] in ("long", tt.BRICK) else "easy"
        if s["template"] == tt.RACE_RIDE:
            ident = tt.PLAIN_RIDE
        elif s["template"] == tt.RACE_RUN:
            ident = tt.PLAIN_RUN
        elif sport == "swim" and self.asked.three:
            drills, sets = self.kb["goals"][self.asked.goal]["technique_steps"][0]
            ident, role, params = tt.EASY[sport], "easy", {"drills": drills, "sets": sets}
        else:
            ident = CALM[sport][role != "long"]
        return self._as_planned(sport, {**s, "role": role, "template": ident, "params": params})

    def _running(self, found: dict[str, Any], behind: int) -> dict[str, Any] | None:
        """The week that is running as the builder stores a week, when its days still to come
        are made lighter: those sessions, the stored ones that stay (``keep``), and the hours
        of all of them. None when it stays as it is stored."""
        from vibesynergy.query import limits, plan_week_hours
        from vibesynergy.query.plan import family

        if not self.anew:
            return None
        n = behind - 1
        monday, week = self.first + timedelta(days=7 * n), found["weeks"][n]
        new = [self._session(monday, s) for sessions in self.anew.values() for s in sessions]
        new, _counted, _cut = limits.apply_week(
            new, self.limits, self.base, Methods(self.engine, self.kb)
        )
        new.sort(key=lambda s: (s["date"], s["role"] == "brick"))
        rows = [r for r in self.rows if monday <= r["date"] < monday + timedelta(days=7)]
        gone = {
            r["id"]
            for r in rows
            if family(r["sport"]) in self.anew
            and r["date"] > self.today
            and r["id"] not in self._stays
        }
        kept = [
            {"sport": _kind(r), "minutes": (r["duration_s"] or 0) / 60, **_fixed(r)}
            for r in rows
            if r["id"] not in gone
        ]
        blocks = [
            _kind(r)
            for r in rows
            if ((r["workout"] or {}).get("template") or {}).get("block") and r["id"] not in gone
        ]
        every = [*kept, *new]
        covers = plan_week_hours.covers_of(self.asked.current)
        counted = sum(s["minutes"] for s in every if plan_week_hours.counts(s, (), covers, True))
        hours = round(counted / 60, 2)
        return {
            "start": monday.isoformat(),
            "phase": week["phase"],
            "kind": "load" if week["kind"] == "peak" else week["kind"],
            "hours": hours,
            "sports": plan_week_hours.per_sport(every, (*self.asked.sports, *blocks), covers),
            "sessions": new,
            "keep": sorted(r["id"] for r in rows if r["id"] not in gone),
            "own_lengths": True,
            "hours_detail": plan_week_hours.week_hours(hours, every, None, (), covers, True),
        }

    def _done(self, first: date, last: date) -> tuple[list[_Act], set[date]]:
        """What was done before today, in the order it was done, and the days of which
        anything at all is known: an activity of any kind, a daily value, or a day that was
        over when a source of activities was last read with success. That reading is counted
        a day short, for it is stored without the athlete's time zone. A recording that goes
        on over midnight where the one before it stopped counts on the day that one began."""
        from vibesynergy.query import own_load, training
        from vibesynergy.query.plan import family
        from vibesynergy.store.schema import activity_unified as a
        from vibesynergy.store.schema import daily_unified as d
        from vibesynergy.store.schema import dataset_state as state

        until = min(last, self.today - timedelta(days=1))
        second = training.second_records(self.engine, first, until)
        with self.engine.connect() as conn:
            acts = conn.execute(
                select(
                    a.c.local_date,
                    a.c.sport,
                    a.c.moving_s,
                    a.c.elapsed_s,
                    a.c.start_utc,
                    a.c.stream_key,
                    a.c.distance_m,
                )
                .where(a.c.local_date.between(first, until), a.c.group_id.not_in(second))
                .order_by(a.c.start_utc, a.c.group_id)
            ).all()
            days = {
                r[0] for r in conn.execute(select(d.c.date).where(d.c.date.between(first, until)))
            }
            read = conn.execute(
                select(func.max(state.c.last_success_at)).where(state.c.dataset == ACTIVITIES)
            ).scalar()
        if read is not None:
            over = min(read.date() - timedelta(days=2), until)
            days |= {first + timedelta(days=n) for n in range((over - first).days + 1)}
        out = []
        for day, sport, moving, elapsed, start, stream, distance in acts:
            days.add(day)
            if str(sport or "").lower() in own_load.PARENT_SPORTS:
                continue
            found = family(sport)
            if found in self.asked.sports:
                minutes, began = float(moving or elapsed or 0) / 60, start.timestamp()
                end = began + float(max(moving or 0, elapsed or 0))
                metres = float(distance or 0) if found == "swim" else 0.0
                # A swim is asked in metres: who is faster than the plan counts on did no less.
                minutes = max(minutes, pt.swim_minutes(self.kb, metres, self.css))
                out.append(_Act(day, minutes, found, began, stream, end, metres))
        ended: dict[str, _Act] = {}  # per sport the recording before this one
        for n, act in enumerate(out):  # in the order they began
            before = ended.get(act.sport)
            if before and act.day > before.day and 0 <= act.start - before.end <= FOLLOWS_S:
                # It goes on over midnight where the one before stopped: the same training,
                # on the day it began.
                out[n] = act = act._replace(day=before.day)
            ended[act.sport] = act
        return sorted(out, key=lambda x: (x.day, x.start)), days

    def _held(
        self, sport: str, rows: list[dict[str, Any]], acts: list[_Act], known: date | None
    ) -> list[dict[str, Any]]:
        """The sessions of one sport in one week with what each held, and what it held as
        ``planned``. What was done is matched with all of them at once (``template_match``);
        one that was done stands on the day and the time (``at``) it was done. ``known``: the
        last day of which anything is known; a session after it counts as planned. One that
        is behind and was not done at all is handed over as missed: its week asked it."""
        out, past, found = [], [], set()
        for row in rows:
            session, planned = self._planned(sport, row)
            if known is None or row["date"] > known or row["date"] >= self.today:
                out.append({**session, "did": planned, "planned": planned})
            else:
                matters = session["role"] != "easy"
                plan = tm.Planned(row["date"], planned["minutes"], planned["work"], matters)
                past.append((session, planned, plan))
        # Without hard work in the plan of this week nothing has to be told apart by it.
        read = any(plan.work for _, _, plan in past)
        seen = [
            [self._hard(s, act) if read else tm.Hard(unknown=act.minutes) for act in acts]
            for s, _, _ in past
        ]
        days = [(act.day, act.minutes, act.start, act.end) for act in acts]
        plans = [x[2] for x in past]
        for n, parts in tm.match(plans, days, lambda n, i: seen[n][i], FOLLOWS_S):
            mine = [acts[i] for i in parts]
            minutes = sum(act.minutes for act in mine)
            # A short part apart from the rest does not say when it was: the longest does.
            at = max(mine, key=lambda act: act.minutes)
            when = {"day": pt.DAYS[at.day.weekday()], "at": at.start}
            if n is None:  # done besides the plan
                if sport == "swim" and all(act.metres for act in mine):
                    swum = sum(act.metres for act in mine)
                    minutes = pt.swim_minutes(self.kb, swum, self.css)
                extra = {"sport": sport, "role": "easy", "rank": 9, "template": "", "params": {}}
                did, planned = self._besides(extra, mine, self._easy(minutes)), self._easy(0)
                out.append({**extra, **when, "did": did, "planned": planned})
                continue
            session, planned, _ = past[n]
            found.add(n)
            hard = sum((seen[n][i] for i in parts), tm.Hard())
            if sport == "swim":
                minutes = self._swum(session, planned["minutes"], minutes, mine)
            did = self._really(_share(planned, minutes), planned["work"], hard)
            did = self._besides(session, mine, did)
            out.append({**session, **when, "did": did, "planned": planned})
        for n, (session, planned, _) in enumerate(past):
            if n not in found:
                nothing = dict.fromkeys(planned, 0.0)
                out.append({**session, "did": nothing, "planned": planned, pt.MISSED: True})
        return out

    def _swum(
        self, session: dict[str, Any], asked: float, minutes: float, acts: list[_Act]
    ) -> float:
        """The ``minutes`` of a swim session that were done, by its metres: all of them is all
        of it and half of them is half, however long that took. A watch can miss metres of a
        drill, so a technique session that took its time has a small margin (``drills_missed``)."""
        try:
            steps = pt.build(self.plain["swim"], session["template"], session["params"], self.css)
        except (ValueError, KeyError, TypeError, LookupError):
            return minutes
        metres, swum = workout_model.total_metres(steps), sum(act.metres for act in acts)
        if not metres or not all(act.metres for act in acts):
            return minutes
        done = asked * swum / metres
        if session["template"] == pt.PLAIN["swim"].easy and done < asked:
            missed = float(self.kb["swim_time"]["drills_missed"])
            done = max(done, min(done / (1 - missed), minutes, asked))
        return done

    def _besides(
        self, session: dict[str, Any], acts: list[_Act], did: dict[str, float]
    ) -> dict[str, float]:
        """``did`` with the hard minutes its recordings show above the work that counts
        (``plan_templates.SHOWN``): in an easy session, or done besides the plan. They are no
        work of the plan, and their day is a hard one all the same."""
        shown = sum(self._hard(session, act).shown for act in acts) - did["work"]
        return {**did, pt.SHOWN: shown} if shown > 1e-6 else did

    def _really(self, did: dict[str, float], asked: float, hard: tm.Hard) -> dict[str, float]:
        """``did`` with no more hard work than there can have been, and with no less than was
        shown of what was ``asked``: a shorter warm-up takes nothing off the blocks."""
        return self._worked(did, max(min(did["work"], hard.most), min(hard.shown, asked)))

    def _hard(self, session: dict[str, Any], act: _Act) -> tm.Hard:
        """The minutes above easy, as ``session`` means it, that the recording shows. Only heart
        rate, or power on the bike, can say that hard work was not done; running speed can only
        add to that, for a hill or the wind makes it low. What none of those recorded, and
        everything when there is no such recording or no threshold, is not known: that is not
        the same as not done."""
        bounds = {}
        for measure, (column, metric) in RECORDED.get(act.sport, {}).items():
            if threshold := self._timeline.value(act.sport, metric, act.day):
                bound = self._hard_from(session, measure) / 100
                bounds[column] = bound * (1000 / threshold if measure == "pace" else threshold)
        if not bounds or not act.stream:
            return tm.Hard(unknown=act.minutes)
        found = _above(self.parquet, act.stream, tuple(bounds.items()))
        if found is None:
            return tm.Hard(unknown=act.minutes)
        above, recorded = found
        # Heart rate lags: of a short block it shows only the later part.
        lags = {"hr": self.kb["rules"]["heart_rate_shows"]}
        shown = min(max(above.values()), act.minutes)
        if recorded is None:  # only the speed was: it says what was hard, not what was easy
            return tm.Hard(shown, shown, act.minutes - shown)
        likely = min(max(v / lags.get(k, 1.0) for k, v in above.items()), act.minutes)
        return tm.Hard(shown, likely, max(act.minutes - recorded, 0.0))

    @cached_property
    def _timeline(self) -> Any:
        from vibesynergy.query import training

        return training.threshold_timeline(self.engine)

    def _hard_from(self, session: dict[str, Any], measure: str) -> float:
        """From this share of the threshold on it is hard: between the top of easy and the
        least the hard steps of this session ask, so the top of easy is still easy. A race
        pace that lies within easy, as that of a long race, counts from its own least on."""
        race = self.kb["goals"][self.asked.goal]["race"]
        known = (session["sport"], session["template"], str(session["params"]), measure)
        if known in self._bounds:
            return self._bounds[known]
        table = pt.targets(self.kb, session["sport"], measure, race, self.shift)
        try:
            built = pt.build(
                self.plain[session["sport"]], session["template"], session["params"], self.css
            )
            names = {step.get(EFFORT) for step, _, _ in pt._pieces(built)}  # pyright: ignore[reportPrivateUsage]
        except (ValueError, KeyError, TypeError, LookupError):
            names = set()  # not a workout of the template

        def lows(names: Any) -> list[float]:
            hard = [n for n in names if n and pt.effort(self.kb, n, race)["above_easy"]]
            return [table[n]["target"]["low"] for n in hard if "target" in table.get(n, {})]

        top = table["easy"]["target"]["high"]
        others = lows(n for n in table if n != "race")
        if any(n and pt.effort(self.kb, n, race)["above_easy"] for n in names):
            # Fast work has no heart rate of its own: it is above all that have one.
            low = min(lows(names) or [max(others, default=top)])
        else:  # an easy session: what is hard elsewhere is hard in it
            low = min(others, default=top)
        found = top + (low - top) * self.kb["rules"]["hard_from"] if low > top else low
        self._bounds[known] = found
        return found

    def _worked(self, did: dict[str, float], work: float) -> dict[str, float]:
        """``did`` with ``work`` minutes above easy; the rest of them were easy."""
        if not did["work"] or abs(did["work"] - work) <= 1e-6:
            return did
        share, easy = work / did["work"], self._easy(did["minutes"])
        kept = {k: did[k] * share for k in ("work", "threshold", "race", "above", "pace")}
        return {**did, **kept, "load": easy["load"] + (did["load"] - easy["load"]) * share}

    def _planned(self, sport: str, row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, float]]:
        """A stored session as the template names it, and what it holds as planned."""
        stamp = (row.get("workout") or {}).get("template")
        stamp = stamp if isinstance(stamp, dict) else {}
        found = stamp.get(MEASURED)
        made: dict[str, Any] = found if isinstance(found, dict) else {}
        session = {
            "day": pt.DAYS[row["date"].weekday()],
            "sport": sport,
            "role": str(made.get("role") or "easy"),
            "rank": int(made.get("rank") or 9),
            "template": str(stamp.get("id") or ""),
            "params": dict(stamp.get("params") or {}),
            ROW: row["id"],
        }
        try:
            if not made:
                raise ValueError("not a workout of the template")
            planned = pt._session(  # pyright: ignore[reportPrivateUsage]
                self.plain[sport], session, self.css
            )
        except (ValueError, KeyError, TypeError, LookupError):
            planned = self._easy(float(row.get("duration_s") or 0) / 60)
        return session, planned

    def _easy(self, minutes: float) -> dict[str, float]:
        """What easy training of so many minutes holds."""
        load = minutes / 60 * self.kb["efforts"]["easy"]["load"]
        rest = dict.fromkeys(
            ("work", "strides", "metres", "threshold", "race", "above", "pace"), 0.0
        )
        return {"minutes": minutes, "load": load, **rest}


def _order(s: dict[str, Any]) -> tuple[Any, ...]:
    """The order of a day: the training, a brick after its ride, then strength, then mobility
    and core."""
    place = {"strength": 1, "mobility": 2, "core": 3}.get(s["sport"], 0)
    return s["date"], place, s.get("role") == tt.BRICK


def _is_moment(row: dict[str, Any]) -> bool:
    """Whether a stored session is a fixed moment: the athlete's own, whatever the plan does."""
    stamp = (row.get("workout") or {}).get("template")
    return isinstance(stamp, dict) and stamp.get("id") == template_events.FIXED


def _kind(row: dict[str, Any]) -> str:
    """What a stored session is, as the hours of a week count it."""
    from vibesynergy.query.plan import family
    from vibesynergy.query.plan_builder import slot_head
    from vibesynergy.query.plan_week_hours import NON_COUNTING_SPORTS

    slot = slot_head(row["slot"])
    return slot if slot in NON_COUNTING_SPORTS else family(row["sport"]) or "strength"


def _fixed(row: dict[str, Any]) -> dict[str, Any]:
    """Whether a stored session is a fixed moment, and then whether it counts, by the type it
    is stored with: as the check of the stored week reads it."""
    stamp = (row["workout"] or {}).get("template") or {}
    if stamp.get("id") != "fixed":
        return {}
    return {"fixed": True, "counts": stamp.get("counts"), "sport": row["sport"] or ""}


def counted(row: dict[str, Any]) -> dict[str, Any]:
    """A stored session as ``plan_week_hours.counts`` reads one."""
    return {"sport": _kind(row), **_fixed(row)}


def _above(
    parquet: Path, key: str, bounds: tuple[tuple[str, float], ...]
) -> tuple[dict[str, float], float | None] | None:
    """Per column of a recording the minutes above its bound, and how many minutes the heart
    rate or the power recorded (None: neither did). None when there is nothing to go by."""
    from vibesynergy.store.parquet import ParquetStore

    stamp = ParquetStore(parquet).stream_stamp(key)
    return _read_above(parquet, key, stamp, bounds) if stamp else None


@lru_cache(maxsize=4096)  # a season asks this of every training, and again for every preview
def _read_above(
    parquet: Path, key: str, stamp: str, bounds: tuple[tuple[str, float], ...]
) -> tuple[dict[str, float], float | None] | None:
    spans, values = _stream(parquet, key, stamp)
    above, recorded = {}, None
    for column, bound in bounds:
        found = values.get(column, ())
        if any(v is not None for v in found):
            seconds = zip(found, spans, strict=True)
            above[column] = sum(d for v, d in seconds if v and v > bound) / 60
    judged = [values[column] for column in above if column != "speed"]
    if judged:
        at = zip(spans, *judged, strict=True)
        recorded = sum(d for d, *here in at if any(v is not None for v in here)) / 60
    return (above, recorded) if above else None


@lru_cache(maxsize=16)  # the sessions of one week ask it one after the other
def _stream(
    parquet: Path, key: str, stamp: str
) -> tuple[list[float], dict[str, list[float | None]]]:
    """The seconds every sample of a recording holds for (``stream_spans``) and per column its
    values, None where nothing was recorded. No power is a value: that is coasting."""
    from vibesynergy.store.parquet import ParquetStore

    values: dict[str, list[float | None]] = {}
    try:
        table = ParquetStore(parquet).read_stream(key, ["t", "hr", "power", "speed"])
        times = [t.timestamp() for t in table.column("t").to_pylist()]
        spans = [min(max(b - a, 0.0), MAX_GAP_S) for a, b in pairwise(times)]
        for column in {"hr", "power", "speed"} & set(table.column_names):
            found = table.column(column).to_pylist()[: len(spans)]
            least = 0.0 if column == "power" else 1e-9
            values[column] = [
                v if v is not None and math.isfinite(v) and v >= least else None for v in found
            ]
    except Exception:  # not readable: nothing is known
        return [], {}
    if "power" in values:
        values["power"] = tm.smoothed(values["power"], spans)
    return spans, values


def _share(planned: dict[str, float], minutes: float) -> dict[str, float]:
    """What a session held when ``minutes`` of it were done: the same share of everything."""
    share = minutes / planned["minutes"] if planned.get("minutes") else 0.0
    return {key: value * share for key, value in planned.items()}
