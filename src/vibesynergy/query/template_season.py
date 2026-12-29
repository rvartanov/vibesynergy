"""A plan from a plan template, in the shape the plan builder stores
(docs/design/plan-templates.md, "A plan from a template").

:func:`answer` reads the builder's settings and gives the season as ``plan_builder._season``
does, made from a template, or the reasons (codes) why no template fits; then the week
calculation of before builds it. It is only asked behind a switch that is off: the environment
variable ``VIBESYNERGY_PLAN_TEMPLATES=1`` and the builder setting ``builder = "template"``.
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
import os
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import plan_templates as pt
from vibesynergy.query import triathlon_templates as tt
from vibesynergy.query.workout_method import Method

log = logging.getLogger(__name__)

ENV = "VIBESYNERGY_PLAN_TEMPLATES"
SETTING = "builder"  # the builder setting: the plan's own choice
TEMPLATE = "template"
WEEKS = "weeks"  # the week calculation of before
BUILDERS = (TEMPLATE,)
MEASURED = "measured"  # in a stamp and in a built session: how its workout was made
RECORD = "builder"  # in a season and in the cause of the revision that stored it

# Why no template fits, as codes.
NOT_CHOSEN = "not_chosen"
NO_RACE = "no_race"
TOO_CLOSE = "too_close"
TOO_FAR = "too_far"
GOAL = "goal"
METHOD = "method"
SPORT_METHODS = "sport_methods"
ROAD_TYPE = "road_type"
RACE_BETWEEN = "race_between"
RACE_AFTER = "race_after"
FIXED_MOMENTS = "fixed_moments"
EVENTS = "events"
RACE_BLOCKS = "race_blocks"
AGREEMENTS = "agreements"
MOBILITY = "mobility"
CORE = "core"
EQUIPMENT = "equipment"
RHYTHM = "rhythm"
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
    RACE_AFTER,
    FIXED_MOMENTS,
    EVENTS,
    RACE_BLOCKS,
    AGREEMENTS,
    MOBILITY,
    CORE,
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
# The template's roles as the builder names them.
ROLES = {"key": "key1", "css": "key1", "easy": "easy", "strides": "easy"}
# The measure of a sport needs one of these thresholds (``plan_templates.THRESHOLD``).
THRESHOLD_SPORT = {"run": "run", "ride": "bike", "swim": "swim"}
STAYS = (
    "This plan was made from a plan template, and a template cannot hold what changed. "
    "The plan stays as it is."
)


def enabled() -> bool:
    """The switch: off unless the environment says otherwise."""
    return os.environ.get(ENV, "").strip() == "1"


def setting(value: Any) -> str:
    """The builder setting, checked."""
    if value not in BUILDERS:
        raise ValueError(f"plan_builder.{SETTING}: one of {', '.join(BUILDERS)}")
    return str(value)


# --- the method for a stamp -------------------------------------------------------------------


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
    from vibesynergy.query import plan_revision
    from vibesynergy.store.schema import plan_revision as table

    if not plan_id:
        return None
    with engine.connect() as conn:
        rows = conn.execute(
            select(table.c.cause)
            .where(table.c.plan_id == plan_id, table.c.status == plan_revision.APPLIED)
            .order_by(table.c.id.desc())
        )
        for (cause,) in rows:
            found = (cause or {}).get(RECORD)
            if isinstance(found, dict):
                return found
    return None


def remember(engine: Engine, revision_id: int, record: dict[str, Any]) -> None:
    """Keep ``record`` with a revision that a build was added to."""
    from sqlalchemy import update

    from vibesynergy.store.schema import plan_revision as table

    with engine.begin() as conn:
        cause = conn.execute(select(table.c.cause).where(table.c.id == int(revision_id))).scalar()
        conn.execute(
            update(table)
            .where(table.c.id == int(revision_id))
            .values(cause={**(cause or {}), RECORD: record})
        )


# --- the answer -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    """A season from a template, or why none fits. ``record``: what the revision keeps when
    the week calculation builds the plan instead."""

    season: dict[str, Any] | None = None
    reasons: tuple[str, ...] = ()
    record: dict[str, Any] | None = None


@dataclass
class _Asked:
    """What the settings ask, read once."""

    current: dict[str, Any]
    chosen: set[str]
    race: date
    start: date  # the first Monday that is built
    goal: str
    method: str
    key: str
    upcoming: list[dict[str, Any]]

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


@dataclass(frozen=True)
class _No:
    """No template to ask for: why, and the plan it is about when that is known."""

    reason: str
    key: str | None = None
    start: date | None = None


def _goal(kb: dict[str, Any], current: dict[str, Any]) -> str | None:
    """The template's goal for the plan's sport and distance."""
    for name, g in kb["goals"].items():
        if g["sport"] == current.get("sport") and g["race"] == current.get("distance"):
            return str(name)
    return None


def _unfit(engine: Engine, kb: dict[str, Any], asked: _Asked) -> list[str]:
    """What the first version cannot place properly, so no template is used."""
    from vibesynergy.query import plan_builder
    from vibesynergy.query import races as own_races

    current, out = asked.current, []
    if current.get("type") not in (None, "road"):
        out.append(ROAD_TYPE)
    if current.get("sport_methods"):
        out.append(SPORT_METHODS)
    if current.get("race_blocks") or current.get("block_sports"):
        out.append(RACE_BLOCKS)
    others = [r for r in asked.upcoming if r["date"] != asked.race]
    if any(r["date"] < asked.race for r in others) or len(asked.upcoming) - len(others) > 1:
        out.append(RACE_BETWEEN)
    if any(r["date"] > asked.race for r in others):
        out.append(RACE_AFTER)
    end = asked.last + timedelta(days=6)
    if any(
        asked.start <= date.fromisoformat(str(m["date"])[:10]) <= end for m in _moments(current)
    ):
        out.append(FIXED_MOMENTS)
    if own_races.event_rows(engine, asked.start, end):
        out.append(EVENTS)
    agreed = current.get("agreements") or {}
    if agreed.get("swaps") or agreed.get("vary"):
        out.append(AGREEMENTS)
    for name, code in (("mobility", MOBILITY), ("core", CORE)):
        if (current.get(name) or {}).get("on"):
            out.append(code)
    kit = current.get("equipment") or {}
    if any(kit.get(k) for k in ("off", "away", "pool_m")):
        out.append(EQUIPMENT)
    g = kb["goals"][asked.goal]
    if "rhythm" in asked.chosen and current.get("rhythm") != _rhythm(kb, asked.method):
        out.append(RHYTHM)
    if "taper_weeks" in asked.chosen and current.get("taper_weeks") != g["taper_weeks"]:
        out.append(TAPER)
    if current.get("recent") is False:
        out.append(RECENT)
    if current.get("calm_start"):
        out.append(CALM_START)
    if asked.weeks > plan_builder.MAX_PLAN_WEEKS:
        out.append(TOO_FAR)
    return out


def _moments(current: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in current.get("fixed") or [] if isinstance(m, dict) and m.get("date")]


def _rhythm(kb: dict[str, Any], method: str) -> str:
    """The method's own rhythm, as the builder setting names it."""
    return f"{int(kb['methods'][method]['recovery_every']) - 1}:1"


def _read(
    engine: Engine, data_dir: Any, today: date, kb: dict[str, Any], from_day: date | None
) -> _Asked | _No:
    """The settings, or why there is nothing to make a template for."""
    from vibesynergy.query import plan_builder
    from vibesynergy.query import races as own_races

    info = plan_builder.settings(engine, data_dir, today)
    current = info["settings"]
    if current.get(SETTING) != TEMPLATE:
        return _No(NOT_CHOSEN)
    if (current.get("goal") or {}).get("none"):
        return _No(NO_RACE)
    race = plan_builder._race_date(current, info["races"])  # pyright: ignore[reportPrivateUsage]
    if race is None or race <= today:
        return _No(NO_RACE)
    start = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    if from_day is not None:  # a replan from a later week: the weeks before it stay as stored
        start = max(start, from_day - timedelta(days=from_day.weekday()))
    goal, method = _goal(kb, current), str(current.get("method") or "")
    parts = (current.get("sport"), current.get("distance"), current.get("type"), method, race)
    key = ":".join(str(p) for p in parts)
    if goal is None or current.get("custom"):
        return _No(GOAL, key, start)
    if method not in kb["methods"]:
        return _No(METHOD, key, start)
    asked = _Asked(
        current=current,
        chosen=set(info["chosen"]),
        race=race,
        start=start,
        goal=goal,
        method=method,
        key=key,
        upcoming=[r for r in own_races.rows(engine, today, since=start) if r["date"] >= start],
    )
    return asked if asked.weeks >= 1 else _No(TOO_CLOSE, key, start)


def answer(engine: Engine, data_dir: Any, today: date, from_day: date | None = None) -> Answer:
    """The season from next Monday from a plan template, or why no template fits. A plan
    from a template that is under way is made from its own start with the weeks behind the
    athlete as they went; when that is not possible the plan stays (an ``InputError``)."""
    from vibesynergy.query import plan_builder, plan_model

    if not enabled():
        return Answer(reasons=(NOT_CHOSEN,))
    kb = pt.load(engine)
    asked = _read(engine, data_dir, today, kb, from_day)
    if isinstance(asked, _No) and (asked.key is None or asked.start is None):
        return Answer(reasons=(asked.reason,))
    key, start = str(asked.key), asked.start
    assert start is not None
    plan_id = plan_model.current_plan_id(engine)
    record = stored(engine, plan_id)
    running = (
        record is not None
        and record.get("key") == key
        and date.fromisoformat(str(record["first"])) < start
    )
    if running and record is not None and record.get("kind") != TEMPLATE:
        return Answer(reasons=(RUNNING_PLAN,))  # it keeps the builder that made it
    origin = record if running else None
    kept = {"kind": WEEKS, "key": key, "first": start.isoformat()}
    if isinstance(asked, _No):
        if origin is not None:
            raise plan_builder.InputError(STAYS)
        return Answer(reasons=(asked.reason,), record={**kept, "reasons": [asked.reason]})
    reasons = _unfit(engine, kb, asked)
    made = None if reasons else _Maker(engine, data_dir, today, kb, asked, origin, plan_id)
    if made is not None:
        reasons = made.make()
    if not reasons and made is not None:
        return Answer(season=made.season)
    log.info("no plan template for %s: %s", asked.key, ", ".join(reasons))
    if origin is not None:
        raise plan_builder.InputError(STAYS)
    return Answer(reasons=tuple(reasons), record={**kept, "reasons": list(reasons)})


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
    """The workouts the settings leave out: without tests, every test of the method."""
    if asked.current.get("tests", True):
        return frozenset()
    tests = kb["methods"][asked.method].get("tests")
    named = {t for row in tests.values() for t in row} if isinstance(tests, dict) else set()
    return frozenset({"run_test", *named})


def _long_day(current: dict[str, Any], key: str, own: str, days: tuple[str, ...]) -> str:
    """The day the athlete wishes for a long session: the method's own when it is one of
    them, else the last of them in the week."""
    from vibesynergy.query import plan_preferences

    wished = [pt.DAYS[d] for d in plan_preferences.stored(current).get(key) or []]
    wished = [d for d in wished if not days or d in days]
    return own if own in wished or not wished else wished[-1]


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
        from dataclasses import replace

        from vibesynergy.query import limits, plan_changes, standing_agreements, workout_method

        self.engine, self.today, self.kb, self.asked = engine, today, kb, asked
        self.origin, self.plan_id = origin, plan_id
        self.lang = plan_changes.plan_language(data_dir)
        # The method as the athlete can carry it out, as a later rebuild of a workout has it.
        own = standing_agreements.athlete(engine, workout_method.load(engine), data_dir)
        self.base: Method = replace(own, lang=self.lang)
        self.limits = limits.active_rows(engine)
        self.season: dict[str, Any] = {}
        self.first = date.fromisoformat(str(origin["first"])) if origin else asked.start
        self.total = (asked.last - self.first).days // 7 + 1
        known_now = _thresholds(engine)
        m = kb["methods"][asked.method]
        self.measures = dict((origin or {}).get("measures") or {}) or {
            sport: pt.choose(kb, asked.method, sport, known_now[sport]) for sport in asked.sports
        }
        self.shift = float((origin or {}).get("shift") or 0.0)
        self.css = known_now["swim"].get("css") if asked.three else None
        race = kb["goals"][asked.goal]["race"]
        self.methods = {
            sport: pt.measured(kb, self.base, sport, self.measures[sport], race, self.shift)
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
        week = m["week"]
        self.long_days = {
            "run": _long_day(current, "long_run_days", str(week.get("long") or ""), days),
            "ride": _long_day(current, "long_ride_days", "", days),
        }
        swim = [pt.DAYS[d] for d in self._prefs().get("swim_days") or []]
        self.swim_days = tuple(d for d in swim if d in days)

    def _prefs(self) -> dict[str, Any]:
        from vibesynergy.query import plan_preferences

        return plan_preferences.stored(self.asked.current)

    # --- the athlete ---

    def _start(self, sport: str) -> pt.Start:
        """Where the athlete is in ``sport``: as the plan's own start said, else from what
        they did; their days and limits as they are now."""
        was = ((self.origin or {}).get("sports") or {}).get(sport)
        chosen: dict[str, Any] = {
            "off": pt.days_off(self.limits, self.asked.race, self.total, sport),
            "long_day": self.long_days.get(sport, ""),
        }
        if sport == "swim" and self.swim_days:
            chosen["days"] = self.swim_days
        if not self.asked.three:
            chosen |= {
                "days": self.days,
                "never": self.never,
                "strength": self.strength,
                "race_day": self.race_day,
            }
        if was is not None:
            return pt.Start(
                longest=was.get("longest"),
                week=was.get("week"),
                quality=was.get("quality"),
                **chosen,
            )
        return pt.start_of(self.engine, self.today, sport, **chosen)

    def _athlete(self) -> Any:
        if not self.asked.three:
            return self._start(self.asked.sports[0])
        return tt.Athlete(
            sports={sport: self._start(sport) for sport in tt.SPORTS},
            days=self.days,
            never=self.never,
            strength=self.strength,
            race_day=self.race_day,
            css=self.css,
        )

    def _sizes(self, athlete: Any) -> list[str]:
        """The sizes to try, the biggest that fits the athlete's start first."""
        if self.origin is not None:
            return [str(self.origin["size"])]
        sizes = self.kb["goals"][self.asked.goal]["sizes"]
        module: Any = tt if self.asked.three else pt
        first = "week_from" if self.asked.three else "week_minutes"

        def least(name: str) -> float:
            found = sizes[name][first]
            return float(found[0] if isinstance(found, list) else found)

        order = sorted(sizes, key=least)
        fits = module.size_for(self.kb, self.asked.goal, athlete)
        return order[: order.index(fits) + 1][::-1]

    def _template(self, size: str, athlete: Any, done: pt.Past) -> dict[str, Any]:
        names = (self.asked.method, self.asked.goal, size)
        if self.asked.three:
            return tt.season(
                self.kb, self.base, *names, weeks=self.total, athlete=athlete, done=done
            )
        return pt.season(self.kb, self.base, *names, weeks=self.total, start=athlete, done=done)

    # --- the weeks ---

    def make(self) -> list[str]:
        """Fill ``season``, or say why not."""
        from vibesynergy.query import plan_builder

        module: Any = tt if self.asked.three else pt
        athlete = self._athlete()
        behind = (self.asked.start - self.first).days // 7
        done = self._behind(behind) if behind else []
        most = plan_builder.high_hours(self.asked.current) + plan_builder.HOURS_TOLERANCE
        why: list[str] = []
        for size in self._sizes(athlete):
            try:
                found = self._template(size, athlete, done)
            except pt.Unknown:
                return [METHOD]
            faults = module.faults(self.kb, self.base, found)
            if faults:
                log.info("the %s template has faults: %s", size, "; ".join(faults[:5]))
                why.append(FAULTS)
                continue
            outlook = module.outlook(self.kb, self.base, found)
            if outlook["state"] == "not_enough" and self.origin is None:
                why.append(NOT_ENOUGH)
                continue
            weeks, notes = self._weeks(found, behind)
            if self.origin is None and any(w["hours"] > most for w in weeks):
                why.append(HOURS)
                continue
            self._finish(found, size, athlete, weeks, notes, outlook)
            return []
        return list(dict.fromkeys(why))

    def _weeks(
        self, found: dict[str, Any], behind: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The weeks from the first Monday that is built, in the builder's shape."""
        from vibesynergy.query import limits, plan_builder, plan_week_hours

        covers = plan_week_hours.covers_of(self.asked.current)
        counts: dict[str, dict[str, int]] = {}
        out = []
        for n, week in enumerate(found["weeks"]):
            if n < behind:
                continue
            monday = self.first + timedelta(days=7 * n)
            sessions = [self._session(monday, s) for s in week["sessions"]]
            sessions = [s for s in sessions if date.fromisoformat(s["date"]) < self.asked.race]
            sessions, counted, _cut = limits.apply_week(
                sessions, self.limits, self.base, Methods(self.engine, self.kb)
            )
            for ident, numbers in counted.items():
                mine = counts.setdefault(ident, {"dropped": 0, "changed": 0})
                for key, value in numbers.items():
                    mine[key] = mine.get(key, 0) + value
            sessions.sort(key=lambda s: (s["date"], s["sport"] == "strength", s["role"] == "brick"))
            sports = {
                sport: round(sum(s["minutes"] for s in sessions if s["sport"] == sport) / 60, 2)
                for sport in self.asked.sports
            }
            counted_min = sum(
                s["minutes"] for s in sessions if plan_week_hours.counts(s, (), covers)
            )
            hours = round(counted_min / 60, 2)
            sunday = monday + timedelta(days=6)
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
                    "left_out": [],
                    "checks": [],
                    "races": [
                        {
                            "title": r["title"],
                            "date": r["date"].isoformat(),
                            "priority": r["priority"],
                        }
                        for r in self.asked.upcoming
                        if monday <= r["date"] <= sunday
                    ],
                    "race_load": [],
                    "race_hours": 0.0,
                    "hours_detail": plan_week_hours.week_hours(hours, sessions, None, (), covers),
                }
            )
        notes = [plan_builder.goal_note(self.asked.current, None, None)]
        return out, notes + limits.season_notes(self.limits, counts)

    def _session(self, monday: date, s: dict[str, Any]) -> dict[str, Any]:
        """One session of the template as the builder writes it."""
        from vibesynergy.query import plan_builder

        strength = s["role"] == pt.STRENGTH
        sport = "strength" if strength else s.get("sport") or self.asked.sports[0]
        method = self.base if strength else self.methods[sport]
        done = plan_builder._render(  # pyright: ignore[reportPrivateUsage]
            monday, pt.DAYS.index(s["day"]), sport, s["template"], s["params"], method
        )
        role = "key2" if s["role"] == "key" and s["rank"] == 4 else ROLES.get(s["role"], s["role"])
        out = {**done, "role": role}
        if not strength:
            out[MEASURED] = {
                "sport": sport,
                "measure": self.measures[sport],
                "race": self.kb["goals"][self.asked.goal]["race"],
                "shift": self.shift,
                "role": s["role"],
                "rank": s["rank"],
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
    ) -> None:
        from vibesynergy.query import brick_pairs, plan_builder, plan_goal, plan_week_hours

        asked, current = self.asked, self.asked.current
        starts = {s: athlete.start(s) if asked.three else athlete for s in asked.sports}
        record = (
            dict(self.origin)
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
                    sport: {"longest": x.longest, "week": x.week, "quality": x.quality}
                    for sport, x in starts.items()
                },
            }
        )
        wanted = self._asks()
        pair = self._pair()
        race = asked.race.isoformat()
        made = None
        if pair is not None:
            n, _why = brick_pairs.count({"race_date": race, "weeks": weeks}, pair)
            made = {"made": n, "asked": int(pair["count_min"])}
        self.season = {
            "race_date": race,
            "end_date": race,
            "hours_cap": {
                "max": plan_builder.high_hours(current),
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
            "blocks": [],
            "block_methods": {},
            "method": {
                "season_method": None,
                "workout_method": self.base.version,
                "plan_method": None,
                "template": {k: record[k] for k in ("method", "goal", "size")},
            },
            RECORD: record,
            "outlook": outlook,
            "kept": found["kept"],
        }

    # --- what the goal asks ---

    def _asks(self) -> dict[str, float]:
        """Per sport the minutes its longest session has to reach: where the template's own
        judgement turns from tight to not enough."""
        enough = self.kb["goals"][self.asked.goal]["enough"]
        share = float(self.kb["rules"]["tight_share"])
        if self.asked.three:
            return {sport: enough[sport] * share for sport in ("ride", "run")}
        return {self.asked.sports[0]: enough["long"] * share}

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
        is still to come, and a week of which nothing at all is known, count as planned:
        not known is not the same as not done."""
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
        did, seen = self._done(self.first, last)
        out = []
        for n in range(weeks):
            monday = self.first + timedelta(days=7 * n)
            days = [monday + timedelta(days=i) for i in range(7)]
            unknown = not any(d in seen for d in days)
            held: list[dict[str, Any]] = []
            for sport in self.asked.sports:
                mine = [r for r in rows if r["date"] in days and family(r["sport"]) == sport]
                acts = sorted((d, m) for d, s, m in did if d in days and s == sport)
                held += self._held(sport, mine, acts, unknown)
            held.sort(key=lambda s: (pt.DAYS.index(s["day"]), s["rank"]))
            out.append(held)
        return out

    def _done(self, first: date, last: date) -> tuple[list[tuple[date, str, float]], set[date]]:
        """(day, sport, minutes) of what was done before today, and the days of which
        anything at all is known: an activity of any kind or a daily value."""
        from vibesynergy.query import own_load
        from vibesynergy.query.plan import family
        from vibesynergy.store.schema import activity_unified as a
        from vibesynergy.store.schema import daily_unified as d

        until = min(last, self.today - timedelta(days=1))
        with self.engine.connect() as conn:
            acts = conn.execute(
                select(a.c.local_date, a.c.sport, a.c.moving_s, a.c.elapsed_s).where(
                    a.c.local_date.between(first, until)
                )
            ).all()
            days = {
                r[0] for r in conn.execute(select(d.c.date).where(d.c.date.between(first, until)))
            }
        out = []
        for day, sport, moving, elapsed in acts:
            days.add(day)
            if str(sport or "").lower() in own_load.PARENT_SPORTS:
                continue
            found = family(sport)
            if found in self.asked.sports:
                out.append((day, found, float(moving or elapsed or 0) / 60))
        return out, days

    def _held(
        self,
        sport: str,
        rows: list[dict[str, Any]],
        acts: list[tuple[date, float]],
        unknown: bool,
    ) -> list[dict[str, Any]]:
        """The sessions of one sport in one week with what each held."""
        out, left = [], list(acts)
        waiting = []
        for row in rows:
            session, planned = self._planned(sport, row)
            if unknown or row["date"] >= self.today:
                out.append({**session, "did": planned})
                continue
            same = next((x for x in left if x[0] == row["date"]), None)
            if same is None:
                waiting.append((row, session, planned))
                continue
            left.remove(same)
            out.append({**session, "did": _share(planned, same[1])})
        for row, session, planned in waiting:  # done on another day of the week
            if not left:
                break
            near = min(left, key=lambda x: abs((x[0] - row["date"]).days))
            left.remove(near)
            out.append({**session, "did": _share(planned, near[1])})
        for day, minutes in left:  # done besides the plan
            extra = {"day": pt.DAYS[day.weekday()], "sport": sport, "role": "easy", "rank": 9}
            out.append({**extra, "template": "", "params": {}, "did": self._easy(minutes)})
        return out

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


def _share(planned: dict[str, float], minutes: float) -> dict[str, float]:
    """What a session held when ``minutes`` of it were done: the same share of everything."""
    share = minutes / planned["minutes"] if planned.get("minutes") else 0.0
    return {key: value * share for key, value in planned.items()}
