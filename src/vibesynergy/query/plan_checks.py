"""Plan checks on any plan (#382): the plan invariants as findings that inform.

The invariants in ``plan_invariants`` were written for the plan builder's own draft. Here
they run on a stored plan, whoever made it: the builder, the AI coach, an MCP app or the
athlete by hand, at any revision.

- ``stored`` turns the plan's rows (weeks and planned sessions) into the shape the
  invariants read. What a stored row does not keep (the training method's own phase of a
  week, a session's role and load) is derived only where the rows say it without doubt: a
  phase that is the only one of the method mapping to the stored phase, a template that
  fills exactly one role of the week, the load the workout method gives a template. What
  cannot be derived stays unknown and is named.
- ``findings`` runs every invariant that can run, and lists each one that cannot under
  ``not_checked`` with what it lacks. A finding has its invariant id, where it is (week,
  day, session), what was found in plain words in English and Dutch, the knowledge-base
  rule or the athlete's setting it rests on, and a severity that is information only:
  ``likely a problem`` or ``worth a look``.

Nothing here blocks, refuses or changes a plan: the AI coach weighs the findings with the
athlete and the context (maintainer's principle in #382: the app coaches, it does not police).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from vibesynergy import i18n
from vibesynergy.core.timeutil import user_today

LIKELY = "likely a problem"
WORTH = "worth a look"
SEVERITIES = (LIKELY, WORTH)
ENDURANCE = ("run", "ride", "swim")

# Invariants that never run on a stored plan, with why (English; the catalog has the Dutch).
NOT_FOR_STORED: dict[str, str] = {
    "kb.pattern_covers_sports": "about the knowledge base itself, not about a plan",
    "kb.evidence_grade": "about the knowledge base itself, not about a plan",
    "kb.unread_keys": "about the knowledge base itself, not about a plan",
    "kb.rule_missing": "about the knowledge base itself, not about a plan",
    "season.builds": "about the plan builder's run, not about a stored plan",
    "season.deterministic": "about the plan builder's run, not about a stored plan",
    "input.named": "about the plan builder's input, not about a stored plan",
    "revise.build_equals_apply": "about applying a builder draft, not about a stored plan",
    "revise.idempotent": "about applying a builder draft, not about a stored plan",
    "revise.local": "about applying a builder draft, not about a stored plan",
    "revise.revert_exact": "about applying a builder draft, not about a stored plan",
    "revise.local_setting": "about applying a builder draft, not about a stored plan",
    "revise.day_pattern": "about applying a builder draft, not about a stored plan",
    "revise.checks_run": "about applying a builder draft, not about a stored plan",
    "replan.runs": "about applying a builder draft, not about a stored plan",
    "replan.preview_dry": "about applying a builder draft, not about a stored plan",
    "replan.from_day": "about applying a builder draft, not about a stored plan",
    "replan.idempotent": "about applying a builder draft, not about a stored plan",
    "replan.revert_exact": "about applying a builder draft, not about a stored plan",
    "limit.reaches_sessions": "a limit is not part of a stored plan; the builder's draft shows it",
    "block.sized": "a stored session does not keep that it belongs to a race block",
    "sport.recent_floor": "a stored plan does not keep the recent average it was built from",
    "goal.tight_named": "about a new plan from a template; the plan itself says when it is tight",
}

# What a check needs of the plan as a whole; without it the check does not run.
NEEDS: dict[str, tuple[str, ...]] = {
    "season.phase_order": (),
    "season.phase_weeks": ("method", "method_phase"),
    "season.recovery": ("method", "method_phase"),
    "season.taper": ("method", "hours"),
    "season.ramp": (),
    "swim.continuous": (),
    "swim.css_set": (),
    "strength.dose": ("method", "method_phase"),
    "strength.stop": ("method",),
    "strength.after_key": ("method", "method_phase", "week_kind"),
    "long.race_practice": ("method", "method_phase", "week_kind"),
    "week.hours": (),
    "week.hours_fields": (),
    "week.hours_cap": ("hours",),
    "week.hours_agree": ("hours",),
    "week.note_matches": (),
    "week.complete": ("method", "method_phase", "week_kind"),
    "week.no_double": ("method", "method_phase", "week_kind"),
    "session.limits": ("method", "method_phase", "week_kind"),
    # The longest session of the season: its limits per standard phase are enough, and a week
    # that may be one of several of the method's phases has the roles those agree on.
    "long.reaches_distance": ("method", "week_kind"),
    "long.reaches_max": ("method", "week_kind"),
    "brick.grows": ("method", "method_phase", "week_kind"),
    "long.step": ("method", "method_phase", "week_kind"),
    "long.grow_start": ("method", "method_phase", "week_kind"),
    "hard.per_week": ("method", "method_phase", "week_kind"),
    "hard.spacing": ("method", "method_phase", "week_kind"),
    "hard.race_counts": ("method", "method_phase", "week_kind"),
    "hard.before_race": (),
    "test.not_with_long": (),
    "test.spacing": ("method", "method_phase"),
    "test.phases": ("method", "method_phase"),
    "test.near_race": (),
    "test.before_long": (),
    "test.near_simulation": (),
    "test.per_week": (),
    "test.retest_due": ("method", "method_phase"),
    "race.easy_days": (),
    "race.week_load": (),
    "week.race_load": ("hours",),
    "race.long_session": (),
    "race.recovery": (),
    "rhythm.after_race": (),
    "week.b_race_shape": (),
    "day.endurance_once": (),
    "rest.streak": (),
    "multisport.whole": (),
    "race_sim.matches_race": (),
    "day.one_hard": (),
    "pacing.consistent": (),
    "intensity.split": ("method", "method_phase"),
    "days.rest": ("settings",),
    "race.day_free": (),
    "fixed.honoured": (),
    "fixed.event_exists": (),
    "fixed.optional_empty": ("settings",),
    "prefs.honoured": ("settings",),
    "prefs.key_day": ("settings",),
    "workout.parses": (),
    "workout.step_length": (),
    "workout.structure": (),
    "workout.adds_up": (),
    "swim.zone_pace": (),
    "swim.text_pace": (),
    "workout.reps_sane": (),
    "workout.targets": (),
    "workout.intensity": (),
    "workout.watch": (),
    "workout.self_contained": (),
    "workout.texts": (),
    "workout.progression": (),
    "workout.variety": ("method",),
}

# What a check reads of each session; a session where it is unknown is passed over by that
# check (and named under ``not_checked``).
SESSION_NEEDS: dict[str, tuple[str, ...]] = {
    "role": (
        "week.complete",
        "week.no_double",
        "session.limits",
        "long.reaches_distance",
        "long.reaches_max",
        "brick.grows",
        "long.step",
        "long.grow_start",
        "test.not_with_long",
        "test.spacing",
        "test.phases",
        "test.near_race",
        "test.before_long",
        "test.near_simulation",
        "test.per_week",
        "test.retest_due",
        "race.easy_days",
        "race.week_load",
        "race.long_session",
        "race.recovery",
        "rhythm.after_race",
        "week.b_race_shape",
        "day.endurance_once",
        "multisport.whole",
        "day.one_hard",
        "prefs.honoured",
        "prefs.key_day",
        "workout.progression",
        "workout.variety",
        "strength.after_key",
        "long.race_practice",
    ),
    "load": (
        "hard.per_week",
        "hard.spacing",
        "hard.race_counts",
        "hard.before_race",
        "race.easy_days",
        "race.recovery",
        "week.b_race_shape",
        "day.endurance_once",
        "multisport.whole",
        "day.one_hard",
        "pacing.consistent",
        "intensity.split",
        "workout.structure",
        "workout.intensity",
    ),
    "template": ("workout.reps_sane", "workout.texts", "swim.css_set"),
}

# The plan-wide inputs, in plain words (English; the catalog has the Dutch).
TEMPLATE_TEXT = (
    "the plan was made from a plan template, which has rules of its own for its weeks and was "
    "held to them when it was made; this rule is about plans from the season method"
)
NEED_TEXT = {
    "settings": "the plan builder's settings (none are stored)",
    "method": "a training method that is complete in the knowledge base (the builder "
    "settings name none, or it is not complete)",
    "hours": "the weekly hours in the plan builder's settings",
    "method_phase": "the training method's own phase of each week: a stored week keeps only "
    "the general phase, and several of the method's phases share it",
    "week_kind": "the cycle kind of each week: the method has its own week kinds, which a "
    "stored week does not keep",
}
SESSION_TEXT = {
    "role": "the session's role in the week (key, long, easy, test, ...): it was written by "
    "hand, or its template does not say which role it has this week",
    "load": "the session's load (easy, moderate, hard): it was written by hand, not from a "
    "workout-method template",
    "template": "the workout-method template the session was made from",
}


# --- the adapter: a stored plan in the shape the invariants read ---------------------------


@dataclass(frozen=True)
class StoredCase:
    """What the invariants read of a case (``plan_audit.Case``), for a stored plan: the
    builder settings as stored and the races from the calendar."""

    id: str
    method: str | None
    sport: str
    distance: str
    hours: tuple[float, float]
    rhythm: str | None
    taper: int | None
    rest_days: tuple[int, ...]
    fixed: tuple[dict[str, Any], ...]
    chosen: dict[str, Any]
    season_races: tuple[dict[str, Any], ...]
    start: date
    race_date: date | None
    races: tuple[Any, ...] = ()
    expect: tuple[str, ...] = ()
    strength: bool = True  # the builder setting: the method places strength
    long_scale: dict[str, float] = field(default_factory=dict)  # a custom distance's band (#830)

    def settings(self) -> dict[str, Any]:
        return dict(self.chosen)


@dataclass
class StoredPlan:
    """A stored plan read for the invariants: ``season`` in the draft's shape, its case,
    the plan's SeasonPlan (None without a method), and what could not be derived."""

    plan_id: str
    season: dict[str, Any]
    case: StoredCase
    plan: Any
    missing: set[str] = field(default_factory=set)  # keys of NEED_TEXT
    unknown: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # SESSION_TEXT
    weeks_without_hours: list[int] = field(default_factory=list)
    weeks_without_kind: list[int] = field(default_factory=list)  # no phase or kind stored
    week_numbers: dict[str, int] = field(default_factory=dict)  # monday -> plan week n
    engine: Any = None
    races: list[dict[str, Any]] = field(default_factory=list)  # with ``proposed``
    # Mondays of the weeks that hold a session no longer planned (done, skipped, moved away):
    # the stored plan keeps only the planned ones, so a count over the week is short.
    closed_weeks: set[str] = field(default_factory=set)
    of_template: bool = False  # a plan template made it (``template_season``)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _goal_day(chosen: dict[str, Any], races: list[dict[str, Any]]) -> date | None:
    """The A race's day as the builder reads it: a new goal's date, or the goal race."""
    goal = chosen.get("goal") or {}
    if isinstance(goal.get("new"), dict) and goal["new"].get("date"):
        try:
            return date.fromisoformat(str(goal["new"]["date"])[:10])
        except ValueError:
            return None
    found = next((r for r in races if r.get("source_id") == goal.get("race")), None)
    return found["date"] if found else None


def _season_races(engine: Any, chosen: dict[str, Any], start: date, end: date, kb: dict):
    """The races in the plan's span with their priority (stored, or the one VS proposes, as
    the builder takes it; ``proposed`` marks the latter), and the A race's day."""
    from vibesynergy.query import race_blocks
    from vibesynergy.query import races as own_races

    found = own_races.rows(engine, start, since=start, until=end)
    goal_day = _goal_day(chosen, found)
    goal = (chosen.get("goal") or {}).get("race")
    out = []
    for r in found:
        priority = "A" if r["source_id"] == goal else r.get("priority")
        proposed = priority is None
        priority = priority or race_blocks.propose(kb, r, goal_day)
        if priority is None:
            continue
        out.append({**r, "priority": priority, "proposed": proposed})
    return out, goal_day


def _method_phases(plan: Any, phase: str | None) -> list[str]:
    """The method's own phases a stored week can be: those that map to the stored phase (or
    are it)."""
    if plan is None or not phase:
        return []
    found = [p["id"] for p in plan.phases if p.get("maps_to") == phase or p["id"] == phase]
    return list(dict.fromkeys(found))


def _method_phase(plan: Any, phase: str | None) -> str | None:
    """The method's own phase of a stored week: the only method phase that maps to the
    stored phase (or is it). None when there are several or none."""
    if plan is None or not phase:
        return None
    found = _method_phases(plan, phase)
    if len(found) == 1:
        return found[0]
    if not found and phase in ("recovery", "taper", "race"):
        return phase
    return None


def _agreed_roles(
    plan: Any,
    week: dict[str, Any],
    sport_choice: str,
    method: Any = None,
    strength: dict[str, Any] | None = None,
) -> None:
    """``_week_roles``, also for a week that can be one of several of the method's phases
    (base 1, 2 or 3 stored as base): a session gets the role that every one of them gives it,
    and none where they differ."""
    phases = _method_phases(plan, week.get("phase"))
    if week.get("method_phase") or len(phases) < 2:
        _week_roles(plan, week, sport_choice, method, strength)
        return
    start = [s.get("role") for s in week["sessions"]]
    found: list[list[str | None]] = []
    for phase in phases:
        for s, role in zip(week["sessions"], start, strict=True):
            s["role"] = role
        _week_roles(plan, {**week, "method_phase": phase}, sport_choice, method, strength)
        found.append([s.get("role") for s in week["sessions"]])
    for s, roles in zip(week["sessions"], zip(*found, strict=True), strict=True):
        s["role"] = roles[0] if len(set(roles)) == 1 else None


def _week_roles(
    plan: Any,
    week: dict[str, Any],
    sport_choice: str,
    method: Any = None,
    strength: dict[str, Any] | None = None,
) -> None:
    """Each session's role this week from its template (#382). The week's pattern says
    which roles it has and the method which template fills each. A template that fills one
    role gives it to all its sessions that week; key roles that share a template go by date
    (key1 first); a template that fills the long session and one easier role, with as many
    sessions as the pattern has rows for it, gives the long role to the one session that is
    longer than the others.
    Before an open-water race the builder swaps the long swim for the continuous one (#782):
    that swim (``method``: the workout method with its structure) has the role of the row it
    replaced. ``strength``: the season method's strength, for a method without its own.
    A race block's session (#254) is no pattern session: it has no role, as in the draft.
    Anything else stays unknown (None), as does every role of a week whose method phase or
    cycle kind is not known (the templates depend on them)."""
    from vibesynergy.query import plan_builder

    if plan is None or not week.get("method_phase") or plan.week_kinds:
        return
    keys = [week.get("week_kind"), week["method_phase"]]
    std = week["phase"]
    for sport in (*ENDURANCE, "strength"):
        mine = [
            s
            for s in week["sessions"]
            if s["sport"] == sport
            and not s.get("fixed")
            and not s.get("block")
            and not s.get("measured")  # a plan template gave it its role
            and s.get("template")
        ]
        if not mine:
            continue
        wanted: dict[str, list[str]] = {}
        if sport == "strength":
            templates, _days = plan.strength(week["method_phase"], std, strength)
            for template in templates:
                wanted.setdefault(template, []).append("strength")
        else:
            for _day, role, _share in plan_builder.pattern_rows(plan, sport, week) or []:
                template = plan.template(sport, keys, std, role)
                if template:
                    wanted.setdefault(template, []).append(role)
            swapped = _continuous(mine, method) if sport == "swim" else None
            if swapped and swapped not in wanted:
                rows = plan_builder.pattern_rows(plan, sport, week) or []
                wanted[swapped] = _swapped_role(rows)
            test = plan.tests(sport)
            if test is not None and isinstance(test.get("template"), str):
                wanted.setdefault(test["template"], []).append("test")
            if sport == "run" and plan.bricks(sport_choice) is not None:
                template = plan.template("run", keys, std, "brick")
                if template:
                    wanted.setdefault(template, []).append("brick")
        groups: dict[str, list[dict[str, Any]]] = {}
        for s in mine:
            groups.setdefault(s["template"], []).append(s)
        for template, sessions in groups.items():
            _assign(sessions, wanted.get(template) or [])


def _continuous(sessions: list[dict[str, Any]], method: Any) -> str | None:
    """The template of the week's continuous swim, if it has one."""
    if method is None:
        return None
    return next(
        (
            s["template"]
            for s in sessions
            if method.values(s["template"]).get("structure") == "swim_continuous"
        ),
        None,
    )


def _swapped_role(rows: list[Any]) -> list[str]:
    """The role of the swim row the continuous swim replaced (``_swap_continuous``): the long
    one, else the largest that is no key session."""
    from vibesynergy.query import plan_invariants

    if any(role == "long" for _, role, _ in rows):
        return ["long"]
    pool = [r for r in rows if r[1] not in plan_invariants.KEY_ROLES and r[2]]
    return [max(pool, key=lambda r: r[2])[1]] if pool else []


def _assign(sessions: list[dict[str, Any]], roles: list[str]) -> None:
    """The roles of one template's sessions in a week (see ``_week_roles``)."""
    from vibesynergy.query import plan_invariants

    distinct = set(roles)
    if len(distinct) == 1:
        if roles[0] in plan_invariants.SINGLE_ROLES and len(sessions) > len(roles):
            # A session eased to this template (a key session the hard days eased to its
            # easier one, #761) looks like the role's own: the longest ones keep the role,
            # the others stay unknown.
            sessions = sorted(sessions, key=lambda x: x["minutes"], reverse=True)[: len(roles)]
        for s in sessions:
            s["role"] = roles[0]
        return
    if distinct and distinct <= set(plan_invariants.KEY_ROLES):
        ordered = sorted(roles)
        for s, role in zip(sorted(sessions, key=lambda x: x["date"]), ordered, strict=False):
            s["role"] = role
        return
    others = distinct - {"long"}
    if (
        "long" in distinct
        and roles.count("long") == 1
        and len(others) == 1
        and len(sessions) == len(roles)
    ):
        by_length = sorted(sessions, key=lambda x: x["minutes"], reverse=True)
        if len(by_length) == 1 or by_length[0]["minutes"] > by_length[1]["minutes"]:
            by_length[0]["role"] = "long"
            for s in by_length[1:]:
                s["role"] = next(iter(others))


def _template_load(
    template: str, params: dict[str, Any], workout: Any, cache: dict, made: Any = None
) -> Any:
    """The template's workout with ``workout``, the method for its stamp; ``made``: how a
    plan template made it (``template_season``), part of what tells two workouts apart."""
    from vibesynergy.query import workout_library

    how = tuple(sorted((k, str(v)) for k, v in made.items())) if isinstance(made, dict) else ()
    key = (template, tuple(sorted((params or {}).items())), how)
    if key not in cache:
        try:
            cache[key] = workout_library.render(template, "nl", workout, **(params or {}))
        except (TypeError, ValueError):
            try:
                cache[key] = workout_library.render(template, "nl", workout)
            except ValueError:
                cache[key] = None
    return cache[key]


def stored(
    engine: Any,
    data_dir: Any,
    *,
    ctx: Any = None,
    plan_id: str | None = None,
    chosen: dict[str, Any] | None = None,
    overlay: dict[str, list[dict[str, Any]]] | None = None,
    new_plan: dict[str, Any] | None = None,
) -> StoredPlan:
    """The plan as the invariants read it. ``chosen``: the builder settings (default: as
    stored). ``overlay``: a revision's changes (``plan_revision.apply(dry_run=True)``), to
    read the plan as it would be once they are applied (a concept plan); nothing is
    written. ``new_plan``: ``{"start", "end"}`` of plan ``plan_id`` when it is not made yet
    (a concept that makes the first plan). Reads only; LookupError when there is no plan."""
    from sqlalchemy import select

    from vibesynergy.query import (
        fixed_events,
        plan_builder,
        plan_custom_distance,
        plan_invariants,
        plan_model,
        plan_revision,
        plan_week_hours,
        race_formats,
        season_method,
        template_season,
        workout_method,
        workout_rerender,
    )
    from vibesynergy.query.plan import family, plan_core_family
    from vibesynergy.store.schema import plan, plan_session, plan_week

    plan_id = plan_id or plan_model.current_plan_id(engine)
    if not plan_id:
        raise LookupError("there is no plan yet")
    ctx = ctx or plan_invariants.Context.load(engine)
    chosen = dict(plan_builder.chosen_settings(data_dir) if chosen is None else chosen)
    with engine.connect() as conn:
        head = conn.execute(select(plan).where(plan.c.id == plan_id)).mappings().first()
        if head is None and new_plan is not None:
            head = {"start": new_plan["start"], "end": new_plan["end"]}
        if head is None:
            raise LookupError(f"no plan {plan_id!r}")
        week_rows = [
            dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id).order_by(plan_week.c.n)
            ).mappings()
        ]
        session_rows = [
            dict(r)
            for r in conn.execute(
                select(plan_session)
                .where(plan_session.c.plan_id == plan_id, plan_session.c.status == "planned")
                .order_by(plan_session.c.date, plan_session.c.id)
            ).mappings()
        ]
        gone = {
            r.id: (r.date, bool((r.workout or {}).get(plan_revision.LEFT_OUT)))
            for r in conn.execute(
                select(plan_session.c.id, plan_session.c.date, plan_session.c.workout).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.status != "planned"
                )
            )
        }
    for item in (overlay or {}).get("sessions") or []:
        after = item["after"] or {}
        if (after.get("workout") or {}).get(plan_revision.LEFT_OUT):
            gone[item["id"]] = (date.fromisoformat(str(after["date"])[:10]), True)
        elif gone.get(item["id"], (None, False))[1]:
            del gone[item["id"]]  # planned again, or no longer wanted
    # A swim left out for want of a pool (#256) is not one done or skipped: the week is
    # judged, without the rules about its swims.
    closed = {
        (d - timedelta(days=d.weekday())).isoformat() for d, left in gone.values() if not left
    }
    left_out = {d - timedelta(days=d.weekday()) for d, left in gone.values() if left}
    if overlay:
        week_rows, session_rows = plan_revision.overlay(week_rows, session_rows, overlay)
    missing: set[str] = set()
    has_settings = bool(chosen.get("sport"))
    if not has_settings:
        missing.add("settings")
    hours_max = _number(chosen.get("hours_max"))
    hours_min = _number(chosen.get("hours_min")) or 0.0
    if hours_max is None:
        missing.add("hours")
    by_monday: dict[date, list[dict[str, Any]]] = {}
    for row in session_rows:
        monday = row["date"] - timedelta(days=row["date"].weekday())
        by_monday.setdefault(monday, []).append(row)
    rows = {r["monday"]: r for r in week_rows}
    mondays = sorted(set(rows) | set(by_monday))
    start = min(mondays) if mondays else head["start"] or user_today()
    last = max(mondays) + timedelta(days=6) if mondays else head["end"] or start
    kb = ctx.kb
    races, goal_day = _season_races(engine, chosen, start, max(last, head["end"] or last), kb)
    # A custom distance is read as its band, as the builder reads it (#830).
    read, band = plan_custom_distance.read(race_formats.load(engine), chosen, strict=False)
    case = StoredCase(
        id=str(plan_id),
        method=chosen.get("method") if has_settings else None,
        sport=str(chosen.get("sport") or ""),
        distance=str(read.get("distance") or ""),
        hours=(hours_min, hours_max if hours_max is not None else float("inf")),
        rhythm=chosen.get("rhythm") if isinstance(chosen.get("rhythm"), str) else None,
        taper=chosen.get("taper_weeks") if isinstance(chosen.get("taper_weeks"), int) else None,
        rest_days=tuple(plan_builder.rest_days(chosen)) if has_settings else (),
        # Fixed moments are events since #424 (``fixed_events.moments``), read with or
        # without builder settings (#450).
        fixed=tuple(fixed_events.moments(engine, start, last)),
        chosen=read,
        season_races=tuple({**r, "date": r["date"]} for r in races if r["priority"] in ("B", "C")),
        strength=chosen.get("strength") is not False,
        start=start,
        race_date=goal_day,
        long_scale=band.scale if band is not None else {},
    )
    season_plan = ctx.plan(case) if has_settings else None
    strength_rule = plan_builder._strength_rule(kb)
    # The race that closes the season, as the builder reads it: the last one, in a race week. An
    # ordinary last week (a plan without a race) has none: a race there counts like any other.
    ends = rows.get(last - timedelta(days=6)) or {}
    closing = [r["date"] for r in races if r["date"] > last - timedelta(days=7)]
    if ends.get("kind") not in (None, "", "race"):
        closing = []
    last_race = max(closing, default=goal_day)
    if season_plan is None:
        missing.add("method")
    elif season_plan.week_kinds:
        missing.add("week_kind")
    workout = ctx.workout
    methods = workout_method.versions(engine)
    renders: dict[Any, Any] = {}
    by_stamp = template_season.Methods(engine)
    unknown: dict[str, list[dict[str, Any]]] = {"role": [], "load": [], "template": []}
    weeks: list[dict[str, Any]] = []
    numbers: dict[str, int] = {}
    without_hours: list[int] = []
    without_kind: list[int] = []
    rules = plan_builder.method_kb(kb, season_plan) if season_plan is not None else kb
    record = template_season.stored(engine, str(plan_id)) or {}
    of_template = record.get("kind") == template_season.TEMPLATE
    for monday in mondays:
        sunday = monday + timedelta(days=6)
        row = rows.get(monday) or {"n": _week_n(week_rows, head["start"], monday)}
        sports = {k: float(v) for k, v in (row.get("hours") or {}).items() if _number(v)}
        method_phase = _method_phase(season_plan, row.get("phase"))
        if season_plan is not None and row.get("phase") and method_phase is None:
            missing.add("method_phase")
        if not row.get("phase") or not row.get("kind"):
            without_kind.append(row["n"])  # a week the plan has no phase or kind for
        week: dict[str, Any] = {
            "n": row["n"],
            "start": monday.isoformat(),
            "phase": row.get("phase") or "",
            "kind": row.get("kind") or "",
            "method_phase": method_phase,
            "sports": sports,
            "checks": [],
            "races": [
                {
                    "title": r["title"],
                    "date": r["date"].isoformat(),
                    "priority": r["priority"],
                }
                for r in races
                if monday <= r["date"] <= sunday and r["priority"] != "A"
            ],
            # The main race stands apart: only the week's note is compared with it.
            "main_races": [
                {"title": r["title"], "date": r["date"].isoformat(), "priority": "A"}
                for r in races
                if monday <= r["date"] <= sunday and r["priority"] == "A"
            ],
            "note": (row.get("note") or "").strip(),
            "sessions": [],
            "left_out": monday in left_out,
        }
        if season_plan is not None and method_phase:
            week["intensity"] = season_plan.intensity(method_phase, week["phase"], week["kind"])
        for s in by_monday.get(monday, []):
            week["sessions"].append(
                _session(
                    s,
                    week,
                    season_plan,
                    case,
                    workout,
                    methods,
                    renders,
                    unknown,
                    family,
                    plan_core_family,
                    plan_model,
                    workout_rerender,
                    by_stamp,
                )
            )
        _agreed_roles(season_plan, week, case.sport, workout, strength_rule)
        for x in week["sessions"]:
            if (
                not x.get("fixed")
                and not x.get("block")
                and x["sport"] in (*ENDURANCE, "strength")
                and not x["role"]
            ):
                unknown["role"].append(
                    {"session_id": x["id"], "date": x["date"], "name": x["name"]}
                )
        # One rule for what counts toward the week's hours (``plan_week_hours.counts``): a
        # coaching or group session counts like every other, per its moment (#789).
        covers = plan_week_hours.covers_of(chosen)
        made = of_template and template_season.made_week(record, week["start"])
        if made:
            week["own_lengths"] = True
        planned = sum(
            x["minutes"]
            for x in week["sessions"]
            if plan_week_hours.counts(x, case.fixed, covers, made)
        )
        week["hours"] = round(sum(sports.values()), 2) if sports else round(planned / 60, 2)
        if not sports:
            week["no_target"] = True  # its hours are only what its sessions add up to
        week["hours_detail"] = plan_week_hours.for_week(
            week,
            ctx.season_kb(season_plan) if season_plan is not None else ctx.kb,
            season_plan,
            case.distance,
            case.fixed,
            covers,
        )
        if not sports:
            without_hours.append(row["n"])
        # The hours before a B or C race of the week cut them: what the share rules refer to.
        cut = 1.0
        for r in week["races"]:
            share = season_method.number(rules, "races", r["priority"], "week_hours_share")
            cut *= share if share else 1.0
        # The races' own time counts in their week (#734): the hours the sessions hold plus it.
        week_races = [r for r in races if monday <= r["date"] <= sunday]
        planned_hours, slack, own = _before_races(week["hours"], week_races, rules, cut)
        week["race_hours"] = round(own, 2)
        week["race_load"] = [
            {"priority": r["priority"], "minutes": plan_builder.race_minutes(r, kb)}
            for r in week_races
            # The race that closes the season has the whole race week (as the builder).
            if r["date"] != last_race
        ]
        if cut != 1.0 or own:
            week["planned_hours"], week["planned_slack"] = planned_hours, slack
        if week["race_load"] and hours_max is not None:
            week["race_budget"] = hours_max
        numbers[week["start"]] = row["n"]
        weeks.append(week)
    notes = _current(_notes(engine, plan_id), weeks)
    season = {
        "start": start.isoformat(),
        "race_date": goal_day.isoformat() if goal_day else None,
        "weeks": weeks,
        "notes": notes,
        "method": {"season_method": season_method.load(engine).get("_version")},
        template_season.RECORD: record,
    }
    return StoredPlan(
        plan_id=str(plan_id),
        season=season,
        case=case,
        plan=season_plan,
        missing=missing,
        unknown={k: v for k, v in unknown.items() if v},
        weeks_without_hours=without_hours,
        weeks_without_kind=without_kind,
        week_numbers=numbers,
        engine=engine,
        of_template=of_template,
        races=races,
        closed_weeks=closed,
    )


def _before_races(
    hours: float, races: list[dict[str, Any]], rules: dict[str, Any], cut: float
) -> tuple[float, float, float]:
    """(the week's hours before its B and C races, how far off they can be, the races' own
    hours) from the hours a stored week keeps. The builder takes ``cut`` of the hours, then
    the races' own time off them, and rounds to a quarter of an hour each time; so what is
    worked back is a value with a margin, not the exact hours."""
    from vibesynergy.query import plan_builder

    half = 0.125  # half the quarter of an hour the builder rounds to
    target, own = plan_builder.week_target(hours, races, rules)
    margin = half if cut != 1.0 else 0.0
    if own:
        # Most where the races' share of the week is capped: ask both sides of the rounding.
        margin += max(
            abs(plan_builder.week_target(max(hours + side, 0.0), races, rules)[0] - target)
            for side in (-half, half)
        )
    return round(target / cut, 2), round(margin / cut + 0.005, 3), own


def _week_n(week_rows: list[dict[str, Any]], start: date | None, monday: date) -> int:
    """The plan's number for a week it has no row for, as ``plan_revision`` counts."""
    if week_rows:
        anchor = week_rows[0]
        return int(anchor["n"]) + (monday - anchor["monday"]).days // 7
    first = (start or monday) - timedelta(days=(start or monday).weekday())
    return 1 + (monday - first).days // 7


def _session(
    row: dict[str, Any],
    week: dict[str, Any],
    season_plan: Any,
    case: StoredCase,
    workout: Any,
    methods: list[Any],
    renders: dict[Any, Any],
    unknown: dict[str, list[dict[str, Any]]],
    family: Any,
    plan_core_family: Any,
    plan_model: Any,
    workout_rerender: Any,
    by_stamp: Any,
) -> dict[str, Any]:
    """One stored session in the draft's shape, with its role and load where derived.
    ``by_stamp``: the method for a stamp (``template_season.method_for``)."""
    from vibesynergy.query import strength_fill, template_season

    stamp = (row.get("workout") or {}).get("template")
    text = plan_model.session_text(row)
    if not isinstance(stamp, dict) or not stamp.get("id"):
        stamp = workout_rerender.recognise(
            row["name"], row["date"], strength_fill.unfilled(row), methods
        )
    sport_family = "core" if plan_core_family(row.get("slot")) else family(row.get("sport"))
    where = {
        "session_id": row["id"],
        "date": row["date"].isoformat(),
        "name": row.get("name"),
    }
    # A stored session's length is its steps' length (``plan_model.session_row``).
    minutes = round((row.get("duration_s") or 0) / 60)
    out: dict[str, Any] = {
        "id": row["id"],
        "date": row["date"].isoformat(),
        "name": row.get("name") or "",
        "description": text,
        "minutes": minutes,
    }
    if stamp and stamp["id"] == "fixed":
        from vibesynergy.query import plan_week_hours

        # Linked by the stable key the builder stamped; a plan from before it by name.
        moment = next(
            (m for m in case.fixed if plan_week_hours.moment_key(m) == stamp.get("moment")), None
        ) or next((m for m in case.fixed if m["name"] in (row.get("name") or "")), None)
        counts = stamp.get("counts")
        if counts is None and moment is not None:
            counts = moment.get("counts_toward_hours")
        if moment is not None and moment.get("minutes"):
            # A fixed moment counts its slot, not its steps (#755): a group workout's steps
            # may add up to less than the time the athlete set aside for it.
            out["minutes"] = int(moment["minutes"])
        return {
            **out,
            "sport": row.get("sport") or "",
            "template": "fixed",
            "kind": stamp.get("kind"),
            "fixed": True,
            "moment": stamp.get("moment"),
            "counts": None if counts is None else bool(counts),
            "load": moment.get("load") if moment else None,
        }
    out["sport"] = sport_family or (row.get("sport") or "").lower()
    out["slot"] = row.get("slot")  # a planned multisport's part (#806)
    if stamp is None:
        out.update(template=None, params={}, load=None, role=None)
        unknown["template"].append(where)
        unknown["load"].append(where)
        return out
    template = str(stamp["id"])
    params = dict(stamp.get("params") or {})
    made = stamp.get("measured")
    built = _template_load(template, params, by_stamp(stamp, workout), renders, made)
    out.update(template=template, params=params, load=built["load"] if built else None)
    if out["load"] is None:
        unknown["load"].append(where)
    out["role"] = None  # set per week (``_week_roles``)
    if isinstance(made, dict):
        out["measured"] = made  # a plan template's workout: how it was made
        # Its stamp says its role; an easy session that stands in for a test is easy.
        out["role"] = "easy" if stamp.get("instead_of") else template_season.session_role(made)
    if stamp.get("block"):
        # A race block's session (#254): the draft gives it no pattern role, so neither
        # does the stored plan, whatever its template shares with the week's easy sessions.
        out["block"] = stamp["block"]
    if stamp.get("time"):
        out["time"] = stamp["time"]  # the pattern's time of day (#805)
    if stamp.get("double"):
        out["double"] = True  # the method's double day: one hard day (#805)
    if stamp.get("optional"):
        out["optional"] = True  # the builder marked it optional in a long run of days (#785)
    return out


def _notes(engine: Any, plan_id: str) -> list[dict[str, Any]]:
    """What the plan's applied revisions named (the builder's notes): a check the plan
    already names to the athlete is reported as named."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_revision

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_revision.c.flags).where(
                plan_revision.c.plan_id == plan_id, plan_revision.c.status == "applied"
            )
        ).all()
    out: list[dict[str, Any]] = []
    for (found,) in rows:
        for flag in found or []:
            if isinstance(flag, dict) and flag.get("kind") not in (
                "large_beyond_horizon",
                "no_clear_cause",
                "week_note_stale",
            ):
                out.append(flag)
    return out


def _current(notes: list[dict[str, Any]], weeks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The notes that still fit the stored plan: an older revision's note about a week, day
    or session that is no longer in the plan does not name a finding of today's plan."""
    starts = {w["start"] for w in weeks}
    days = {s["date"] for w in weeks for s in w["sessions"]}
    ids = {s["id"] for w in weeks for s in w["sessions"]}
    out = []
    for note in notes:
        if isinstance(note.get("weeks"), list):
            kept = [w for w in note["weeks"] if str(w)[:10] in starts]
            if not kept:
                continue
            note = {**note, "weeks": kept}
        if note.get("date") and str(note["date"])[:10] not in days:
            continue
        if note.get("session_id") and note["session_id"] not in ids:
            continue
        out.append(note)
    return out


def session_dates(engine: Any, ids: list[str]) -> list[str]:
    """The stored days of these sessions (for a write that removes or moves them: the week
    they leave is checked too). Never raises."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session

    if not ids:
        return []
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                select(plan_session.c.date).where(plan_session.c.id.in_(ids))
            ).scalars()
            return [d.isoformat() for d in rows if d]
    except Exception:  # findings inform; they never stand in the way of a write
        return []


# --- the findings -------------------------------------------------------------------------

# Words for a session's role and sport in a finding (English; the catalog has the Dutch).
ROLE_LABEL = {
    "key1": "key session",
    "key2": "key session",
    "key3": "key session",
    "long": "long session",
    "easy": "easy session",
    "recovery": "recovery session",
    "steady": "steady session",
    "test": "test",
    "brick": "brick",
    "strength": "strength session",
}
SPORT_LABEL = {"run": "Running", "ride": "Cycling", "swim": "Swimming", "strength": "Strength"}
COUNT_LABEL = {"time": "training time", "sessions": "sessions"}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_D = r"\d{4}-\d\d-\d\d"
_N = r"\d+(?:\.\d+)?"
# Per invariant: what the check saw (its ``seen`` line), read into a sentence for a coach to
# weigh: factual, with the rule it rests on, never a command. The English sentence is the
# catalog key. Placeholders: {week}, {day}, {session}, {phase}, {label} and the groups.
TEXTS: dict[str, list[tuple[str, str]]] = {
    "season.phase_order": [
        (r"^no weeks$", "The plan has no weeks yet."),
        (
            r"^last week is no race$",
            "The plan's last week, {week}, is not a race week; the season method ends a "
            "season with its race week.",
        ),
        (
            r"^phase (?P<phase>\S+) after a later one$",
            "In {week} the method's phase {phase} comes after a phase that follows it in the "
            "method's order.",
        ),
        (
            r"^training weeks after the taper$",
            "There are training weeks after the taper has begun; the method puts the taper "
            "right before the race week.",
        ),
    ],
    "season.phase_weeks": [
        (
            r"^(?P<n>\d+) weeks, method says (?P<low>\d+)-(?P<high>\d+)",
            "The phase {phase} lasts {n} weeks; the method gives it {low} to {high} weeks.",
        )
    ],
    "season.recovery": [
        (
            r"^(?P<n>\d+) load weeks in a row$",
            "{week} is load week {n} in a row; the method's rhythm has a recovery week before "
            "this one, so that the load of the weeks before is absorbed.",
        ),
        (
            rf"^recovery week (?P<h>{_N}) h, method share gives (?P<want>{_N}) h$",
            "The recovery week {week} has {h} h; the method's share of the load week before "
            "gives about {want} h.",
        ),
    ],
    "season.taper": [
        (
            r"^(?P<n>\d+) taper weeks, method gives (?P<want>\d+)$",
            "The plan has {n} taper weeks; the method, with the chosen taper, gives {want}.",
        ),
        (
            rf"^taper week (?P<h>{_N}) h, method share gives (?P<want>{_N}) h$",
            "The taper week {week} has {h} h; the method's taper share gives about {want} h.",
        ),
    ],
    "season.ramp": [
        (
            rf"^(?P<a>{_N}) h to (?P<b>{_N}) h, KB ramp (?P<ramp>\d+)%$",
            "{week} rises from {a} h to {b} h after the load week before; the knowledge "
            "base's ramp rule allows about {ramp}% more a week, so that the body can adapt to "
            "the extra load.",
        )
    ],
    "week.hours": [
        (
            r"^(?P<planned>\d+) min planned for (?P<target>\d+) min$",
            "The sessions of {week} add up to {planned} min; the week's hours say {target} "
            "min.",
        )
    ],
    "week.hours_fields": [
        (
            rf"^(?P<counted>{_N}) min counted for (?P<target>{_N}) min, no reason",
            "The sessions of {week} count {counted} min while its hours say {target} min, and "
            "the plan gives no reason; the week can hold more or less than that.",
        ),
        (
            r"^recorded .* but the sessions give",
            "The hours fields recorded for {week} differ from what its sessions give.",
        ),
    ],
    "strength.dose": [
        (
            r"^(?P<n>\d+) strength sessions in (?P<p>\S+), the method gives (?P<want>\d+)$",
            "{week} has {n} strength sessions; the method gives {want} in this phase.",
        )
    ],
    "strength.stop": [
        (
            r"^strength (?P<n>\d+) days before the A race$",
            "There is a strength session {n} days before the A race; the method stops strength "
            "before it.",
        )
    ],
    "strength.after_key": [
        (
            r"^(?P<on>\d+) of (?P<n>\d+) strength sessions on a key session's day, "
            r"(?P<possible>\d+) possible$",
            "In {week} {on} of {n} strength sessions are on a key session's day, while "
            "{possible} could be; the method puts strength on the hard days.",
        )
    ],
    "swim.css_set": [
        (
            r"^no CSS-pace set in any swim week$",
            "No swim in the build or peak weeks is a CSS-pace set; the method wants one among "
            "them.",
        )
    ],
    "week.hours_agree": [
        (
            r"^title (?P<h>\S+) h, targets (?P<t>\S+) h$",
            "{week} says {h} h, while its targets per sport add up to {t} h.",
        )
    ],
    "week.hours_cap": [
        (
            rf"^sessions (?P<h>{_N}) h > (?P<max>{_N}) h$",
            "The sessions of {week} add up to {h} h, more than the most hours a week in the "
            "athlete's settings ({max} h).",
        ),
        (
            rf"^(?P<h>{_N}) h > (?P<max>{_N}) h$",
            "{week} has {h} h, more than the most hours a week in the athlete's settings "
            "({max} h).",
        )
    ],
    "week.note_matches": [
        (
            rf"^hours (?P<said>{_N}) h, week (?P<h>{_N}) h$",
            "The note of {week} says {said} h, while the week has {h} h: the note is outdated.",
        ),
        (
            r"^race (?P<race>.+) is (?P<was>[ABC]), note says (?P<says>[ABC])$",
            "The note of {week} calls {race} a {says} race, while it is a {was} race: the "
            "note is outdated.",
        ),
        (
            r"^race (?P<was>[ABC]) in the week, note says (?P<says>[ABC])$",
            "The note of {week} names a {says} race, while the race of that week is a {was} "
            "race: the note is outdated.",
        ),
    ],
    "week.complete": [
        (
            r"^(?P<sport>\w+) (?P<role>\w+): (?P<got>\d+) of (?P<n>\d+)$",
            "{week} has {got} of the {n} sessions in the role {label} that the method's "
            "weekly pattern has.",
        )
    ],
    "week.no_double": [
        (
            r"^(?P<sport>\w+) (?P<role>\w+): (?P<got>\d+) for (?P<n>\d+)$",
            "{week} has {got} sessions in the role {label}; the method's weekly pattern has "
            "{n}.",
        )
    ],
    "session.limits": [
        (
            r"^(?P<sport>\w+) (?P<role>\w+) (?P<m>\d+) min > max (?P<limit>\d+)$",
            "{session} on {day} is {m} min; the knowledge base's limits give a {label} at "
            "most {limit} min in this week.",
        ),
        (
            r"^(?P<sport>\w+) (?P<role>\w+) (?P<m>\d+) min < min (?P<limit>\d+)$",
            "{session} on {day} is {m} min; the knowledge base's limits give a {label} at "
            "least {limit} min in this week.",
        ),
    ],
    "long.reaches_distance": [
        (
            r"^longest (?P<got>\d+) min, KB asks (?P<want>\d+) min$",
            "The longest {label} of the season is {got} min; for this distance the knowledge "
            "base builds it up to about {want} min.",
        )
    ],
    "long.reaches_max": [
        (
            r"^longest (?P<got>\d+) min, KB asks (?P<want>\d+) min "
            r"\((?P<share>\d+)% of (?P<top>\d+)\)$",
            "The longest {label} of the season is {got} min; the knowledge base wants it to "
            "reach {share}% of its maximum ({want} min) before the taper.",
        )
    ],
    "brick.grows": [
        (
            r"^(?P<sport>\w+) brick (?P<m>\d+) min, KB build-up asks (?P<want>\d+)$",
            "In {week} the brick run is {m} min; the knowledge base's build-up asks about "
            "{want} min by now.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by too_early$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the brick is before the last weeks of the build-up.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by too_late$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the brick is too close to the race.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by no_ride$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the brick run has no ride the same day.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by no_run$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the long ride has no brick run after it.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by run_apart$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the run does not come straight after the ride.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by ride_short$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the ride is shorter than the knowledge "
            "base's long brick ride.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by ride_long$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the ride is longer than the knowledge base's "
            "long brick ride.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by ride_template$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the ride is not a brick ride with race-pace "
            "blocks and no cool-down.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by run_short$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the run is shorter than the knowledge base's brick run.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB asks (?P<want>\d+), blocked by run_long$",
            "The plan has {n} long ride and run pairs; the knowledge base asks {want}. "
            "What blocks the next one: the run is longer than the knowledge base's brick run.",
        ),
        (
            r"^(?P<n>\d+) valid ride\+run pairs, KB allows (?P<most>\d+)$",
            "The plan has {n} long ride and run pairs; the knowledge base allows at most {most}.",
        )
    ],
    "race_sim.matches_race": [
        (
            r"^sport (?P<sport>\w+) is no leg of the race$",
            "{day} has a race simulation with a {sport_label} part; that sport is no leg of the "
            "race in the knowledge base's race profile.",
        ),
        (
            r"^sport (?P<sport>\w+) out of the race order$",
            "{day} has a race simulation with the {sport_label} part out of the race's order.",
        ),
        (
            r"^terrain (?P<leg>\w+) (?P<said>\w+), race (?P<want>\w+)$",
            "{day} has a race simulation whose text names {said} terrain for the {leg}; the "
            "race profile has {want}.",
        ),
        (
            r"^band (?P<leg>\w+) (?P<a>\d+)-(?P<b>\d+), race (?P<c>\d+)-(?P<d>\d+), no reason$",
            "{day} has a race simulation with the {leg} at {a}-{b}% of FTP; the race profile has "
            "{c}-{d}% and the text does not say why it differs.",
        ),
    ],
    "long.step": [
        (
            r"^(?P<sport>\w+) long (?P<a>\d+) -> (?P<b>\d+) min, KB step (?P<step>\d+)$",
            "In {week} the {label} grows from {a} to {b} min; the knowledge base lets it grow "
            "at most {step} min at a time.",
        )
    ],
    "long.grow_start": [
        (
            r"^(?P<sport>\w+) long (?P<m>\d+) min, KB build-up asks (?P<want>\d+), no note$",
            "In {week} the {label} is {m} min; the knowledge base's build-up asks about "
            "{want} min by now, and the plan does not say why it is shorter.",
        )
    ],
    "hard.per_week": [
        (
            r"^(?P<n>\d+) hard days, method (?P<limit>\d+)$",
            "{week} holds {n} hard days; the method plans at most {limit} in such a week, so "
            "that each hard day can be absorbed before the next.",
        )
    ],
    "hard.spacing": [
        (
            rf"^(?P<a>{_D}) and (?P<b>{_D}): under (?P<gap>\d+) days$",
            "The hard days {a} and {b} lie closer together than the {gap} days the method "
            "keeps between hard days.",
        )
    ],
    "hard.race_counts": [
        (
            r"^(?P<n>\d+) hard days with tests, method (?P<limit>\d+)$",
            "{week} holds {n} hard days when its hard tests count as hard days; the method "
            "plans at most {limit}.",
        ),
        (
            r"^(?P<n>\d+) hard days with tests and races, method (?P<limit>\d+)$",
            "{week} holds {n} hard days when its tests and races count as hard days, as the "
            "method counts them; the method plans at most {limit}.",
        )
    ],
    "hard.before_race": [
        (
            r"^(?P<name>.+) (?P<k>\d+) day\(s\) before an? (?P<p>[ABC]) race$",
            "{session} on {day} is a hard session {k} day(s) before a {p} race; the knowledge "
            "base keeps the days before a race easy.",
        ),
        (
            r"^(?P<name>.+) before a test$",
            "{session} on {day} is a hard session the day before a test, which can cloud the "
            "test's result.",
        ),
    ],
    "test.not_with_long": [
        (
            r"^(?P<test>.+) with (?P<long>.+)$",
            "On {day} the test {test} shares the day with the long session {long}.",
        )
    ],
    "test.spacing": [
        (
            r"^(?P<sport>\w+) test (?P<n>-?\d+) weeks after, KB (?P<gap>\d+)$",
            "The test on {day} ({sport_label}) comes {n} weeks after the one before; the "
            "knowledge base keeps {gap} weeks between two tests of a sport.",
        )
    ],
    "test.near_race": [
        (
            r"^(?P<sport>\w+) test (?P<n>\d+) days from a race, KB (?P<gap>\d+)$",
            "The test on {day} ({sport_label}) is {n} days from a race; the knowledge base keeps "
            "{gap} days around a race free of tests.",
        )
    ],
    "test.before_long": [
        (
            r"^(?P<test>.+) (?P<n>\d+) days before (?P<long>.+), KB (?P<gap>\d+)$",
            "The test {test} on {day} comes right before the long session {long}; that long "
            "session needs fresh legs.",
        )
    ],
    "test.near_simulation": [
        (
            r"^(?P<sport>\w+) test 0 days before a race simulation, KB (?P<gap>\d+)$",
            "The test on {day} ({sport_label}) is on the day of a race simulation.",
        ),
        (
            r"^(?P<sport>\w+) test (?P<n>\d+) days before a race simulation, KB (?P<gap>\d+)$",
            "The test on {day} ({sport_label}) is {n} days before a race simulation; the "
            "knowledge base keeps {gap} days before one free of tests.",
        ),
        (
            r"^(?P<sport>\w+) test (?P<n>\d+) days after a race simulation, KB (?P<gap>\d+)$",
            "The test on {day} ({sport_label}) is {n} days after a race simulation; the "
            "knowledge base keeps {gap} days after one free of tests.",
        ),
    ],
    "test.per_week": [
        (
            r"^(?P<n>\d+) tests, KB (?P<most>\d+)$",
            "{week} is a recovery week with {n} tests; the knowledge base allows {most}.",
        )
    ],
    "test.retest_due": [
        (
            r"^(?P<sport>\w+): (?P<n>\d+) weeks without a test, KB (?P<gap>\d+)$",
            "In {week} {sport_label} has gone {n} weeks without a test, while its key sessions "
            "are in % of a threshold; the knowledge base retests after {gap} weeks.",
        )
    ],
    "test.phases": [
        (
            r"^(?P<name>.+) in (?P<phase>\S+)$",
            "The test {session} on {day} falls in the phase {phase}, which is not one of the "
            "phases the method tests in.",
        )
    ],
    "race.easy_days": [
        (
            r"^(?P<name>.+) \((?P<role>[^)]*)\) near a race$",
            "{session} on {day} is a demanding session on one of the easy days the knowledge "
            "base keeps around a B or C race.",
        )
    ],
    "race.week_load": [
        (
            r"^(?P<planned>\d+) min before the race for (?P<target>\d+) min$",
            "In {week} the sessions before the B race add up to {planned} min, more than the "
            "week's {target} min; the knowledge base has a B race week lose volume.",
        ),
        (
            r"^(?P<name>.+) moved for it$",
            "{session} on {day} was moved to make room for the B race; the knowledge base has "
            "the week lose volume instead.",
        ),
        (
            r"^(?P<m>\d+) min, (?P<k>\d+) key sessions; a normal day (?P<a>\d+) min, "
            r"(?P<b>\d+) key$",
            "{day} holds {m} min and {k} key sessions in the B race's week; a normal load day "
            "of this phase holds at most {a} min and {b} key session(s).",
        ),
    ],
    "week.race_load": [
        (
            rf"^(?P<h>{_N}) h for the sessions and (?P<r>{_N}) h of race in (?P<t>{_N}) h$",
            "{week} plans {h} h of sessions and has a race of about {r} h in a week of {t} h; "
            "the knowledge base counts the race's own time in the week's hours.",
        )
    ],
    "race.long_session": [
        (
            r"^(?P<name>.+) in the week of a (?P<m>\d+)-min (?P<sport>\w+) race$",
            "{session} on {day} is a long session in a week whose race takes about {m} min; "
            "the knowledge base counts the race as that week's long session.",
        )
    ],
    "race.recovery": [
        (
            r"^(?P<name>.+) \(strength\) after a race$",
            "{session} on {day} is strength training within the recovery days after a B or C "
            "race; the knowledge base keeps those days free of it.",
        ),
        (
            r"^(?P<name>.+) \((?P<role>[^)]*)\) after a race$",
            "{session} on {day} is a demanding session within the recovery days the knowledge "
            "base gives after a B or C race.",
        ),
    ],
    "rhythm.after_race": [
        (
            r"^a (?P<kind>\w+) week after a (?P<m>\d+)-min (?P<p>[BC]) race$",
            "In {week} a {kind} week follows a {p} race of about {m} min; the knowledge base "
            "makes the week after a long {p} race a recovery week.",
        ),
        (
            r"^(?P<name>.+) is (?P<m>\d+) min after a (?P<p>[BC]) race, at most (?P<cap>\d+)$",
            "{session} on {day} is {m} min, in the recovery week after a long {p} race; the "
            "knowledge base caps it at {cap} min.",
        ),
    ],
    "week.b_race_shape": [
        (
            r"^(?P<name>.+) \(strength\) (?P<d>\d+) days before a B race$",
            "{session} on {day} is hard strength training {d} days before a B race; the "
            "knowledge base keeps those days free of it.",
        ),
        (
            r"^(?P<n>\d+) sharpening (?P<sport>\w+) sessions in a B race week$",
            "In {week} the B race week holds {n} sharpening sessions of one sport "
            "({sport_label}); the knowledge base allows fewer.",
        ),
    ],
    "day.endurance_once": [
        (
            r"^(?P<n>\d+) (?P<sport>\w+) sessions$",
            "{day} holds {n} endurance sessions of one sport ({sport_label}); the method plans "
            "one a day.",
        )
    ],
    "multisport.whole": [
        (
            r"^parts (?P<parts>[\d,]+)$",
            "{day} has a multisport with parts {parts}: a part is missing or doubled, and the "
            "group is one workout.",
        )
    ],
    "day.one_hard": [
        (
            r"^(?P<n>\d+) hard sessions$",
            "{day} holds {n} hard sessions; the method counts one hard session a day.",
        )
    ],
    "pacing.consistent": [
        (
            r"^(?P<sport>\w+): (?P<a>.+) and (?P<b>.+) share a target range$",
            "In {week} an easy {sport_label} session ({a}) and a hard one ({b}) are planned at "
            "overlapping targets; the easy one stays below the hard one.",
        )
    ],
    "long.race_practice": [
        (
            r"^no (?P<t>\w+) among (?P<n>\d+) long (?P<sport>\w+) sessions in build or peak$",
            "None of the {n} long {sport_label} sessions in build and peak practises the race "
            "pace and fuelling of the race distance; the method has a long session for it.",
        )
    ],
    "intensity.split": [
        (
            r"^(?P<top>\S+) (?P<got>\d+)% of (?P<count>\w+), method (?P<want>\d+)% ± "
            r"(?P<tol>\d+)%(?:; (?P<fixed>\d+) min fixed, not counted)?$",
            "In the phase {phase} the hardest intensity takes {got}% of the {count_label}; "
            "the method aims for {want}% (± {tol}%).",
        )
    ],
    "days.rest": [
        (
            r"^(?P<name>.+) on a rest day$",
            "{session} is planned on {day}, one of the rest days in the athlete's settings.",
        )
    ],
    "race.day_free": [
        (r"^(?P<name>.+) on a race day$", "{session} is planned on {day}, a race day.")
    ],
    "fixed.honoured": [
        (
            r"^(?P<moment>.+) not on its day$",
            "The fixed moment {moment} is not on its day in {week}.",
        ),
        (
            r"^(?P<moment>.+) (?P<a>\d+) min for (?P<b>\d+) min$",
            "In {week} the fixed moment {moment} is {a} min; the athlete set it at {b} min.",
        ),
    ],
    "fixed.event_exists": [
        (
            r"^(?P<name>.+) has no event$",
            "{name} is planned in {week} for an event that is no longer in the calendar.",
        )
    ],
    "fixed.optional_empty": [
        (
            r"^a session eased for it$",
            "In {week} a session was eased for a 'sometimes' moment, which the plan leaves "
            "free.",
        ),
        (
            r"^(?P<moment>.+) planned$",
            "In {week} the 'sometimes' moment {moment} holds a session; the plan leaves such "
            "a moment free.",
        ),
    ],
    "prefs.honoured": [
        (
            r"^(?P<name>.+) not on (?P<key>\w+) \[(?P<days>[\d, ]*)\]$",
            "{session} is on {day}, not on the days the athlete prefers for it ({days}).",
        ),
        (
            r"^(?P<name>.+) not on (?P<key>\w+) \[(?P<days>[\d, ]*)\]; gave way to (?P<why>\w+)$",
            "{session} is on {day}, not on the days the athlete prefers for it ({days}); "
            "the preference gave way to the method's rules.",
        ),
    ],
    "prefs.key_day": [
        (
            r"^(?P<name>.+) next to a long session; free (?P<sport>\w+) days "
            r"\[(?P<days>[\d, ]*)\]$",
            "{session} on {day} lies next to a long session while the athlete's own days "
            "for it ({days}) are free.",
        )
    ],
    "workout.parses": [
        (r"^no steps$", "{session} on {day} has no steps the plan can read."),
        (
            r"^unparsed: (?P<lines>.*)$",
            "{session} on {day} has lines the plan cannot read as steps: {lines}.",
        ),
    ],
    "workout.step_length": [
        (r"^no length", "{session} on {day} has a step without a length (time or distance).")
    ],
    "workout.structure": [
        (
            r"^intervals without a warm-up$",
            "{session} on {day} has intervals without a warm-up before them.",
        ),
        (
            r"^intervals without a cool-down$",
            "{session} on {day} has intervals without a cool-down after them.",
        ),
    ],
    "workout.adds_up": [
        (
            r"^steps (?P<a>\d+) min, plan (?P<b>\d+)$",
            "The steps of {session} on {day} add up to {a} min; the plan gives it {b} min.",
        ),
        (
            rf"^name says (?P<a>{_N})', plan (?P<b>\d+)'$",
            "The name of {session} on {day} says {a} min; its steps take {b} min.",
        ),
        (
            r"^name says (?P<a>\d+) m, steps (?P<b>\d+) m$",
            "The name of {session} on {day} says {a} m; its steps add up to {b} m.",
        ),
    ],
    "rest.streak": [
        (
            r"^(?P<n>\d+) days in a row with endurance training, KB allows (?P<max>\d+)$",
            "{n} days in a row with endurance training from {day}; the knowledge base allows "
            "{max}.",
        )
    ],
    "swim.zone_pace": [
        (
            r"^zone paces give (?P<a>\d+) min, plan (?P<b>\d+)$",
            "The swim {session} on {day} takes {a} min at its zone paces; the plan gives it "
            "{b} min.",
        )
    ],
    "swim.text_pace": [
        (
            r"^text says CSS \+(?P<t>[\d-]+) s, zone (?P<z>\d+) is \+(?P<r>[\d-]+) s$",
            "The swim {session} on {day} asks for CSS +{t} s per 100 m, but its zone {z} is "
            "CSS +{r} s.",
        )
    ],
    "swim.continuous": [
        (
            rf"^longest continuous swim (?P<got>{_N}) m, KB asks (?P<ask>{_N}) m$",
            "The longest continuous swim in the build and peak weeks is {got} m; the knowledge "
            "base asks {ask} m before this race.",
        )
    ],
    "workout.reps_sane": [
        (
            r"^(?P<n>\d+) repeats, scale (?P<lo>\d+)-(?P<hi>\d+)$",
            "{session} on {day} has {n} repeats; its template scales from {lo} to {hi}.",
        ),
        (
            r"^(?P<n>\d+) repeats, template (?P<r>\d+)$",
            "{session} on {day} has {n} repeats; its template has {r}.",
        ),
        (
            rf"^work:rest (?P<got>{_N}), template (?P<ref>{_N})$",
            "{session} on {day} has a work-to-rest ratio of {got}; its template has {ref}.",
        ),
    ],
    "workout.targets": [
        (r"^(?P<what>.+)$", "{session} on {day} has a target its sport cannot take ({what}).")
    ],
    "workout.intensity": [
        (
            r"^hard, but no work above warm-up$",
            "{session} on {day} is a hard session whose work is no harder than its warm-up.",
        ),
        (r"^an easy session with intervals$", "{session} on {day} is an easy session with "
         "intervals."),
    ],
    "workout.watch": [
        (
            r"^(?P<what>.+)$",
            "{session} on {day} does not reach the watch as planned ({what}).",
        )
    ],
    "workout.self_contained": [
        (
            r"^(?P<what>.+)$",
            "{session} on {day} points at another session for its content ({what}); a "
            "session reads complete on its own.",
        )
    ],
    "workout.texts": [
        (
            r"^(?P<what>.+)$",
            "{session} on {day} does not read the same in English and Dutch ({what}).",
        )
    ],
    "workout.progression": [
        (
            r"^(?P<sport>\w+) (?P<role>\w+) in (?P<phase>\S+): work (?P<a>\d+) to "
            r"(?P<b>\d+) min$",
            "On {day} the {label} of the phase {phase} has less work than the week before "
            "({a} to {b} min of work).",
        )
    ],
    "workout.variety": [
        (
            r"^(?P<sport>\w+) (?P<role>\w+) asks the same work in all (?P<n>\d+) load weeks$",
            "The {label} of the phase {phase} asks the very same work in all {n} load weeks: "
            "it does not progress.",
        )
    ],
}  # fmt: skip
FALLBACK = "Found at {at}: {seen}."

# The rule a finding rests on: ("method", path) in the training method's article,
# ("season", path) in the season method, ("setting", key) the athlete's own setting.
# A workout check rests on the session's own template.
RULES: dict[str, tuple[str, tuple[str, ...]]] = {
    "season.phase_order": ("method", ("season", "phases")),
    "season.phase_weeks": ("method", ("season", "phases")),
    "season.recovery": ("method", ("season", "rhythm")),
    "season.taper": ("method", ("races", "A")),
    "season.ramp": ("season", ("recent", "max_ramp")),
    "week.hours_cap": ("setting", ("hours_max",)),
    "week.hours_agree": ("setting", ("hours_max",)),
    "week.complete": ("method", ("pattern",)),
    "week.no_double": ("method", ("pattern",)),
    "session.limits": ("season", ("limits",)),
    "long.reaches_distance": ("season", ("limits",)),
    "long.reaches_max": ("season", ("limits",)),
    "brick.grows": ("season", ("limits",)),
    "long.step": ("season", ("limits",)),
    "long.grow_start": ("season", ("limits",)),
    "hard.per_week": ("method", ("hard_days", "per_week")),
    "hard.spacing": ("method", ("hard_days", "min_gap_h")),
    "hard.race_counts": ("method", ("hard_days", "race_counts")),
    "hard.before_race": ("season", ("races",)),
    "test.spacing": ("season", ("recent", "test_fresh_weeks")),
    "test.phases": ("method", ("tests",)),
    "test.near_race": ("season", ("tests", "race_buffer_days")),
    "test.before_long": ("season", ("tests", "long_free_days")),
    "test.near_simulation": ("season", ("race_sim",)),
    "test.per_week": ("season", ("tests", "per_recovery_week")),
    "test.retest_due": ("season", ("tests", "retest_weeks")),
    "race.easy_days": ("season", ("races",)),
    "race.week_load": ("season", ("races", "B")),
    "week.race_load": ("season", ("races", "C")),
    "race.long_session": ("season", ("race_length",)),
    "race.recovery": ("season", ("races",)),
    "rhythm.after_race": ("season", ("races",)),
    "week.b_race_shape": ("season", ("races", "B")),
    "intensity.split": ("method", ("intensity",)),
    "days.rest": ("setting", ("training_days",)),
    "fixed.optional_empty": ("setting", ("fixed",)),
    "prefs.honoured": ("setting", ("preferences",)),
    "prefs.key_day": ("setting", ("preferences",)),
}
NOTE = (
    "Information for the coach to weigh with the athlete and the context; no finding blocks, "
    "refuses or changes anything."
)
ADDS_UP_NOTE = (
    "a stored session's length is the length of its steps, so only its name is compared with it"
)
NO_HOURS_TEXT = "the week has no hours per sport set; its planned sessions stand in for them"
NO_KIND_TEXT = "the plan has no phase or kind for the week; the week and season checks pass it by"
HOURS_CHECKS = (
    "week.hours",
    "week.hours_fields",
    "week.hours_cap",
    "week.hours_agree",
    "season.ramp",
    "season.recovery",
    "season.taper",
)


def _day_text(tr: i18n.Translator, iso: str) -> str:
    day = date.fromisoformat(iso[:10])
    return f"{tr(WEEKDAYS[day.weekday()])} {day.isoformat()}"


def _label(tr: i18n.Translator, role: str | None, sport: str | None) -> str:
    role_text = tr(ROLE_LABEL.get(role or "", role or ""))
    sport_text = SPORT_LABEL.get(sport or "")
    return f"{role_text} ({tr(sport_text)})" if sport_text else role_text


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _sentence(
    tr: i18n.Translator, invariant: str, seen: str, place: dict[str, Any], label_sport: Any
) -> str:
    """What was found, in one sentence in the translator's language."""
    values: dict[str, Any] = {
        "week": tr("week {n} (from {date})", n=place.get("week"), date=place.get("monday"))
        if place.get("week")
        else "",
        "day": _day_text(tr, place["date"]) if place.get("date") else "",
        "session": f'"{place["name"]}"' if place.get("name") else tr("a session"),
        "phase": place.get("phase") or "",
    }
    for pattern, text in TEXTS.get(invariant, []):
        found = re.search(pattern, seen)
        if not found:
            continue
        groups = found.groupdict()
        values.update(groups)
        sport = groups.get("sport") or label_sport
        values["label"] = _label(tr, groups.get("role") or place.get("role"), sport)
        values["sport_label"] = tr(SPORT_LABEL.get(sport or "", sport or ""))
        values["count_label"] = tr(COUNT_LABEL.get(groups.get("count") or "", ""))
        for key in ("a", "b"):
            if re.fullmatch(_D, str(groups.get(key) or "")):
                values[key] = _day_text(tr, groups[key])
        if groups.get("days") is not None:
            days = [int(d) for d in re.findall(r"\d", groups["days"])]
            values["days"] = ", ".join(tr(WEEKDAYS[d]) for d in days if 0 <= d <= 6)
        if groups.get("test"):
            values["test"] = f'"{groups["test"]}"'
        if groups.get("long"):
            values["long"] = f'"{groups["long"]}"'
        if groups.get("moment"):
            values["moment"] = f'"{groups["moment"]}"'
        return _capital(tr(text, **values))
    at = ", ".join(str(v) for v in (place.get("week_text"), place.get("date")) if v)
    return _capital(tr(FALLBACK, at=at or "the plan", seen=seen))


def _rule(stored_plan: StoredPlan, ctx: Any, invariant: str) -> dict[str, Any] | None:
    """The rule a finding rests on: where it is, its value and its reason when the KB gives
    one (a ``reason`` beside the value)."""
    found = RULES.get(invariant)
    if found is None:
        return None
    if stored_plan.of_template and invariant == "hard.spacing":
        from vibesynergy.query import plan_templates

        hours = plan_templates.load(stored_plan.engine)["rules"]["hours_between"]
        article = plan_templates.SLUG
        return {"article": article, "rule": "[rules] hours_between", "value": hours}
    kind, path = found
    if kind == "setting":
        chosen = stored_plan.case.chosen
        return {"setting": path[0], "value": chosen.get(path[0]), "source": "athlete"}
    if kind == "method":
        if stored_plan.plan is None:
            return None
        node: Any = stored_plan.plan.data
        article = f"method-{stored_plan.plan.id}"
    else:
        node = ctx.season_kb(stored_plan.plan)
        article = "season-method"
    parent: Any = None
    for part in path:
        parent = node
        node = node.get(part) if isinstance(node, dict) else None
    out: dict[str, Any] = {"article": article, "rule": f"[{path[0]}] " + ".".join(path[1:])}
    out["rule"] = out["rule"].strip()
    if node is not None and not isinstance(node, dict):
        out["value"] = node
    reason = None
    for holder in (node, parent):
        if isinstance(holder, dict) and holder.get("reason"):
            reason = holder["reason"]
            break
    if reason is not None:
        out["reason"] = reason
    return out


def _place(stored_plan: StoredPlan, invariant: str, where: str) -> dict[str, Any]:
    """Where a finding is: the week (number and Monday), the day and the session, a phase
    or a sport, from the check's ``where``."""
    from vibesynergy.query import plan_invariants

    out: dict[str, Any] = {}
    found = re.match(rf"^({_D})(?: (.+))?$", where or "")
    weeks = stored_plan.season["weeks"]
    if found:
        day = date.fromisoformat(found.group(1))
        monday = (day - timedelta(days=day.weekday())).isoformat()
        out["week"] = stored_plan.week_numbers.get(monday)
        out["monday"] = monday
        level = plan_invariants.INVARIANTS[invariant].level
        if day.isoformat() != monday or level == "workout" or invariant in DAY_LEVEL:
            out["date"] = day.isoformat()
        name = found.group(2)
        week = next((w for w in weeks if w["start"] == monday), None)
        if week is not None and out.get("date"):
            same = [s for s in week["sessions"] if s["date"] == out["date"]]
            match = [s for s in same if name and s["name"] == name] or (
                same if len(same) == 1 else []
            )
            if match:
                out["session_id"] = match[0]["id"]
                out["name"] = match[0]["name"]
                out["sport"] = match[0]["sport"]
                if match[0].get("role"):
                    out["role"] = match[0]["role"]
    elif where:
        phase_weeks = [w["n"] for w in weeks if where in (w.get("method_phase"), w["phase"])]
        if phase_weeks:
            out["phase"] = where
            out["weeks"] = phase_weeks
        elif where.endswith(" long"):
            out["sport"] = where.split()[0]
            out["role"] = "long"
        else:
            out["phase"] = where
    return out


# Checks whose ``where`` is a day, though it may be a Monday.
DAY_LEVEL = frozenset(
    {
        "rest.streak",
        "session.limits",
        "hard.before_race",
        "test.not_with_long",
        "test.spacing",
        "test.phases",
        "test.near_race",
        "test.before_long",
        "test.near_simulation",
        "race.easy_days",
        "race.long_session",
        "race.recovery",
        "rhythm.after_race",
        "week.b_race_shape",
        "day.endurance_once",
        "multisport.whole",
        "race_sim.matches_race",
        "day.one_hard",
        "pacing.consistent",
        "days.rest",
        "race.day_free",
        "prefs.honoured",
        "prefs.key_day",
        "workout.progression",
    }
)


def _named_place(seen: str, stored_plan: StoredPlan, place: dict[str, Any]) -> None:
    """A day-level finding names its session in the line it saw: find that session."""
    if place.get("session_id") or not place.get("date"):
        return
    monday = place.get("monday")
    week = next((w for w in stored_plan.season["weeks"] if w["start"] == monday), None)
    for s in (week or {}).get("sessions", []):
        if s["date"] == place["date"] and s["name"] and s["name"] in seen:
            place.update(session_id=s["id"], name=s["name"], sport=s["sport"])
            if s.get("role"):
                place["role"] = s["role"]
            return


# What holds for a plan whichever builder made it, and what the athlete's own moves can break:
# what shares a day, what lies close to a race, a test or another hard day, and days of rest. The
# other rules measure by the week pattern, phases and workouts of the season method; a plan
# template has its own (``plan_templates.faults``, read before the plan is given), so on its plan
# they would call sound weeks a problem. Which session of a template is hard, and how far apart
# hard days are, its own article says (``template_season.HardDays``, ``hours_between``).
ANY_BUILDER = (
    "day.endurance_once",
    "day.one_hard",
    "days.rest",
    "fixed.event_exists",
    "hard.before_race",
    "hard.spacing",
    "multisport.whole",
    "race.day_free",
    "race.easy_days",
    "race.recovery",
    "rest.streak",
    "test.before_long",
    "test.near_race",
    "test.not_with_long",
)


# The rules about workouts that measure by the season method: how key work grows over a phase, and
# the repeats of its own workouts.
BY_METHOD = ("workout.progression", "workout.reps_sane", "workout.variety")


def _for_template(ident: str) -> bool:
    return ident in ANY_BUILDER or (ident.startswith("workout.") and ident not in BY_METHOD)


def _needs(stored_plan: StoredPlan, ident: str) -> tuple[str, ...]:
    """``NEEDS``; a template's article says itself how far apart its hard days are."""
    return () if stored_plan.of_template and ident == "hard.spacing" else NEEDS[ident]


def runnable(stored_plan: StoredPlan) -> list[str]:
    """The invariants that run on this plan: none of what they need is missing, and they do
    not measure a plan from a template by the season method."""
    return sorted(
        i
        for i in NEEDS
        if not set(_needs(stored_plan, i)) & stored_plan.missing
        and (not stored_plan.of_template or _for_template(i))
    )


def plan_findings(
    stored_plan: StoredPlan, ctx: Any = None, *, weeks: tuple[int, int] | None = None
) -> dict[str, Any]:
    """The findings of every invariant that runs on the plan, and what was not checked
    and why. ``weeks``: only findings in these plan weeks (first, last), and season-wide
    ones; else all. Reads only."""
    from vibesynergy.query import plan_invariants

    ctx = ctx or plan_invariants.Context.load(stored_plan.engine)
    season, case, plan = stored_plan.season, stored_plan.case, stored_plan.plan
    kb = ctx.season_kb(plan)
    ok = set(runnable(stored_plan))
    raw: list[tuple[Any, list[str]]] = []  # (failure, extra dates of the same session text)
    errors: list[dict[str, Any]] = []
    for fn in plan_invariants.SEASON_CHECKS:
        try:
            raw += [(f, []) for f in fn(ctx, case, season, plan, kb)]
        except Exception as exc:  # a check that cannot read this plan: named, never raised
            errors.append(_error(fn.__name__.strip("_"), exc))
    # The workout checks depend on the session's text alone: once per text, and a finding
    # names the other days with the same text.
    texts: dict[tuple[Any, ...], list[tuple[Any, list[str]]]] = {}
    for w in season["weeks"]:
        for s in w["sessions"]:
            key = (s["name"], s["description"], s["sport"], s.get("template"), s.get("load"))
            if key in texts:
                for _f, also in texts[key]:
                    also.append(s["date"])
                continue
            try:
                texts[key] = [(f, []) for f in plan_invariants.workout_failures(ctx, case, s)]
            except Exception as exc:
                texts[key] = []
                errors.append({**_error("workout", exc), "sessions": [_at(s)]})
            raw += texts[key]
    no_hours = {
        date for date, n in stored_plan.week_numbers.items() if n in stored_plan.weeks_without_hours
    }
    out: list[dict[str, Any]] = []
    spans = {i: _span_unread(stored_plan, i) for i in SEASON_SPAN}
    en, nl = i18n.Translator("en"), i18n.Translator("nl")
    for failure, also in raw:
        if failure.invariant not in ok:
            continue
        place = _place(stored_plan, failure.invariant, failure.where)
        _named_place(failure.seen, stored_plan, place)
        if failure.invariant in HOURS_CHECKS and place.get("monday") in no_hours:
            continue  # the week's hours are its sessions: nothing to compare
        if weeks is not None and not _in_range(place, weeks):
            continue
        if failure.invariant in WEEK_COUNTS and place.get("monday") in stored_plan.closed_weeks:
            continue  # a count over a week that holds done sessions: named under not_checked
        if failure.invariant in SEASON_SPAN and spans.get(failure.invariant):
            continue  # the build and peak weeks are not all read: named under not_checked
        if _blurred(stored_plan, failure, place):
            continue  # it rests on a role that is not known: named under not_checked
        if _week_level(failure.invariant) and place.get("week") in stored_plan.weeks_without_kind:
            continue  # a week without a phase or kind: named under not_checked
        named = failure.seen.endswith(" (named)")
        seen = failure.seen.removesuffix(" (named)")
        severity = LIKELY if failure.severity == "error" else WORTH
        where = {k: v for k, v in place.items() if k not in ("sport", "role")}
        if also:
            where["also_on"] = sorted(also)
        finding: dict[str, Any] = {
            "id": failure.invariant,
            "where": where,
            "found": {
                "en": _sentence(en, failure.invariant, seen, place, place.get("sport")),
                "nl": _sentence(nl, failure.invariant, seen, place, place.get("sport")),
            },
            "seen": seen,
            "check": plan_invariants.INVARIANTS[failure.invariant].text,
            "severity": severity,
        }
        if named:
            finding["named"] = True  # the plan's own notes already tell the athlete
        rule = _rule(stored_plan, ctx, failure.invariant)
        if rule is not None:
            finding["rests_on"] = rule
        out.append(finding)
    out.sort(key=lambda f: (f["where"].get("week") or 0, f["where"].get("date") or "", f["id"]))
    not_checked = (
        _not_checked(stored_plan, ok, weeks) + _season_unread(stored_plan, ok, spans)
        + _proposed(stored_plan, ok) + errors
    )  # fmt: skip
    return {
        "plan_id": stored_plan.plan_id,
        "weeks": list(weeks) if weeks else None,
        "findings": out,
        "counts": {s: sum(1 for f in out if f["severity"] == s) for s in SEVERITIES},
        "checked": sorted(ok),
        "not_checked": not_checked,
        "coverage": _coverage(ok, not_checked, out),
        "note": NOTE,
    }


# Counts over a week: a week that holds a session already done or skipped is short of it in
# the stored plan, which keeps the planned sessions only.
WEEK_COUNTS = ("strength.dose", "strength.after_key")
# Judged over the build and peak weeks together: unread when one of them holds a done or
# skipped session, or a session whose template or role is not known.
SEASON_SPAN = ("swim.css_set", "long.race_practice")
CLOSED_TEXT = (
    "a week with a session already done or skipped is not judged: the stored plan keeps only "
    "the sessions still planned, so a count over the week would be short"
)
SPAN_TEXT = (
    "the build and peak weeks are not all read: one holds a session already done or skipped, "
    "or a session whose template or role is not known"
)
RACE_BUDGET_TEXT = (
    "a stored week does not keep the hours it had before its race: the sessions and the race "
    "are held to your maximum hours per week only"
)
NOT_APPLICABLE_PREFIX = "about "
STATEMENT = (
    "{checked} rules ran on this plan, {partly} of them on part of it; {not_checked} were not "
    "checked and {not_applicable} do not apply to a stored plan. No finding is no approval "
    "for the rules not checked."
)
ERROR_TEXT = "this check stopped with an error on this plan, so it did not run"
PROPOSED_TEXT = (
    "these races have no priority set; the checks used the priority VibeSynergy proposes"
)
# The checks that depend on a race's priority.
RACE_CHECKS = (
    "hard.per_week",
    "race.day_free",
    "race.easy_days",
    "race.long_session",
    "race.recovery",
    "race.week_load",
    "test.near_race",
    "week.race_load",
    "rhythm.after_race",
    "week.b_race_shape",
)


def _span_unread(stored_plan: StoredPlan, invariant: str) -> bool:
    """Whether the build and peak load weeks cannot all be read for a season-wide check."""
    # The CSS set reads the swims' template only; a race-pace long run reads role and template.
    kinds = ("template",) if invariant == "swim.css_set" else ("role", "template")
    unknown = {s["session_id"] for k in kinds for s in stored_plan.unknown.get(k, [])}
    sport = "swim" if invariant == "swim.css_set" else None
    for w in stored_plan.season["weeks"]:
        if w["kind"] != "load" or w["phase"] not in ("build", "peak"):
            continue
        if w["start"] in stored_plan.closed_weeks or (sport == "swim" and w["left_out"]):
            return True
        if any(
            s["id"] in unknown and (sport is None or s["sport"] == sport) for s in w["sessions"]
        ):
            return True
    return False


def _season_unread(
    stored_plan: StoredPlan, ok: set[str], spans: dict[str, bool]
) -> list[dict[str, Any]]:
    """The checks over a week or over the build and peak weeks that a stored plan cannot
    read in full, as not_checked items."""
    out: list[dict[str, Any]] = []
    closed = [
        n for monday, n in stored_plan.week_numbers.items() if monday in stored_plan.closed_weeks
    ]
    ids = [i for i in WEEK_COUNTS if i in ok]
    if closed and ids:
        out.append({"ids": ids, "weeks": sorted(closed), "partly": True, "why": _both(CLOSED_TEXT)})
    unread = [i for i in SEASON_SPAN if i in ok and spans.get(i)]
    if unread:
        out.append({"ids": unread, "why": _both(SPAN_TEXT)})
    return out


def _coverage(ok: set[str], not_checked: list[dict[str, Any]], found: list[dict[str, Any]]):
    """How much of the rule set ran: zero findings is no approval while rules were not
    checked. A rule is checked, checked in part, not checked, or not applicable to a stored
    plan (it is about the knowledge base or the builder's run)."""
    from vibesynergy.query import plan_invariants

    partly: set[str] = set()
    whole: set[str] = set()
    for item in not_checked:
        ids = set(item.get("ids", []))
        if item.get("partly"):
            partly |= ids
        else:
            whole |= ids
    not_applicable = {
        i for i, why in NOT_FOR_STORED.items() if why.startswith(NOT_APPLICABLE_PREFIX)
    }
    whole = (whole - not_applicable) & set(plan_invariants.INVARIANTS)
    ran = ok - whole
    counts = {
        "rules": len(plan_invariants.INVARIANTS),
        "checked": len(ran),
        "partly": len(partly & ok),
        "not_checked": len(whole),
        "not_applicable": len(not_applicable),
    }
    values = {k: counts[k] for k in ("checked", "partly", "not_checked", "not_applicable")}
    statement = {
        "en": str(i18n.Translator("en")(STATEMENT, **values)),
        "nl": str(i18n.Translator("nl")(STATEMENT, **values)),
    }
    return {**counts, "findings": len(found), "statement": statement}


def _error(check: str, exc: Exception) -> dict[str, Any]:
    """A check that raised, in the same shape as the other not_checked items."""
    return {"ids": [check], "why": _both(ERROR_TEXT), "error": type(exc).__name__}


def _at(s: dict[str, Any]) -> dict[str, Any]:
    return {"session_id": s["id"], "date": s["date"], "name": s["name"]}


def _proposed(stored_plan: StoredPlan, ok: set[str]) -> list[dict[str, Any]]:
    """A race whose priority was proposed, not set: the race checks rest on that proposal."""
    races = [
        {"title": r["title"], "date": r["date"].isoformat(), "priority": r["priority"]}
        for r in stored_plan.races
        if r.get("proposed")
    ]
    ids = [i for i in RACE_CHECKS if i in ok]
    if not races or not ids:
        return []
    return [{"ids": ids, "races": races, "partly": True, "why": _both(PROPOSED_TEXT)}]


# Checks that would see a session of unknown role as missing or as an endurance session:
# their finding is left out where such a session is involved (it is under not_checked).
ROLE_BLURRED = (
    "week.complete",
    "week.no_double",
    "long.reaches_distance",
    "long.reaches_max",
    "day.endurance_once",
)


def _blurred(stored_plan: StoredPlan, failure: Any, place: dict[str, Any]) -> bool:
    if failure.invariant not in ROLE_BLURRED:
        return False
    unknown = {s["session_id"] for s in stored_plan.unknown.get("role", [])}
    if not unknown:
        return False
    sport = (failure.seen.split() or [""])[0]
    if failure.invariant == "long.reaches_distance":
        sport = place.get("sport") or sport
    elif failure.invariant == "day.endurance_once":
        sport = failure.seen.split()[1] if len(failure.seen.split()) > 1 else ""
    for w in stored_plan.season["weeks"]:
        if failure.invariant != "long.reaches_distance" and w["start"] != place.get("monday"):
            continue
        for s in w["sessions"]:
            if s["id"] not in unknown or s["sport"] != sport:
                continue
            if failure.invariant != "day.endurance_once" or s["date"] == place.get("date"):
                return True
    return False


# Week checks that read no phase or kind of the week: a week the plan has no kind for is read
# by them all the same (a fixed moment is on its day whatever the week is called, #450).
KIND_FREE = frozenset({"fixed.honoured", "week.note_matches"})


def _week_level(invariant: str) -> bool:
    """A check about a week or the season as a whole (not a day or a workout) that reads the
    week's phase or kind."""
    from vibesynergy.query import plan_invariants

    level = plan_invariants.INVARIANTS[invariant].level
    return level in ("week", "season") and invariant not in DAY_LEVEL | KIND_FREE


def _in_range(place: dict[str, Any], weeks: tuple[int, int]) -> bool:
    if place.get("week"):
        return weeks[0] <= place["week"] <= weeks[1]
    if place.get("weeks"):
        return any(weeks[0] <= n <= weeks[1] for n in place["weeks"])
    return True  # season-wide


def _both(text: str) -> dict[str, str]:
    return {"en": text, "nl": i18n.Translator("nl")(text)}


def _not_checked(
    stored_plan: StoredPlan, ok: set[str], weeks: tuple[int, int] | None
) -> list[dict[str, Any]]:
    """Each invariant that did not run (or ran on part of the plan), with what it lacks."""
    out: list[dict[str, Any]] = [
        {"ids": [ident], "why": _both(why)} for ident, why in NOT_FOR_STORED.items()
    ]
    if stored_plan.of_template:
        ids = [i for i in sorted(NEEDS) if not _for_template(i)]
        out.append({"ids": ids, "why": _both(TEMPLATE_TEXT)})
    for ident in sorted(set(NEEDS) - ok):
        lacking = [n for n in _needs(stored_plan, ident) if n in stored_plan.missing]
        if stored_plan.of_template and not _for_template(ident):
            continue  # named above, whatever else it lacks
        out.append({"ids": [ident], "missing": lacking, "why": _both(NEED_TEXT[lacking[0]])})
    if "workout.adds_up" in ok:
        out.append({"ids": ["workout.adds_up"], "partly": True, "why": _both(ADDS_UP_NOTE)})
    for kind, sessions in sorted(stored_plan.unknown.items()):
        ids = [i for i in SESSION_NEEDS[kind] if i in ok]
        mine = [
            s
            for s in sessions
            if weeks is None
            or _in_range({"week": stored_plan.week_numbers.get(_monday(s["date"]))}, weeks)
        ]
        if ids and mine:
            out.append({"ids": ids, "sessions": mine, "missing": [kind], "partly": True,
                        "why": _both(SESSION_TEXT[kind])})  # fmt: skip
    raced = [
        stored_plan.week_numbers[w["start"]]
        for w in stored_plan.season["weeks"]
        if w.get("race_hours")
    ]
    raced = [n for n in raced if weeks is None or weeks[0] <= n <= weeks[1]]
    if raced and "week.race_load" in ok:
        out.append({"ids": ["week.race_load"], "weeks": raced, "partly": True,
                    "why": _both(RACE_BUDGET_TEXT)})  # fmt: skip
    kindless = [
        n for n in stored_plan.weeks_without_kind if weeks is None or weeks[0] <= n <= weeks[1]
    ]
    if kindless:
        ids = [i for i in sorted(ok) if _week_level(i)]
        out.append({"ids": ids, "weeks": kindless, "partly": True, "why": _both(NO_KIND_TEXT)})
    hourless = [
        n for n in stored_plan.weeks_without_hours if weeks is None or weeks[0] <= n <= weeks[1]
    ]
    if hourless:
        ids = [i for i in HOURS_CHECKS if i in ok]
        out.append({"ids": ids, "weeks": hourless, "partly": True, "why": _both(NO_HOURS_TEXT)})
    return out


def _monday(iso: str) -> str:
    day = date.fromisoformat(iso[:10])
    return (day - timedelta(days=day.weekday())).isoformat()


# --- for the tools ------------------------------------------------------------------------


def check(
    engine: Any,
    data_dir: Any,
    *,
    revision: int | None = None,
    weeks: tuple[int, int] | None = None,
    ctx: Any = None,
) -> dict[str, Any]:
    """The findings on the current plan (``vibesynergy_plan_check``): all weeks, a range
    of plan weeks, or the weeks a revision touched. LookupError without a plan or revision."""
    from vibesynergy.query import plan_invariants, plan_revision

    ctx = ctx or plan_invariants.Context.load(engine)
    found = stored(engine, data_dir, ctx=ctx)
    about: dict[str, Any] | None = None
    if revision is not None:
        entry = plan_revision.get(engine, revision)
        days = _revision_days(entry)
        numbers = sorted({n for d in days if (n := found.week_numbers.get(_monday(d))) is not None})
        about = {"id": revision, "status": entry.get("status")}
        weeks = (numbers[0], numbers[-1]) if numbers else (0, -1)
    out = plan_findings(found, ctx, weeks=weeks)
    if about is not None:
        out["revision"] = about
    return out


def concept(
    engine: Any,
    data_dir: Any,
    changes: dict[str, list[dict[str, Any]]],
    *,
    start: date,
    end: date,
    ctx: Any = None,
    plan_id: str | None = None,
    new_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The findings on a concept plan (#382): the plan as it would be once ``changes`` are
    applied, in the plan weeks from ``start`` to ``end``, and season-wide ones. Nothing is
    written. ``new_plan``: see ``stored``. LookupError without a plan."""
    from vibesynergy.query import plan_invariants

    ctx = ctx or plan_invariants.Context.load(engine)
    found = stored(engine, data_dir, ctx=ctx, plan_id=plan_id, overlay=changes, new_plan=new_plan)
    first, last = _monday(start.isoformat()), _monday(end.isoformat())
    numbers = sorted(n for monday, n in found.week_numbers.items() if first <= monday <= last)
    return plan_findings(found, ctx, weeks=(numbers[0], numbers[-1]) if numbers else (0, -1))


def _revision_days(entry: dict[str, Any]) -> list[str]:
    """The days a revision touched: its weeks' Mondays and its sessions' days."""
    changes = entry.get("changes") or {}
    out: list[str] = []
    for item in changes.get("weeks") or []:
        if item.get("monday"):
            out.append(str(item["monday"])[:10])
    for item in changes.get("sessions") or []:
        for state in (item.get("before"), item.get("after")):
            if isinstance(state, dict) and state.get("date"):
                out.append(str(state["date"])[:10])
    return out


def after_write(
    engine: Any, data_dir: Any, days: list[Any], weeks: list[Any] | None = None
) -> dict[str, Any]:
    """The findings in the weeks a plan write touched (``days``: dates in them; ``weeks``:
    plan week numbers), for the write tool's result: the AI coach sees the effect of its
    change and can go round again. Never raises: when the checks cannot run it says so."""
    try:
        found = stored(engine, data_dir)
        numbers = sorted(
            {n for d in days if d and (n := found.week_numbers.get(_monday(str(d)))) is not None}
            | {int(n) for n in weeks or [] if isinstance(n, int) and not isinstance(n, bool)}
        )
        if not numbers:
            return {"findings": [], "note": NOTE}
        out = plan_findings(found, weeks=(numbers[0], numbers[-1]))
    except Exception as exc:  # findings inform; they never stand in the way of a write
        return {"findings": [], "error": f"the plan checks did not run: {type(exc).__name__}"}
    return {
        "weeks": out["weeks"],
        "findings": out["findings"],
        "not_checked": sorted({i for item in out["not_checked"] for i in item.get("ids", [])}),
        "note": NOTE + " vibesynergy_plan_check says what each unchecked id lacks.",
    }
