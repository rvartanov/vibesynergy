"""The invariants of a responsible plan (#290): what every built season must hold.

Each invariant has an id, a severity (``error``: the plan is wrong; ``warning``: the plan
is doubtful or the builder had to give way and said so) and a one-line explanation. Every
threshold an invariant uses comes from the knowledge base the season was built with (the
season method, the training method and the workout method), never from a number in this
module. The few numbers here are about reading a plan (minutes round to five, a quarter of
an hour) and the made-up thresholds the watch payload is built with.

A failure the builder itself named in the season's notes or week checks stays a failure,
but is reported as a ``warning`` ("named"): the athlete was told. A silent one is an error.

``plan_audit`` runs these over the option matrix; nothing here writes outside the scratch
database it is given.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

ERROR, WARNING = "error", "warning"
# Reading a plan: the builder rounds session minutes to fives and week hours to quarters.
ROUND_MIN = 5
ROUND_HOURS = 0.25
# A made-up athlete's thresholds for the watch payload (LTHR, max HR, threshold pace s/km,
# FTP): only to see that every target converts.
WATCH_VALUES = {
    "lthr": 165.0,
    "max_hr": 190.0,
    "threshold_pace": 270.0,
    "ftp": 250.0,
    "threshold_power": 280.0,
}
ENDURANCE = ("run", "ride", "swim")
LIGHT = ("strength", "mobility", "core")
KEY_ROLES = ("key1", "key2", "key3")
SINGLE_ROLES = ("key1", "key2", "key3", "long", "brick", "test")


@dataclass(frozen=True)
class Invariant:
    id: str
    severity: str
    level: str  # kb, season, week, workout, revision
    text: str


def _inv(ident: str, severity: str, level: str, text: str) -> tuple[str, Invariant]:
    return ident, Invariant(ident, severity, level, text)


INVARIANTS: dict[str, Invariant] = dict(
    [
        # The knowledge base itself.
        _inv("kb.pattern_covers_sports", ERROR, "kb",
             "A season method offered for a sport has a weekly pattern for each of its sports."),
        _inv("kb.evidence_grade", WARNING, "kb",
             "The article's evidence grade equals the grade in its method block."),
        _inv("kb.unread_keys", WARNING, "kb",
             "Every key a method article sets is read by the builder (else it does nothing)."),
        _inv("kb.rule_missing", WARNING, "kb",
             "The season method has the rules the builder and the invariants need."),
        # The season.
        _inv("season.builds", ERROR, "season",
             "Valid input builds a season; the builder never crashes."),
        _inv("season.deterministic", ERROR, "season", "The same input gives the same season."),
        _inv("input.named", ERROR, "season",
             "Input outside what the method declares is refused or named in the notes."),
        _inv("goal.tight_named", ERROR, "season",
             "A new plan from a template under its goal's own line has a planned holiday, is at "
             "least on the line for one, and says that it is tight because of it."),
        _inv("season.phase_order", ERROR, "season",
             "Phases follow the method's order; taper weeks come right before race week."),
        _inv("season.phase_weeks", WARNING, "season",
             "Each phase lasts within the method's [min, max] weeks, or the notes say why."),
        _inv("season.recovery", ERROR, "season",
             "The rhythm's recovery weeks come on time at the method's share of the hours."),
        _inv("season.taper", ERROR, "season",
             "Taper length and taper hours follow the method's A-race rule."),
        _inv("season.ramp", WARNING, "season",
             "Load weeks rise no faster than the KB's ramp rule ([recent] max_ramp)."),
        _inv("week.hours", ERROR, "week",
             "A week's sessions add up to its hours (above never; below only when named)."),
        _inv("week.hours_fields", ERROR, "week",
             "A week keeps target, feasible range, counted and non-counting minutes apart, "
             "and says why when the counted minutes miss the target."),
        _inv("week.hours_cap", ERROR, "week",
             "No week has more hours than the athlete's maximum (all training, or the "
             "endurance sports only, as set); one above it is named by a flag or it fails."),
        _inv("week.hours_agree", ERROR, "week",
             "A week's title hours and its per-sport targets agree (or the plan names why)."),
        _inv("week.note_matches", ERROR, "week",
             "A week's note names the hours and the race priority the week has (a note the "
             "week outgrew is outdated)."),
        _inv("week.complete", ERROR, "week",
             "Every week has each session of its pattern (a missing one is named)."),
        _inv("week.no_double", ERROR, "week",
             "No key, long, brick or test session appears more often than its pattern has it."),
        _inv("session.limits", ERROR, "week",
             "Every session is within the KB's [limits] for its sport, role and week."),
        _inv("strength.dose", ERROR, "week",
             "A load week has the strength sessions the method gives its phase (STR-1: two in "
             "base, one in build and peak), none in the days before an A race."),
        _inv("strength.stop", ERROR, "week",
             "No strength within the method's stop_days_before_A of an A race (STR-1)."),
        _inv("strength.after_key", ERROR, "week",
             "With the placement hard_day (STR-2) strength is on the day of a key session, "
             "when the week has one, unless the athlete chose the days."),
        _inv("limit.reaches_sessions", ERROR, "week",
             "A limit with an empty reading puts its text as a cue on every strength, core and "
             "swim session it is in force for."),
        _inv("long.reaches_distance", ERROR, "season",
             "The long session grows to what the KB limits ask for the distance, or it is named."),
        _inv("long.reaches_max", ERROR, "season",
             "Before the taper a long session reaches the KB's share (reach) of the maximum."),
        _inv("swim.css_set", WARNING, "season",
             "A swim plan has a CSS-pace set (repeats at CSS pace) in a build or peak load week."),
        _inv("swim.continuous", WARNING, "season",
             "Before an open-water race a build or peak week has one continuous swim of the "
             "KB's open_water.continuous_m for the distance."),
        _inv("brick.grows", ERROR, "season",
             "The brick run grows with the phase as the KB's grow rule asks, or it is named."),
        _inv("race_sim.matches_race", WARNING, "week",
             "A planned race simulation takes its sport, terrain and intensity band from the "
             "KB's race profile of the format, or its text says why a band differs (#786)."),
        _inv("sport.recent_floor", ERROR, "season",
             "A sport's first load weeks are not below the KB's share of its recent average, "
             "unless the entry names why."),
        _inv("long.step", ERROR, "season",
             "A long session is at most the KB's step longer than the longest one before it."),
        _inv("long.grow_start", ERROR, "season",
             "A long session below the KB's build-up (grow) in a load week is named."),
        _inv("hard.per_week", ERROR, "week",
             "No more hard days per week than the method allows."),
        _inv("hard.spacing", ERROR, "week",
             "Hard days are at least the method's min_gap_h apart."),
        _inv("hard.race_counts", WARNING, "week",
             "With race_counts, tests and B/C races count as hard days within the limit."),
        _inv("hard.before_race", ERROR, "week",
             "No hard session on the easy days before a race or the day before a test."),
        _inv("test.not_with_long", ERROR, "week",
             "A test and a long session are not on one day."),
        _inv("test.spacing", ERROR, "season",
             "Two tests of one sport are at least the KB's spacing apart (test_fresh_weeks)."),
        _inv("test.phases", ERROR, "season",
             "A test only falls in the phases its method's [tests.<sport>] names."),
        _inv("test.near_race", ERROR, "week",
             "No test within the KB's race_buffer_days before or after a race."),
        _inv("test.before_long", WARNING, "week",
             "In a load week no test within the KB's long_free_days before a long ride or run."),
        _inv("test.near_simulation", WARNING, "week",
             "No test within the KB's days before or after a race simulation."),
        _inv("test.per_week", ERROR, "week",
             "A recovery week holds at most the KB's per_recovery_week tests."),
        _inv("test.retest_due", ERROR, "season",
             "A sport whose key sessions are in % of a threshold is retested within the KB's "
             "retest_weeks (and retest_late_weeks)."),
        _inv("race.easy_days", ERROR, "week",
             "No long, key or brick session, test or hard session on a B or C race's easy days."),
        _inv("race.week_load", ERROR, "week",
             "A B race's week loses volume: its hours before the race within the KB's share, "
             "nothing moved for the race, no day fuller than a normal load day of the phase."),
        _inv("week.race_load", ERROR, "week",
             "A B or C race's own estimated time counts in its week's hours "
             "(the KB's race_load_share): its sessions plus the race fit the week's hours."),
        _inv("race.long_session", ERROR, "week",
             "A long session is not planned in a week whose B or C race of its sport takes at "
             "least as long (the race is the long session)."),
        _inv("race.recovery", ERROR, "week",
             "No test and no key or hard session in the KB's recovery days after a B or C race."),
        _inv("rhythm.after_race", ERROR, "week",
             "The week after a B or C race that takes longer than the KB's "
             "recovery_week_over_minutes is a recovery week, and its long session is capped "
             "(recovery_week_long_share)."),
        _inv("week.b_race_shape", ERROR, "week",
             "A B race's week has at most the KB's sharpen_per_sport sharpening sessions per "
             "sport and no hard strength in the heavy_strength_days before the race."),
        _inv("day.endurance_once", ERROR, "week",
             "No day has two endurance sessions (easy, long) of one sport."),
        _inv("multisport.whole", WARNING, "week",
             "A planned multisport (slots ms1-, ms2-, ...) on a day has its parts in order, "
             "each once, with none missing (#806)."),
        _inv("day.one_hard", ERROR, "week",
             "No day has two hard sessions (key, hard or test), whatever their sport (#740)."),
        _inv("pacing.consistent", ERROR, "week",
             "In a week one sport's easy or recovery work is not planned at the same targets as "
             "that sport's hard work (target ranges of one kind do not overlap, #740)."),
        _inv("long.race_practice", WARNING, "season",
             "A season with long sessions in build or peak, before a race at a distance the "
             "method names a race-pace long session for, holds at least one (race-pace block "
             "and fuelling as in the race, #740)."),
        _inv("intensity.split", WARNING, "season",
             "Time per intensity class per phase is within the method's split and tolerance."),
        _inv("days.rest", ERROR, "week", "No training on the athlete's rest days."),
        _inv("race.day_free", ERROR, "week", "No training session on a race day."),
        _inv("fixed.honoured", ERROR, "week",
             "Every active fixed moment is in the plan on its day, at its length."),
        _inv("fixed.event_exists", ERROR, "week",
             "No planned session is tied to an event that no longer exists (#751)."),
        _inv("fixed.optional_empty", ERROR, "week",
             "A 'sometimes' moment holds nothing: no session for it, nothing moved for it."),
        _inv("prefs.honoured", ERROR, "week",
             "Day preferences are met, or the notes say which were not."),
        _inv("prefs.key_day", ERROR, "week",
             "A key session is not on another sport's long-session day or the day after a "
             "long session while another of its sport's days is free."),
        _inv("block.sized", WARNING, "week",
             "Race-block sessions are sized to the block's dose, not the template's length."),
        # The workouts.
        _inv("workout.parses", ERROR, "workout",
             "Every endurance session has steps the plan model reads, and no stray lines."),
        _inv("workout.step_length", ERROR, "workout",
             "Every step of a session has a length above zero (time or distance)."),
        _inv("workout.structure", WARNING, "workout",
             "A session with intervals has a warm-up before and a cool-down after its main set."),
        _inv("workout.adds_up", ERROR, "workout",
             "The steps add up to the planned minutes, and the name states the same length."),
        _inv("rest.streak", WARNING, "season",
             "No longer run of days in a row with endurance training than the KB's "
             "rest.max_streak_days; a session marked optional does not count."),
        _inv("swim.zone_pace", ERROR, "workout",
             "A swim's planned minutes are its distances at the pace of each step's zone plus "
             "the rests."),
        _inv("swim.text_pace", ERROR, "workout",
             "A swim step's text that gives a pace against CSS (CSS +6 s/100 m) lies within the "
             "pace of the step's own zone."),
        _inv("workout.reps_sane", ERROR, "workout",
             "Repeats and work:rest stay within the template's scale and its own ratio."),
        _inv("workout.targets", ERROR, "workout",
             "Every target is valid for the sport (kind, zone and percentage range)."),
        _inv("workout.intensity", WARNING, "workout",
             "A hard session has work above its warm-up; an easy one has no intervals."),
        _inv("workout.watch", ERROR, "workout",
             "The watch payload has the plan's steps, repeats and targets (fallback without)."),
        _inv("workout.self_contained", ERROR, "workout",
             "A session never points at another session for its content."),
        _inv("workout.texts", WARNING, "workout",
             "The session reads in Dutch and English with the same steps and no placeholders."),
        _inv("workout.progression", WARNING, "season",
             "A key session does not get easier from one load week to the next in a phase."),
        _inv("workout.variety", WARNING, "season",
             "A key session is not the very same in every load week over more than a cycle."),
        # Revisions.
        _inv("revise.build_equals_apply", ERROR, "revision",
             "Applying the season stores exactly the sessions the draft shows."),
        _inv("revise.idempotent", ERROR, "revision",
             "Applying the same input again changes nothing."),
        _inv("revise.local", ERROR, "revision",
             "A small change (a C race, an unavailable day) changes only the weeks it touches; in "
             "a plan from a template the next key sessions wait for one that is lost."),
        _inv("revise.revert_exact", ERROR, "revision",
             "Undoing a revision restores the plan exactly."),
        _inv("revise.local_setting", ERROR, "revision",
             "A setting that is not about hours or days (mobility) changes only the sessions "
             "it concerns, and no week."),
        _inv("revise.day_pattern", ERROR, "revision",
             "A local settings change leaves the day pattern of every other session as it was."),
        _inv("revise.checks_run", ERROR, "revision",
             "The plan checks run on the stored plan and on a replan's weeks without an error."),
        _inv("replan.runs", ERROR, "revision",
             "The replan tool (preview and apply) runs on a stored plan of every method."),
        _inv("replan.preview_dry", ERROR, "revision",
             "The replan preview writes nothing."),
        _inv("replan.from_day", ERROR, "revision",
             "A replan from a day changes nothing before that day."),
        _inv("replan.idempotent", ERROR, "revision",
             "A replan with unchanged settings changes nothing."),
        _inv("replan.revert_exact", ERROR, "revision",
             "Undoing a replan restores the plan exactly."),
    ]
)  # fmt: skip


@dataclass
class Failure:
    invariant: str
    severity: str
    case: str
    where: str
    seen: str
    # How far off, as a share of the target the method gives (0.25: a quarter too much or
    # too little); None for an invariant without a number (#678 P02).
    deviation: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "invariant": self.invariant,
            "severity": self.severity,
            "case": self.case,
            "where": self.where,
            "seen": self.seen,
            "deviation": self.deviation,
        }


def _fail(
    ident: str,
    case: Any,
    where: str,
    seen: str,
    named: bool = False,
    severity: str | None = None,
    deviation: float | None = None,
) -> Failure:
    severity = severity or INVARIANTS[ident].severity
    if named and severity == ERROR:
        severity = WARNING
        seen = f"{seen} (named)"
    return Failure(ident, severity, getattr(case, "id", str(case)), where, seen, deviation)


# --- the context: the KB the season was built with ----------------------------------------------


@dataclass
class Context:
    engine: Any
    kb: dict[str, Any]
    workout: Any
    defs: dict[str, Any]
    plans: dict[tuple[str, str, str], Any] = field(default_factory=dict)
    template_hard: Any = None  # ``template_season.HardDays``, made when a template is read

    @classmethod
    def load(cls, engine: Any) -> Context:
        from vibesynergy.query import plan_methods, season_method, workout_method

        return cls(
            engine,
            season_method.load(engine),
            workout_method.load(engine),
            plan_methods.definitions(engine),
        )

    def plan(self, case: Any) -> Any:
        """The season method for the case (``plan_methods.season_plan``), or None."""
        from vibesynergy.query import plan_methods

        key = (case.method, case.sport, case.distance)
        if key not in self.plans:
            plan, _ = plan_methods.season_plan(self.engine, case.settings(), self.workout)
            self.plans[key] = plan
        return self.plans[key]

    def resolved(self, case: Any) -> Any:
        """The case as the builder reads it: a custom distance as its band (#802), with the
        scale of each sport's long sessions. Another case is returned as it is."""
        from vibesynergy.query import plan_custom_distance, race_formats

        if case.distance != "custom":
            return case
        _, band = plan_custom_distance.read(
            race_formats.load(self.engine), case.settings(), strict=False
        )
        if band is None:
            return case
        return _Resolved(case, band)

    def season_kb(self, plan: Any) -> dict[str, Any]:
        from vibesynergy.query import plan_builder

        return plan_builder.method_kb(self.kb, plan) if plan is not None else self.kb


class _Resolved:
    """A case whose custom distance is read as its band; everything else (its id too) is the
    case's own."""

    def __init__(self, case: Any, band: Any) -> None:
        self._case = case
        self.distance = band.distance
        self.long_scale = band.scale

    def settings(self) -> dict[str, Any]:
        return {**self._case.settings(), "distance": self.distance}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._case, name)


def crash(case: Any, error: str) -> Failure:
    return _fail("season.builds", case, "", error[:300])


# --- reading a season -------------------------------------------------------------------------


def _family(s: dict[str, Any]) -> str:
    from vibesynergy.query.plan import family

    if s["sport"] in (*ENDURANCE, *LIGHT):
        return s["sport"]
    return family(s["sport"]) or s["sport"]


def _day(s: dict[str, Any]) -> date:
    return date.fromisoformat(s["date"])


def _keys(w: dict[str, Any], plan: Any = None) -> list[str]:
    """The week's keys for a KB lookup, as the builder takes them."""
    from vibesynergy.query import plan_builder

    return plan_builder.week_keys(w, plan)


def _sports(case: Any) -> list[str]:
    return ["swim", "ride", "run"] if case.sport == "triathlon" else [case.sport]


def _named(season: dict[str, Any], *kinds: str, week: str | None = None) -> bool:
    """Whether the season's notes have a note of one of ``kinds`` (for ``week`` when given)."""
    for note in season.get("notes") or []:
        if note.get("kind") not in kinds:
            continue
        weeks = note.get("weeks")
        if week is None or not isinstance(weeks, list) or week in weeks:
            return True
    return False


def _steps(s: dict[str, Any]) -> Any:
    from vibesynergy.query import workout_model

    return workout_model.parse_intervals(s.get("description"))


def _leaves(steps: list[dict[str, Any]], times: int = 1) -> list[tuple[dict[str, Any], int]]:
    out: list[tuple[dict[str, Any], int]] = []
    for step in steps:
        if step.get("kind") == "repeat":
            out += _leaves(step.get("steps") or [], times * int(step.get("times") or 1))
        else:
            out.append((step, times))
    return out


def _seconds(step: dict[str, Any], sport: str) -> float:
    from vibesynergy.query import workout_model

    if "distance_m" in step and sport == "swim":
        return workout_model.swim_step_seconds(step)
    return float(step.get("duration_s") or 0)


def _sessions(season: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(w, s) for w in season["weeks"] for s in w["sessions"]]


def _races(season: dict[str, Any], case: Any) -> list[tuple[date, str]]:
    # A stored plan without a main race has no A race (``plan_checks``).
    out = [(date.fromisoformat(season["race_date"]), "A")] if season.get("race_date") else []
    for w in season["weeks"]:
        out += [(date.fromisoformat(r["date"]), r.get("priority") or "C") for r in w["races"]]
    return sorted(set(out))


# --- the checks -------------------------------------------------------------------------------


def check(ctx: Context, case: Any, season: dict[str, Any], again: Any) -> list[Failure]:
    """Every season, week and workout invariant for one built case."""
    out: list[Failure] = []
    case = ctx.resolved(case)
    if again is not None and _plain(season) != _plain(again):
        out.append(_fail("season.deterministic", case, "", "two builds differ"))
    plan = ctx.plan(case)
    kb = ctx.season_kb(plan)
    # A template's season keeps the rules of its own article (``plan_templates.faults``, before
    # it is given); the others here measure by the pattern of the week calculation.
    of_template = _template_season(season)
    for fn in ANY_BUILDER if of_template else SEASON_CHECKS:
        out += fn(ctx, case, season, plan, kb)
    found = _workouts(ctx, case, season)
    # Its sessions have repeats of their own, not those of the workout method's templates.
    out += [f for f in found if not (of_template and f.invariant == "workout.reps_sane")]
    return out


def _plain(season: dict[str, Any]) -> str:
    return json.dumps(
        {k: v for k, v in season.items() if k != "weeks"}
        | {"weeks": [{k: v for k, v in w.items() if k != "current"} for w in season["weeks"]]},
        sort_keys=True,
        default=str,
    )


def check_refusal(ctx: Context, case: Any, refused: str) -> list[Failure]:
    """Input the builder refused: fine for input outside what it accepts; a failure for a
    case that only asks what the method declares."""
    if case.expect or not refused:
        return []
    return [_fail("season.builds", case, "", f"valid input refused: {refused}")]


def _tight_named(ctx, case, season, plan, kb) -> list[Failure]:
    """What the outlook of a template's season says, against the lines of its goal (#1237)."""
    from vibesynergy.query import plan_templates, template_season

    if not _template_season(season):
        return []
    kb, goal = plan_templates.load(ctx.engine), season[template_season.RECORD]["goal"]
    line = plan_templates.holiday_share(kb, goal)
    if line is None:
        return []
    outlook = season["outlook"]
    lacks = [r["reached"] / r["wanted"] for r in outlook["reasons"] if r.get("wanted")]
    least = min(lacks, default=1.0)
    by_holiday = outlook.get(template_season.BECAUSE) == template_season.HOLIDAY
    if not by_holiday:
        under = least < plan_templates.tight_share(kb, goal) and outlook["state"] != "not_enough"
        return [_fail("goal.tight_named", case, "", f"{least:.2f}, not named")] if under else []
    told = any(n.get(template_season.BECAUSE) for n in season.get("notes") or [])
    right = outlook["state"] == "tight" and told and least >= line
    if right and getattr(case, "holiday", None):
        return []
    return [_fail("goal.tight_named", case, "", f"{outlook['state']} at {least:.2f}")]


def _input_named(ctx, case, season, plan, kb) -> list[Failure]:
    """Each value outside the method (``case.expect``) has a note that names it."""
    out = []
    notes = season.get("notes") or []
    for kind in case.expect:
        if kind in ("sport", "distance"):
            ok = any(n.get("kind") == "method" and set(n) <= {"kind", "text"} for n in notes)
            ok = ok or plan is None
        elif kind == "rhythm":
            ok = any(n.get("setting") == "rhythm" for n in notes)
        elif kind == "taper":
            ok = any(n.get("setting") == "taper_weeks" for n in notes)
        elif kind.startswith("hours"):
            ok = any(str(n.get("setting") or "").startswith("hours") for n in notes)
        else:  # short
            weeks = (plan.data.get("season") or {}).get("min_weeks") if plan else None
            ok = any(n.get("kind") == "method" and str(weeks) in str(n.get("text")) for n in notes)
        if not ok:
            out.append(_fail("input.named", case, kind, f"{kind} outside the method, no note"))
    return out


def _order(plan: Any) -> dict[str, int]:
    return {p["id"]: i for i, p in enumerate(plan.phases)} if plan is not None else {}


def _phase_order(ctx, case, season, plan, kb) -> list[Failure]:
    out = []
    weeks = season["weeks"]
    if not weeks:
        return [_fail("season.phase_order", case, "", "no weeks")]
    if weeks[-1]["kind"] != "race":
        out.append(_fail("season.phase_order", case, weeks[-1]["start"], "last week is no race"))
    order = _order(plan)
    seen = -1
    for w in weeks:
        mp = w.get("method_phase")
        if mp in order:
            if order[mp] < seen:
                out.append(
                    _fail("season.phase_order", case, w["start"], f"phase {mp} after a later one")
                )
                break
            seen = order[mp]
    kinds = [w["kind"] for w in weeks]
    if "taper" in kinds:
        first = kinds.index("taper")
        if any(k not in ("taper", "race") for k in kinds[first:]):
            out.append(_fail("season.phase_order", case, "", "training weeks after the taper"))
    return out


def _phase_weeks(ctx, case, season, plan, kb) -> list[Failure]:
    if plan is None:
        return []
    min_weeks = (plan.data.get("season") or {}).get("min_weeks")
    if isinstance(min_weeks, int) and len(season["weeks"]) < min_weeks:
        return []  # a short season: the phases are shorter, and _input_named checks the note
    counts = Counter(w.get("method_phase") for w in season["weeks"])
    out = []
    for p in plan.phases:
        bounds = p.get("weeks")
        if not (isinstance(bounds, list) and len(bounds) == 2) or p["maps_to"] == "taper":
            continue
        n = counts.get(p["id"], 0)
        explained = any(
            p["id"] in (note.get("phases") or [])
            for note in season.get("notes") or []
            if note.get("kind") == "method"
        )  # the plan says why this phase is outside the band (#811)
        if not bounds[0] <= n <= bounds[1] and not explained:
            named = _named(season, "method", "setting")
            out.append(
                _fail(
                    "season.phase_weeks",
                    case,
                    p["id"],
                    f"{n} weeks, method says {bounds[0]}-{bounds[1]}",
                    named,
                )
            )
    return out


def _planned(week: dict[str, Any]) -> float:
    """The hours the method plans for a week, before a B or C race of that week cuts them
    (``week_hours_share``): what the share rules of recovery, taper and ramp refer to."""
    return week.get("planned_hours", week["hours"])


def _slack(week: dict[str, Any]) -> float:
    """How far ``_planned`` can be from the method's hours of a stored week with a B or C race:
    they are worked back from hours the builder rounded (``plan_checks._before_races``)."""
    return week.get("planned_slack", 0.0)


# A week whose sessions hold this share of their most is read as one lowered to it (#755).
NEAR_CAP = 0.8


def _at_cap(week: dict[str, Any]) -> bool:
    """Whether the week's sessions are at the most they can hold (about every one at the KB's
    maximum): its hours were lowered to that (#755), so a share rule of the method (recovery,
    taper, ramp) yields there. Only for a stored plan, which does not know the method's own
    hours (a draft does and is checked against them)."""
    if "planned_hours" in week:
        return False  # a draft knows the method's hours: nothing to excuse
    detail = week.get("hours_detail") or {}
    most, counted = detail.get("feasible_max"), detail.get("counted_min")
    if most is None or counted is None:
        return False
    return counted >= min(
        most * NEAR_CAP, most - ROUND_MIN * max(len(week.get("sessions") or []), 1)
    )


def _at_floor(week: dict[str, Any]) -> bool:
    """Whether the week's sessions are at the least they can be: its hours were raised to
    that, so a share of them asks more than the method's own hours would. Only for a stored
    plan, as ``_at_cap``."""
    if "planned_hours" in week:
        return False
    detail = week.get("hours_detail") or {}
    least, counted = detail.get("feasible_min"), detail.get("counted_min")
    if least is None or counted is None:
        return False
    return counted <= least + ROUND_MIN * max(len(week.get("sessions") or []), 1)


def _cannot_hold(week: dict[str, Any], want: float) -> bool:
    """Whether the week's sessions cannot hold ``want`` hours (their KB maximum is below it):
    the week's hours were lowered to what they hold (#755), and the share rule yields."""
    if "planned_hours" in week:
        return False  # a draft knows the method's hours: nothing to excuse
    most = (week.get("hours_detail") or {}).get("feasible_max")
    return most is not None and most / 60 < want - ROUND_HOURS


def _line(week: dict[str, Any]) -> float:
    """The load week's hours on the rising line of the season, before its week kind's share
    (a hit week) and a race of that week: what the ramp rule refers to."""
    return week.get("line_hours", _planned(week))


def _recovery(ctx, case, season, plan, kb) -> list[Failure]:
    from vibesynergy.query import plan_methods

    if plan is None:
        return []
    rhythm = plan.rhythm_for(case.rhythm)
    cycle = plan_methods.CYCLE.get(rhythm)
    share = plan.rhythm.get("recovery_share")
    within = set(plan.rhythm.get("recovery_in") or [])
    if not cycle:
        return []
    out = []
    run = 0
    last_load: float | None = None
    load_slack = 0.0
    load_capped = load_raised = False
    for w in season["weeks"]:
        if w.get("method_phase") not in within:
            run, last_load = 0, _planned(w) if w["kind"] == "load" else last_load
            load_slack = _slack(w) if w["kind"] == "load" else load_slack
            load_capped = _at_cap(w) if w["kind"] == "load" else load_capped
            load_raised = _at_floor(w) if w["kind"] == "load" else load_raised
            continue
        if w["kind"] == "load":
            run += 1
            last_load, load_slack = _planned(w), _slack(w)
            load_capped, load_raised = _at_cap(w), _at_floor(w)
            if run > cycle - 1:
                out.append(_fail("season.recovery", case, w["start"], f"{run} load weeks in a row"))
                run = 0
        elif w["kind"] == "recovery":
            run = 0
            if isinstance(share, (int, float)) and last_load and not load_capped:
                want = last_load * share
                room = ROUND_HOURS + 0.01 + _slack(w) + load_slack * share
                off = _planned(w) - want
                excused = _cannot_hold(w, want) or (off < 0 and load_raised)
                if abs(off) > room and not excused:
                    out.append(
                        _fail(
                            "season.recovery",
                            case,
                            w["start"],
                            f"recovery week {_planned(w)} h, method share gives {want:.2f} h",
                        )
                    )
    return out


def _taper(ctx, case, season, plan, kb) -> list[Failure]:
    if plan is None:
        return []
    rule = plan.races().get("A") or {}
    weeks = season["weeks"]
    tapers = [w for w in weeks if w["kind"] == "taper"]
    out = []
    limits = rule.get("taper_weeks")
    chosen = case.taper
    if isinstance(limits, dict):
        chosen = chosen if chosen is not None else limits.get("default")
        if chosen is not None and isinstance(limits.get("min"), int):
            chosen = max(chosen, limits["min"])
        if chosen is not None and isinstance(limits.get("max"), int):
            chosen = min(chosen, limits["max"])
    elif isinstance(limits, int):
        chosen = limits
    room_note = any(n.get("setting") == "taper_weeks" for n in season.get("notes") or [])
    if isinstance(chosen, int) and len(tapers) != chosen and not room_note:
        out.append(
            _fail("season.taper", case, "", f"{len(tapers)} taper weeks, method gives {chosen}")
        )
    shares = rule.get("taper_shares")
    if isinstance(shares, list) and shares:
        for i, w in enumerate(tapers):
            want = case.hours[1] * float(shares[min(i, len(shares) - 1)])
            if abs(_planned(w) - want) > ROUND_HOURS + 0.01 + _slack(w) and not _cannot_hold(
                w, want
            ):
                out.append(
                    _fail(
                        "season.taper",
                        case,
                        w["start"],
                        f"taper week {_planned(w)} h, method share gives {want:.2f} h",
                    )
                )
    return out


def _ramp(ctx, case, season, plan, kb) -> list[Failure]:
    from vibesynergy.query import season_method

    ramp = season_method.number(kb, "recent", "max_ramp")
    if ramp is None:
        return []
    # Base and build load weeks only: the peak week is the method's own share of the maximum.
    loads = [w for w in season["weeks"] if w["kind"] == "load" and w["phase"] in ("base", "build")]
    for a, b in pairwise(loads):
        ha, hb = _line(a), _line(b)
        if _at_cap(a):
            continue  # the first week was lowered to what it can hold: its line was higher
        most = ha * (1 + ramp) + ROUND_HOURS + _slack(b) + _slack(a) * (1 + ramp)
        least = (b.get("hours_detail") or {}).get("feasible_min") or 0
        if _at_cap(b) and least / 60 > most:
            continue  # raised to what its sessions take at least (#810): its line was lower
        if ha and hb > most:
            return [
                _fail(
                    "season.ramp",
                    case,
                    b["start"],
                    f"{ha} h to {hb} h, KB ramp {ramp:.0%}",
                    deviation=hb / ha - 1 - ramp,
                )
            ]
    return []


def _counted(case: Any, s: dict[str, Any], w: dict[str, Any]) -> bool:
    """Whether a session of week ``w`` counts toward its hours."""
    if s["sport"] in ("mobility", "core"):
        return False
    from vibesynergy.query import plan_week_hours

    return plan_week_hours.counts(s, case.fixed, _covers(case), bool(w.get("own_lengths")))


def _covers(case: Any) -> str:
    """What the case's hours cover (``plan_week_hours.COVERS``); ``all`` when not chosen."""
    from vibesynergy.query import plan_week_hours

    own = getattr(case, "hours_covers", None)
    if own is None:
        own = (getattr(case, "chosen", None) or {}).get("hours_covers")
    return own if own in plan_week_hours.COVERS else plan_week_hours.COVERS_ALL


def _hours(ctx, case, season, plan, kb) -> list[Failure]:
    out = []
    for w in season["weeks"]:
        cap = case.hours[1]
        # A week above the maximum is named (a flag of the revision) or it fails (#731). What
        # counts follows the setting: all training, or the endurance sports only.
        flagged = _named(season, "hours_cap", week=w["start"])
        # What the method asked for counts, not only what the week's sessions were lowered to
        # (#755): a method that asks for more than the athlete's maximum still fails.
        asked = w["hours"] if w["races"] or w["kind"] == "race" else max(w["hours"], _planned(w))
        if asked > cap + ROUND_HOURS:
            out.append(
                _fail(
                    "week.hours_cap",
                    case,
                    w["start"],
                    f"{asked} h > {cap} h",
                    flagged,
                    deviation=(asked - cap) / cap if cap else None,
                )
            )
        elif not (w["races"] or w["kind"] == "race"):
            sessions = sum(s["minutes"] for s in w["sessions"] if _counted(case, s, w)) / 60
            slack = ROUND_MIN * max(len(w["sessions"]), 1) / 60
            if sessions > cap + slack:
                out.append(
                    _fail(
                        "week.hours_cap",
                        case,
                        w["start"],
                        f"sessions {sessions:.2f} h > {cap} h",
                        flagged,
                        deviation=(sessions - cap) / cap if cap else None,
                    )
                )
        if w["races"] or w["kind"] == "race":
            continue  # the race is part of that week
        targets = sum((w.get("sports") or {}).values())
        if w.get("sports") and abs(targets - w["hours"]) > ROUND_HOURS:
            out.append(
                _fail(
                    "week.hours_agree",
                    case,
                    w["start"],
                    f"title {w['hours']} h, targets {targets:.2f} h",
                    _named(season, "limits", "incomplete", "setting", week=w["start"]),
                    deviation=(targets - w["hours"]) / w["hours"] if w["hours"] else None,
                )
            )
        planned = sum(s["minutes"] for s in w["sessions"] if _counted(case, s, w))
        target = w["hours"] * 60
        slack = ROUND_MIN * max(len(w["sessions"]), 1)
        if planned > target + slack:
            out.append(
                _fail(
                    "week.hours",
                    case,
                    w["start"],
                    f"{planned} min planned for {target:.0f} min",
                    deviation=(planned - target) / target if target else None,
                )
            )
        elif planned < target - slack:
            named = _named(season, "limits", "incomplete", "setting", week=w["start"])
            out.append(
                _fail(
                    "week.hours",
                    case,
                    w["start"],
                    f"{planned} min planned for {target:.0f} min",
                    named,
                    deviation=(planned - target) / target if target else None,
                )
            )
    return out


def _note_matches(ctx, case, season, plan, kb) -> list[Failure]:
    """A stored week's note against its week (#733): the hours it states and the priority it
    gives a race. A built draft has no notes (the AI coach writes them), so it passes."""
    from vibesynergy.query import plan_week_notes

    out = []
    for w in season["weeks"]:
        seen = plan_week_notes.mismatches(
            w.get("note"),
            hours=w.get("hours"),
            races=(w.get("races") or []) + (w.get("main_races") or []),
            race_week=bool(w.get("races")) or w.get("kind") == "race",
        )
        out += [_fail("week.note_matches", case, w["start"], text) for text in seen]
    return out


def _hours_fields(ctx, case, season, plan, kb) -> list[Failure]:
    """The week's hours as separate fields (#679 P04): the recorded fields equal what the
    sessions give, and a week whose counted minutes are off its target says why (the target
    lies outside what its sessions can hold) or the plan names it."""
    from vibesynergy.query import plan_week_hours

    out = []
    for w in season["weeks"]:
        if w["races"] or w["kind"] == "race":
            continue
        got = plan_week_hours.for_week(w, kb, plan, case.distance, case.fixed, _covers(case))
        recorded = w.get("hours_detail")
        if recorded is not None and recorded != got:
            out.append(
                _fail(
                    "week.hours_fields",
                    case,
                    w["start"],
                    f"recorded {recorded} but the sessions give {got}",
                )
            )
            continue
        target, counted = got["target_min"], got["counted_min"]
        if target is None:
            continue
        slack = ROUND_MIN * max(len(w["sessions"]), 1)
        if counted > target + slack:
            explained = got["reason"] == plan_week_hours.MINIMA_ABOVE_TARGET
        elif counted < target - slack:
            explained = got["reason"] == plan_week_hours.MAXIMA_BELOW_TARGET
        else:
            explained = True
        if not explained:
            named = _named(season, "limits", "incomplete", "setting", week=w["start"])
            out.append(
                _fail(
                    "week.hours_fields",
                    case,
                    w["start"],
                    f"{counted:.0f} min counted for {target:.0f} min, no reason: "
                    f"can hold {got['feasible_min']:.0f} to {got['feasible_max']}",
                    named,
                )
            )
    return out


def _expected_roles(plan: Any, case: Any, w: dict[str, Any]) -> Counter:
    """(sport, role) the week's pattern asks for."""
    from vibesynergy.query import plan_builder

    want: Counter = Counter()
    for sport in _sports(case):
        rows = plan_builder.pattern_rows(plan, sport, w) or []
        for row in rows:
            want[(sport, row[1])] += 1
    return want


def _complete(ctx, case, season, plan, kb) -> list[Failure]:
    if plan is None:
        return []
    out = []
    for w in season["weeks"]:
        if w["races"] or w["kind"] == "race":
            continue
        want = _expected_roles(plan, case, w)
        have: Counter = Counter()
        fixed_by_family: Counter = Counter()
        hard_by_family: Counter = Counter()
        for s in w["sessions"]:
            if s.get("fixed"):
                fixed_by_family[_family(s)] += 1
                hard_by_family[_family(s)] += s.get("load") == "hard"
                continue
            # Eased for a race or the recovery after it (#290 F32): the role is there.
            if s.get("eased_for") and s.get("eased_for") not in ("race", "recovery"):
                continue
            have[(_family(s), s.get("role"))] += 1
        named_roles = {(c.get("sport"), c.get("role")) for c in w.get("checks") or []}
        for (sport, role), n in sorted(want.items(), key=str):
            if sport == "swim" and w.get("left_out"):
                continue  # for want of a pool (#256)
            got = have[(sport, role)]
            if got < n and role not in (*KEY_ROLES, "long", "brick"):
                # A fixed moment of the sport stands for one of its easy sessions.
                spare = min(fixed_by_family[sport], n - got)
                fixed_by_family[sport] -= spare
                got += spare
            elif got < n and role in KEY_ROLES and hard_by_family[sport]:
                # A hard fixed moment stands for one key session, as the builder has it.
                hard_by_family[sport] -= 1
                got += 1
            if got < n:
                out.append(
                    _fail(
                        "week.complete",
                        case,
                        w["start"],
                        f"{sport} {role}: {got} of {n}",
                        (sport, role) in named_roles,
                    )
                )
            if role in SINGLE_ROLES and have[(sport, role)] > n:
                out.append(
                    _fail(
                        "week.no_double",
                        case,
                        w["start"],
                        f"{sport} {role}: {have[(sport, role)]} for {n}",
                    )
                )
    return out


def _limits(ctx, case, season, plan, kb) -> list[Failure]:
    from vibesynergy.query import plan_builder

    table = plan_builder.limits_table(kb, plan)
    if table is None:
        return []
    out = []
    for w in season["weeks"]:
        keys = _keys(w, plan)
        named = {(c.get("sport"), c.get("role")) for c in w.get("checks") or []}
        for s in w["sessions"]:
            if s.get("fixed") or not s.get("role") or s["sport"] not in ENDURANCE:
                continue
            bound = plan_builder.session_limit(table, s["sport"], s["role"], keys, case.distance)
            if bound is None:
                # No rule for this role: never longer than the longest any role of the
                # sport may be this week.
                top = plan_builder.sport_top(table, s["sport"], keys, case.distance)
                bound = (None, top) if top is not None else None
            if bound is None:
                continue
            low, high = bound
            if high is not None and s["minutes"] > high + ROUND_MIN:
                out.append(
                    _fail(
                        "session.limits",
                        case,
                        s["date"],
                        f"{s['sport']} {s['role']} {s['minutes']} min > max {high:.0f}",
                        (s["sport"], s["role"]) in named,
                    )
                )
            elif low is not None and s["minutes"] < low - ROUND_MIN and not s.get("eased_for"):
                out.append(
                    _fail(
                        "session.limits",
                        case,
                        s["date"],
                        f"{s['sport']} {s['role']} {s['minutes']} min < min {low:.0f}",
                        (s["sport"], s["role"]) in named,
                    )
                )
    return out


def _scale(case: Any, sport: str) -> float:
    """How much longer or shorter the long sessions of a sport are than its band's (a custom
    distance, #802)."""
    return getattr(case, "long_scale", {}).get(sport, 1.0)


def _top(node: dict[str, Any], keys: list[str]) -> float | None:
    """The most a session may have in a load week: the largest ``max`` over the load keys."""
    value = node.get("max")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, dict):
        return None
    found = [
        float(v)
        for k, v in value.items()
        if k in keys and isinstance(v, (int, float)) and not isinstance(v, bool)
    ]
    return max(found) if found else None


def _strength_weeks(case, season, plan, kb):
    """(week, its strength sessions, the method's templates) for each load week of a method
    that has strength (not excluded) with the case's strength on."""
    from vibesynergy.query import plan_builder

    if (
        plan is None
        or not getattr(case, "strength", True)
        or plan.addon_mode("strength") == "excludes"
    ):
        return
    rule = plan_builder._strength_rule(kb)
    for w in season["weeks"]:
        if w["kind"] != "load":
            continue
        templates, _ = plan.strength(w["method_phase"], w["phase"], rule)
        mine = [s for s in w["sessions"] if s["sport"] == "strength" and not s.get("fixed")]
        yield w, mine, templates


def _strength_dose(ctx, case, season, plan, kb) -> list[Failure]:
    """A load week outside the stop window has as many strength sessions as the method gives
    its phase (STR-1: two heavy ones in base, one in build and peak, #737)."""
    from vibesynergy.query import plan_builder

    stop = plan_builder.strength_stop(plan, plan_builder._strength_rule(kb))
    aces = [d for d, p in _races(season, case) if p == "A"]
    out = []
    for w, mine, templates in _strength_weeks(case, season, plan, kb):
        monday = date.fromisoformat(w["start"])
        week = [monday + timedelta(days=i) for i in range(7)]
        if isinstance(stop, int) and any(0 <= (a - d).days <= stop for a in aces for d in week):
            continue
        if len(mine) != len(templates):
            out.append(
                _fail(
                    "strength.dose",
                    case,
                    w["start"],
                    f"{len(mine)} strength sessions in {w['phase']}, the method gives "
                    f"{len(templates)}",
                    named=_named(season, "hours", "strength", week=w["start"])
                    or _strength_named(season, w["start"]),
                )
            )
    return out


def _strength_named(season: dict[str, Any], week: str) -> bool:
    """Whether the plan says it left strength out of that week for a B race's week, for the
    recovery days after a race (#783) or because the week could not hold it, even up to the
    athlete's maximum (#810)."""
    return any(
        n.get("kind") == "incomplete"
        and n.get("why") in ("recovery", "hours", "race")
        and n.get("role") == "strength"
        and week in (n.get("weeks") or [])
        for n in season.get("notes") or []
    )


def _strength_stop(ctx, case, season, plan, kb) -> list[Failure]:
    from vibesynergy.query import plan_builder

    stop = plan_builder.strength_stop(plan, plan_builder._strength_rule(kb))
    if stop is None:
        return []
    aces = [d for d, p in _races(season, case) if p == "A"]
    return [
        _fail(
            "strength.stop",
            case,
            s["date"],
            f"strength {(a - _day(s)).days} days before the A race",
        )
        for _, s in _sessions(season)
        if s["sport"] == "strength" and not s.get("fixed")
        for a in aces
        if 0 <= (a - _day(s)).days <= stop
    ]


def _strength_after_key(ctx, case, season, plan, kb) -> list[Failure]:
    """With the method's placement ``hard_day``, as many strength sessions of a week as
    can be two days apart are on a key session's day (STR-2, #737). A key session on the
    day before, of or after a hard fixed moment is not such a day: the builder keeps
    strength off those days (#249, #810)."""
    from vibesynergy.query import plan_builder

    if plan is None or plan.strength_placement()[:1] != ["hard_day"]:
        return []
    stop = plan_builder.strength_stop(plan, plan_builder._strength_rule(kb))
    aces = [d for d, p in _races(season, case) if p == "A"]
    out = []
    for w, mine, _templates in _strength_weeks(case, season, plan, kb):
        monday = date.fromisoformat(w["start"])
        if isinstance(stop, int) and any(
            0 <= (a - (monday + timedelta(days=i))).days <= stop for a in aces for i in range(7)
        ):
            continue  # the stop window takes some of the days: not a clean week for the rule
        hard_moments = [
            _day(s) for s in w["sessions"] if s.get("fixed") and s.get("load") == "hard"
        ]
        keys = sorted(
            day
            for day in {
                _day(s) for s in w["sessions"] if s.get("role") in KEY_ROLES and not s.get("fixed")
            }
            if all(abs((day - m).days) > 1 for m in hard_moments)
        )
        spaced: list[date] = []
        for day in keys:
            if not spaced or (day - spaced[-1]).days >= 2:
                spaced.append(day)
        on_key = [s for s in mine if _day(s) in keys]
        if len(on_key) < min(len(mine), len(spaced)):
            out.append(
                _fail(
                    "strength.after_key",
                    case,
                    w["start"],
                    f"{len(on_key)} of {len(mine)} strength sessions on a key session's day, "
                    f"{len(spaced)} possible",
                )
            )
    return out


def _limit_reaches(ctx, case, season, plan, kb) -> list[Failure]:
    """A limit whose reading is empty (#736) shows its text on each strength, core and swim
    session of the season (not a fixed moment), so it does not fade after the first weeks."""
    from vibesynergy.query import limits

    text = getattr(case, "limit", None)
    if not text:
        return []
    cue = limits.short(re.sub(r"\s+", " ", text).strip())
    out = []
    for w, s in _sessions(season):
        if s.get("fixed") or _family(s) not in limits.CUE_SPORTS:
            continue
        if cue not in str(s.get("description") or ""):
            out.append(
                _fail(
                    "limit.reaches_sessions",
                    case,
                    f"{w.get('week')}:{s['date']}",
                    f"a {s['sport']} session without the limit's text",
                )
            )
    return out


def _long_reaches(ctx, case, season, plan, kb) -> list[Failure]:
    """With a ``grow`` rule the session reaches ``to`` times the most its limits allow in a
    load week of the season (its standard phases and the method's own phase ids)."""
    from vibesynergy.query import plan_builder

    table = plan_builder.limits_table(kb, plan)
    if table is None:
        return []
    out = []
    loads = [w for w in season["weeks"] if w["kind"] == "load"]
    keys = sorted({k for w in loads for k in _keys(w, plan)} | {"default"})
    for sport in _sports(case):
        for role in ("long",):
            node = plan_builder._limit_node(table, sport, role, case.distance)  # pyright: ignore[reportPrivateUsage]
            rule = (node or {}).get("grow")
            if (
                not node
                or not isinstance(rule, dict)
                or not isinstance(rule.get("to"), (int, float))
            ):
                continue
            top = _top(node, [*keys, "base", "build", "peak"])
            if top is None:
                continue
            if sport == "swim" and any(w.get("left_out") for w in loads):
                continue  # swims left out for want of a pool (#256)
            want = min(top, top * float(rule["to"]) * _scale(case, sport))
            got = max(
                (s["minutes"] for w in loads for s in w["sessions"]
                 if _family(s) == sport and s.get("role") == role),
                default=0,
            )  # fmt: skip
            if got < want - ROUND_MIN:
                out.append(
                    _fail(
                        "long.reaches_distance",
                        case,
                        f"{sport} {role}",
                        f"longest {got} min, KB asks {want:.0f} min",
                        _named(season, "limits", "grow"),
                    )
                )
    return out


def _reach_nodes(table: Any, case: Any, sport: str, role: str, plan_builder: Any) -> Any:
    node = plan_builder._limit_node(table, sport, role, case.distance)  # pyright: ignore[reportPrivateUsage]
    rule = (node or {}).get("grow")
    if not node or not isinstance(rule, dict) or not (rule.get("weeks") or rule.get("phases")):
        return None
    return node


def _long_reaches_max(ctx, case, season, plan, kb) -> list[Failure]:
    """With a ``reach`` next to a ``grow`` rule, the long session reaches ``reach`` times the
    most its limits allow in a load week, before the taper (#732)."""
    from vibesynergy.query import plan_builder

    table = plan_builder.limits_table(kb, plan)
    if table is None:
        return []
    out = []
    loads = [w for w in season["weeks"] if w["kind"] == "load"]
    keys = sorted({k for w in loads for k in _keys(w, plan)} | {"default"})
    for sport in _sports(case):
        node = _reach_nodes(table, case, sport, "long", plan_builder)
        reach = (node or {}).get("reach")
        if node is None or isinstance(reach, bool) or not isinstance(reach, (int, float)):
            continue
        top = _top(node, [*keys, "base", "build", "peak"])
        if top is None:
            continue
        if sport == "swim" and any(w.get("left_out") for w in loads):
            continue  # swims left out for want of a pool (#256)
        want = min(top, top * float(reach) * _scale(case, sport))
        got = max(
            (_long_minutes(w, sport) or 0 for w in loads),
            default=0,
        )
        if got < want - ROUND_MIN:
            out.append(
                _fail(
                    "long.reaches_max",
                    case,
                    f"{sport} long",
                    f"longest {got} min, KB asks {want:.0f} min ({reach:.0%} of {top:.0f})",
                    _named(season, "limits", "grow"),
                )
            )
    return out


def _swim_sessions(season: dict[str, Any], phases: tuple[str, ...]):
    return [
        s
        for w in season["weeks"]
        if w["kind"] == "load" and w["phase"] in phases
        for s in w["sessions"]
        if s["sport"] == "swim" and not s.get("fixed")
    ]


def _swims_left_out(season: dict[str, Any], phases: tuple[str, ...]) -> bool:
    """Whether swims of these load weeks are left out for want of a pool (#256)."""
    return any(
        w.get("left_out") for w in season["weeks"] if w["kind"] == "load" and w["phase"] in phases
    )


def _swim_css_set(ctx, case, season, plan, kb) -> list[Failure]:
    """A season with swims in its build or peak load weeks has a CSS-pace set among them
    (#738): a ``swim_css`` session, whatever the method calls its role."""
    if "swim" not in _sports(case) or _swims_left_out(season, ("build", "peak")):
        return []
    swims = _swim_sessions(season, ("build", "peak"))
    if swims and not any(s.get("template") == "swim_css" for s in swims):
        return [_fail("swim.css_set", case, "build/peak", "no CSS-pace set in any swim week")]
    return []


def _longest_continuous(s: dict[str, Any]) -> float:
    from vibesynergy.query import workout_model

    best = 0.0
    for step in workout_model.parse_intervals(s.get("description")).steps:
        if step.get("kind") == "work" and step.get("distance_m"):
            best = max(best, float(step["distance_m"]))
    return best


def _swim_continuous(ctx, case, season, plan, kb) -> list[Failure]:
    """Before an open-water race (the KB's ``[open_water]`` ``applies``) a build or peak week
    has one continuous swim of the KB's ``continuous_m`` for the distance (#738)."""
    rule = kb.get("open_water") if isinstance(kb, dict) else None
    if not isinstance(rule, dict) or "swim" not in _sports(case):
        return []
    applies = (rule.get("applies") or {}).get(case.sport) or []
    wanted = (rule.get("continuous_m") or {}).get(case.distance)
    if case.distance not in applies or not isinstance(wanted, (int, float)):
        return []
    swims = _swim_sessions(season, ("build", "peak"))
    if not swims or _swims_left_out(season, ("build", "peak")):
        return []
    got = max((_longest_continuous(s) for s in swims), default=0.0)
    if got < wanted:
        return [
            _fail(
                "swim.continuous",
                case,
                "build/peak",
                f"longest continuous swim {got:.0f} m, KB asks {wanted:.0f} m",
            )
        ]
    return []


def endurance_streaks(season: dict[str, Any]) -> list[tuple[date, int]]:
    """The runs of days in a row with endurance training, as (first day, days): a session
    marked optional does not count (#785); a race day does, as the builder counts it."""
    trained = {
        date.fromisoformat(s["date"])
        for w in season["weeks"]
        for s in w["sessions"]
        if s["sport"] in ENDURANCE and not s.get("optional")
    }
    trained |= {date.fromisoformat(r["date"]) for w in season["weeks"] for r in w.get("races", ())}
    if season.get("race_date"):
        trained.add(date.fromisoformat(season["race_date"]))
    days = sorted(trained)
    runs: list[tuple[date, int]] = []
    for day in days:
        if runs and runs[-1][0] + timedelta(days=runs[-1][1]) == day:
            runs[-1] = (runs[-1][0], runs[-1][1] + 1)
        else:
            runs.append((day, 1))
    return runs


def _rest_streak(ctx, case, season, plan, kb) -> list[Failure]:
    """A run of days in a row with endurance training is at most the KB's
    ``[rest] max_streak_days`` (#785); the builder gives the weeks a day without it, or marks
    the shortest easy sessions of the run optional."""
    from vibesynergy.query import season_method

    limit = season_method.number(kb, "rest", "max_streak_days") if isinstance(kb, dict) else None
    if limit is None:
        return []
    return [
        _fail(
            "rest.streak",
            case,
            first.isoformat(),
            f"{n} days in a row with endurance training, KB allows {limit:.0f}",
        )
        for first, n in endurance_streaks(season)
        if n > limit
    ]


def _brick_grows(ctx, case, season, plan, kb) -> list[Failure]:
    """A brick run with a ``grow`` rule has at least the KB's build-up in each load week of
    its phases; the minutes are the template's, so a shortfall is named or a failure (#732).
    With the method's ``[brick_pair.<distance>]`` (BRICK-2) it also holds the valid ride+run
    pairs the rule asks for; only a valid pair counts, and a short count names what blocks
    it (#786)."""
    from vibesynergy.query import brick_pairs, plan_builder

    table = plan_builder.limits_table(kb, plan)
    if table is None:
        return []
    out = []
    pair = brick_pairs.rule(kb, case.distance) if case.sport == "triathlon" else None
    if pair is not None:
        valid, blocker = brick_pairs.count(season, pair)
        if valid < pair["count_min"]:
            out.append(
                _fail(
                    "brick.grows",
                    case,
                    season["weeks"][-1]["start"] if season["weeks"] else "",
                    f"{valid} valid ride+run pairs, KB asks {pair['count_min']:.0f}, "
                    f"blocked by {blocker}",
                    _named(season, "brick_pair"),
                )
            )
        elif valid > pair["count_max"]:
            out.append(
                _fail(
                    "brick.grows",
                    case,
                    season["weeks"][-1]["start"] if season["weeks"] else "",
                    f"{valid} valid ride+run pairs, KB allows {pair['count_max']:.0f}",
                )
            )
    frame = _long_frame(season)
    for sport in _sports(case):
        if _reach_nodes(table, case, sport, "brick", plan_builder) is None:
            continue
        for i, w in enumerate(frame):
            want = plan_builder.grow_target(
                table, sport, "brick", _keys(w, plan), case.distance, frame, i
            )
            found = [
                s["minutes"]
                for s in w["sessions"]
                if s.get("role") == "brick"
                and _family(s) == sport
                and not s.get("fixed")
                and not s.get("eased_for")
            ]
            if want is None or not found:
                continue
            if max(found) < want - 2 * ROUND_MIN:
                out.append(
                    _fail(
                        "brick.grows",
                        case,
                        w["start"],
                        f"{sport} brick {max(found)} min, KB build-up asks {want:.0f}",
                        _named(season, "limits", "grow", week=w["start"]),
                    )
                )
    return out


def _recent_floor(ctx, case, season, plan, kb) -> list[Failure]:
    """With the KB's ``[recent] sport_floor`` and a recent average per sport, each sport has
    at least that share of its average in the first load weeks, unless the entry names it
    (``recent_floor``, #732). Weeks with a race or a fixed moment of the sport are left out."""
    from vibesynergy.query import plan_builder

    info = season.get("start_point") or {}
    rule = plan_builder._floor_rule(kb)  # pyright: ignore[reportPrivateUsage]
    if rule is None or not info.get("used"):
        return []
    share, count = rule
    out = []
    seen = 0
    for w in _long_frame(season):
        if w["kind"] != "load" or w["segment"] != 0:
            continue
        if seen >= count:
            break
        seen += 1
        for sport in _sports(case):
            recent = (info.get("sports") or {}).get(sport)
            if not recent:
                continue
            want = float(recent) * 60 * share
            mine = [s for s in w["sessions"] if _family(s) == sport]
            if sport == "swim" and w.get("left_out"):
                continue  # for want of a pool (#256)
            if any(s.get("fixed") or s.get("eased_for") for s in mine):
                continue
            got = sum(s["minutes"] for s in mine)
            if got < want - 3 * ROUND_MIN:
                out.append(
                    _fail(
                        "sport.recent_floor",
                        case,
                        w["start"],
                        f"{sport} {got} min, recent average {float(recent) * 60:.0f} min, "
                        f"KB floor {want:.0f}",
                        _named(season, "recent_floor", "limits"),
                    )
                )
    return out


def _long_frame(season: dict[str, Any]) -> list[dict[str, Any]]:
    """The season's weeks with their segment (the weeks up to one race week), as the
    builder's ``grow_target`` reads them."""
    out, segment = [], 0
    for w in season["weeks"]:
        out.append({**w, "segment": segment})
        segment += 1 if w["kind"] == "race" else 0
    return out


def _long_minutes(w: dict[str, Any], sport: str) -> int | None:
    """The week's own long session of the sport (not a fixed moment, not eased for a race)."""
    found = [
        s["minutes"]
        for s in w["sessions"]
        if s.get("role") == "long"
        and _family(s) == sport
        and not s.get("fixed")
        and not s.get("eased_for")
    ]
    return max(found) if found else None


def _long_grows(ctx, case, season, plan, kb) -> list[Failure]:
    """The long session over the load weeks of a segment: never more than the KB's step
    (``grow.step``) above the longest one before it (or above its minimum), and never under
    the KB's build-up (``grow``) without a line in the entry for that week."""
    from vibesynergy.query import plan_builder

    table = plan_builder.limits_table(kb, plan)
    if table is None:
        return []
    out = []
    frame = _long_frame(season)
    for sport in _sports(case):
        node = plan_builder._limit_node(table, sport, "long", case.distance)  # pyright: ignore[reportPrivateUsage]
        if not node:
            continue
        step = plan_builder.grow_step(node)
        before: tuple[int, int] | None = None  # (segment, the longest one so far in it)
        for i, w in enumerate(frame):
            if w["kind"] != "load":
                continue
            minutes = _long_minutes(w, sport)
            if minutes is None:
                continue
            low = plan_builder._limit_value(node.get("min"), _keys(w, plan))  # pyright: ignore[reportPrivateUsage]
            if (
                step is not None
                and before is not None
                and minutes > max(before[1] + step, low or 0) + ROUND_MIN
            ):
                out.append(
                    _fail(
                        "long.step",
                        case,
                        w["start"],
                        f"{sport} long {before[1]} -> {minutes} min, KB step {step:.0f}",
                    )
                )
            before = (w["segment"], max(minutes, before[1] if before else 0))
            want = plan_builder.grow_target(
                table, sport, "long", _keys(w, plan), case.distance, frame, i, _scale(case, sport)
            )
            if want is not None and minutes < want - ROUND_MIN:
                named = _named(season, "grow", "limits", week=w["start"]) or any(
                    c.get("sport") == sport and c.get("role") == "long"
                    for c in w.get("checks") or []
                )
                if not named:
                    out.append(
                        _fail(
                            "long.grow_start",
                            case,
                            w["start"],
                            f"{sport} long {minutes} min, KB build-up asks {want:.0f}, no note",
                        )
                    )
    return out


def _hard_sessions(plan: Any, w: dict[str, Any]) -> list[dict[str, Any]]:
    rules = plan.data.get("hard_days") or {}
    strength = bool(rules.get("strength_counts"))
    return [
        s
        for s in w["sessions"]
        if s.get("load") == "hard"
        and not s.get("fixed")
        and s.get("role") != "test"
        and (s["sport"] not in LIGHT or (strength and s["sport"] == "strength"))
    ]


def _pinned_hard(w: dict[str, Any]) -> dict[date, str]:
    """The days of a week that a test (a hard one) or the athlete's own hard moment (a group
    session with intensity) makes hard, and which of the two it is (#784)."""
    out: dict[date, str] = {}
    for s in w["sessions"]:
        if s.get("load") != "hard" or s["sport"] in LIGHT:
            continue
        if s.get("role") == "test":
            out.setdefault(_day(s), "test")
        elif s.get("fixed"):
            out.setdefault(_day(s), "moment")
    return out


def _is_hard(ctx: Context, s: dict[str, Any]) -> bool:
    """Whether a session's work is hard: its load, and for a workout of a plan template the
    template's own rule."""
    if not _of_template(s):
        return s.get("load") == "hard"
    if ctx.template_hard is None:
        from vibesynergy.query import template_season

        ctx.template_hard = template_season.HardDays(ctx.engine, ctx.workout)
    return ctx.template_hard(s)


def _is_key(ctx: Context, s: dict[str, Any]) -> bool:
    """Whether a session is a key one; a template's short set at CSS pace is none."""
    return s.get("role") in KEY_ROLES and (not _of_template(s) or _is_hard(ctx, s))


def _template_season(season: dict[str, Any]) -> bool:
    return (season.get("builder") or {}).get("kind") == "template"


def _template_spacing(ctx: Context, case: Any, season: dict[str, Any]) -> list[Failure]:
    """The hard days of a plan from a template, over the weeks' ends too, as far apart as its
    article says (``hours_between``): a session that was moved can break that."""
    from vibesynergy.query import plan_templates

    hours = plan_templates.load(ctx.engine)["rules"]["hours_between"]
    gap = math.ceil(hours / 24)
    days = {_day(s) for w in season["weeks"] for s in _hard_day_sessions(ctx, w)}
    return [
        _fail("hard.spacing", case, b.isoformat(), f"{a} and {b}: under {gap} days")
        for a, b in pairwise(sorted(days))
        if (b - a).days < gap
    ]


def _hard(ctx, case, season, plan, kb) -> list[Failure]:
    from vibesynergy.query import plan_builder

    if _template_season(season):
        return _template_spacing(ctx, case, season)
    if plan is None:
        return []
    rules = plan.data.get("hard_days") or {}
    out = []
    for w in season["weeks"]:
        limit = plan.per_week(w["method_phase"], w["phase"], w["kind"], w.get("week_kind"))
        if limit is None:
            continue
        days = sorted({_day(s) for s in _hard_sessions(plan, w)})
        if len(days) > limit:
            out.append(
                _fail("hard.per_week", case, w["start"], f"{len(days)} hard days, method {limit}")
            )
        gap = 0 if w.get("week_kind") and limit > 2 else plan.min_gap_days
        # A hard test and the athlete's own hard moment are hard days too (#784): the
        # method's gap holds between them and the builder's own hard days.
        pinned = _pinned_hard(w)
        marked = sorted(
            [(d, "own") for d in days if d not in pinned] + [(d, k) for d, k in pinned.items()]
        )
        for (a, ka), (b, kb_) in pairwise(marked):
            if (b - a).days < gap and "own" in (ka, kb_):
                out.append(
                    _fail("hard.spacing", case, w["start"], f"{a} and {b}: under {gap} days")
                )
                break
        counts = bool(rules.get("race_counts"))
        # A hard test is a hard day, and with ``race_counts`` so is a race; an easy test (a
        # MAF test) is not. A recovery week may hold the method's ``recovery_tests`` (#290 F9).
        extra = {
            _day(s) for s in w["sessions"] if s.get("role") == "test" and s.get("load") == "hard"
        }
        races = {date.fromisoformat(r["date"]) for r in w["races"]} if counts else set()
        total = len(set(days) | extra | races)
        room = plan_builder.test_room(plan, w, 0)[0]
        if room is not None and days and room > limit:
            room = limit  # the extra room is for tests only
        # A race is the athlete's: it may fill the week, but nothing else on top.
        most = max(room if room is not None else limit, len(races))
        if total > most:
            what = "tests and races" if counts else "tests"
            out.append(
                _fail(
                    "hard.race_counts",
                    case,
                    w["start"],
                    f"{total} hard days with {what}, method {limit}",
                )
            )
    return out


def _before_race(ctx, case, season, plan, kb) -> list[Failure]:
    from vibesynergy.query import season_method

    out = []
    hard = {}
    for _w, s in _sessions(season):
        if _is_hard(ctx, s) and not s.get("fixed") and s["sport"] not in LIGHT:
            hard.setdefault(_day(s), s)
    for day, priority in _races(season, case):
        before = season_method.number(kb, "races", priority, "easy_days_before")
        days = int(before) if before is not None and priority != "A" else 1
        for k in range(1, days + 1):
            found = hard.get(day - timedelta(days=k))
            if found is not None:
                out.append(
                    _fail(
                        "hard.before_race",
                        case,
                        found["date"],
                        f"{found['name']} {k} day(s) before a {priority} race",
                    )
                )
    for _w, s in _sessions(season):
        if s.get("role") == "test":
            found = hard.get(_day(s) - timedelta(days=1))
            if found is not None:
                out.append(
                    _fail(
                        "hard.before_race",
                        case,
                        found["date"],
                        f"{found['name']} before a test",
                        severity=WARNING,
                    )
                )
    return out


def _test_long(ctx, case, season, plan, kb) -> list[Failure]:
    out = []
    for w in season["weeks"]:
        for t in (s for s in w["sessions"] if s.get("role") == "test"):
            same = [
                s
                for s in w["sessions"]
                if s is not t and s["date"] == t["date"] and s.get("role") == "long"
            ]
            if same:
                # A long session of another sport on a test day is doubtful, of the same
                # sport wrong.
                own = any(_family(s) == _family(t) for s in same)
                out.append(
                    _fail(
                        "test.not_with_long",
                        case,
                        t["date"],
                        f"{t['name']} with {same[0]['name']}",
                        severity=None if own else WARNING,
                    )
                )
    return out


def _test_spacing(ctx, case, season, plan, kb) -> list[Failure]:
    """Per sport the tests at least ``plan_builder.test_gap`` weeks apart (the season
    method's ``test_fresh_weeks`` within the method's ``every_weeks``), and each in a phase
    its ``[tests.<sport>] phases`` names (#290 F18, F21)."""
    from vibesynergy.query import plan_builder

    if plan is None:
        return []
    out = []
    for sport in _sports(case):
        test = plan.tests(sport)
        if test is None:
            continue
        gap, _ = plan_builder.test_gap(kb, test)
        phases = {str(p) for p in test.get("phases") or []}
        mine = [
            (w, s)
            for w in season["weeks"]
            for s in w["sessions"]
            if s.get("role") == "test" and _family(s) == sport
        ]
        for w, s in mine:
            if phases and not phases & {w.get("method_phase"), w.get("phase")}:
                out.append(
                    _fail("test.phases", case, s["date"], f"{s['name']} in {w.get('method_phase')}")
                )
        for (wa, _a), (wb, b) in pairwise(mine):
            weeks = (date.fromisoformat(wb["start"]) - date.fromisoformat(wa["start"])).days // 7
            if weeks < gap:
                out.append(
                    _fail(
                        "test.spacing",
                        case,
                        b["date"],
                        f"{sport} test {weeks} weeks after, KB {gap}",
                    )
                )
    return out


def _test_near_race(ctx, case, season, plan, kb) -> list[Failure]:
    """No test within the KB's ``[tests] race_buffer_days`` before or after a race of any
    priority (#735)."""
    from vibesynergy.query import plan_builder

    days = plan_builder.test_rules_kb(kb)["race_buffer_days"]
    if not days:
        return []
    races = [day for day, _p in _races(season, case)]
    out = []
    for _w, s in _sessions(season):
        if s.get("role") != "test" or s.get("fixed"):
            continue
        near = [abs((_day(s) - r).days) for r in races if abs((_day(s) - r).days) <= days]
        if near:
            out.append(
                _fail(
                    "test.near_race",
                    case,
                    s["date"],
                    f"{_family(s)} test {min(near)} days from a race, KB {days}",
                )
            )
    return out


def _test_before_long(ctx, case, season, plan, kb) -> list[Failure]:
    """In a load week no test within the KB's ``[tests] long_free_days`` before a long ride or
    run: the test tires the legs that session needs."""
    from vibesynergy.query import plan_builder

    days = plan_builder.test_rules_kb(kb)["long_free_days"]
    if not days:
        return []
    out = []
    for w in season["weeks"]:
        if w["kind"] != "load":
            continue
        longs = [
            s for s in w["sessions"] if s.get("role") == "long" and _family(s) in ("ride", "run")
        ]
        for t in w["sessions"]:
            if t.get("role") != "test" or t.get("fixed"):
                continue
            near = [s for s in longs if 0 < (_day(s) - _day(t)).days <= days]
            if near:
                first = min(near, key=_day)
                out.append(
                    _fail(
                        "test.before_long",
                        case,
                        t["date"],
                        f"{t['name']} {(_day(first) - _day(t)).days} days before "
                        f"{first['name']}, KB {days}",
                    )
                )
    return out


def _test_near_simulation(ctx, case, season, plan, kb) -> list[Failure]:
    """No test within the KB's ``[race_sim] test_free_before`` days before a race simulation
    or ``test_free_days`` after it."""
    from vibesynergy.query import plan_builder, race_profile

    before = plan_builder._sim_test_days(kb, "test_free_before") or 0  # pyright: ignore[reportPrivateUsage]
    after = plan_builder._sim_test_days(kb) or 0  # pyright: ignore[reportPrivateUsage]
    sessions = [s for _w, s in _sessions(season)]
    sims = sorted({date.fromisoformat(d) for d, _g in race_profile.simulations(sessions)})
    out = []
    for s in sessions:
        if s.get("role") != "test" or s.get("fixed"):
            continue
        near = [(_day(s) - d).days for d in sims if -before <= (_day(s) - d).days <= after]
        if near:
            gap = min(near, key=abs)
            side = "after" if gap > 0 else "before"
            out.append(
                _fail(
                    "test.near_simulation",
                    case,
                    s["date"],
                    f"{_family(s)} test {abs(gap)} days {side} a race simulation, "
                    f"KB {after if gap > 0 else before}",
                )
            )
    return out


def _test_per_week(ctx, case, season, plan, kb) -> list[Failure]:
    """A recovery week holds at most the KB's ``[tests] per_recovery_week`` tests (#735)."""
    from vibesynergy.query import plan_builder

    most = plan_builder.test_rules_kb(kb)["per_recovery_week"]
    if most is None:
        return []
    out = []
    for w in season["weeks"]:
        if w["kind"] != "recovery":
            continue
        tests = [s for s in w["sessions"] if s.get("role") == "test" and not s.get("fixed")]
        if len(tests) > most:
            out.append(_fail("test.per_week", case, w["start"], f"{len(tests)} tests, KB {most}"))
    return out


def _retest_due(ctx, case, season, plan, kb) -> list[Failure]:
    """A sport whose key sessions are in % of a threshold, with its tests on, has a test at
    least every ``[tests] retest_weeks`` weeks (plus ``retest_late_weeks``) in the load and
    recovery weeks of its test's phases (#735); counted from the start of the season."""
    from vibesynergy.query import plan_builder

    rules = plan_builder.test_rules_kb(kb)
    limit = rules["retest_weeks"]
    if plan is None or not limit or not case.settings().get("tests"):
        return []
    late = rules["retest_late_weeks"] or 0
    kit = case.settings().get("equipment")
    fitted = replace(ctx.workout, equipment=kit) if kit else None
    out = []
    for sport in _sports(case):
        test = plan.tests(sport)
        if test is None or plan.addon_mode("tests") == "excludes":
            continue
        phases = {str(p) for p in test.get("phases") or []}
        last, percent = 0, False
        for i, w in enumerate(season["weeks"]):
            mine = [s for s in w["sessions"] if s.get("role") == "test" and _family(s) == sport]
            # No test to miss in a week the athlete cannot do it (#256).
            undoable = (
                sport in ("ride", "swim")
                and len(
                    plan_builder._no_test(date.fromisoformat(w["start"]), fitted, test["template"])
                )
                == 7
            )
            if mine or undoable or (sport == "swim" and w.get("left_out")):
                last = i
                continue
            seen = percent  # the sport's key sessions in the weeks before this one
            percent = percent or sport in plan_builder.percent_key_sports(w["sessions"])
            if not seen or w["kind"] not in ("load", "recovery"):
                continue
            if phases and not phases & {w.get("method_phase"), w.get("phase")}:
                continue
            if i - last >= limit + late:
                # The builder names a test it had no room for (hours, hard days, a race).
                named = any(
                    c.get("role") == "test" and c.get("sport") == sport for c in w["checks"]
                ) or _named(season, "incomplete", "kb_rule_missing", week=w["start"])
                out.append(
                    _fail(
                        "test.retest_due",
                        case,
                        w["start"],
                        f"{sport}: {i - last} weeks without a test, KB {limit}",
                        named,
                    )
                )
                last = i
    return out


def _race_easy_days(ctx, case, season, plan, kb) -> list[Failure]:
    """No long, key or brick session, no test and no hard session on a B or C race's day
    or its easy days (``[races.<P>] easy_days_before`` / ``easy_days_after``, #290 F22)."""
    from vibesynergy.query import race_blocks, season_method, template_races

    sports: dict[date, set[Any]] = {}  # of the races of a day; None: not known
    for r in _case_races(case):
        sport = str(r.get("sport") or "").lower()
        own = template_races.SPORTS.get(sport, (race_blocks.sport_of(r),))
        sports.setdefault(r["date"], set()).update(own if sport else (None,))
    days: set[date] = set()
    wet: set[date] = set()  # of those days the ones around a race that may hold swimming
    for day, priority in _races(season, case):
        if priority not in ("B", "C"):
            continue
        before = season_method.number(kb, "races", priority, "easy_days_before") or 0
        after = season_method.number(kb, "races", priority, "easy_days_after") or 0
        around = {day + timedelta(days=k) for k in range(-int(before), int(after) + 1)}
        days |= around
        wet |= around if {"swim", None} & sports.get(day, {None}) else {day}
    three = {"swim", "ride", "run"} <= {s["sport"] for _w, s in _sessions(season)}
    out = []
    for _w, s in _sessions(season):
        if s.get("fixed") or s["sport"] in LIGHT or _day(s) not in days:
            continue
        role = s.get("role")
        # A triathlon template keeps its long swim before a ride or a run race: it is easy, and
        # one of the few without a stop (``triathlon_templates``).
        swim = three and _of_template(s) and (role, s["sport"]) == ("long", "swim")
        if swim and _day(s) not in wet and not _is_hard(ctx, s):
            continue
        eased = bool(s.get("eased_for")) and role in KEY_ROLES  # its easier template
        if role in ("long", "brick", "test") or (_is_key(ctx, s) and not eased) or _is_hard(ctx, s):
            out.append(
                _fail("race.easy_days", case, s["date"], f"{s['name']} ({role}) near a race")
            )
    return out


def _case_races(case: Any) -> list[dict[str, Any]]:
    """The case's B and C races as the builder reads them (``plan_audit.with_races``); a
    stored plan's case (``plan_checks``) carries its races from the calendar as they are."""
    stored = getattr(case, "season_races", None)
    if stored is not None:
        return list(stored)
    return [
        {
            "date": case.start + timedelta(days=7 * r.week + 6),
            "sport": r.sport,
            "distance_m": r.km * 1000 if r.km else None,
            "priority": r.priority,
        }
        for r in getattr(case, "races", ()) or ()
    ]


def _normal_days(season: dict[str, Any]) -> dict[str, tuple[int, int]]:
    """Per phase the most minutes and the most key sessions one day holds in a load week
    without a race: what a normal load day of that phase is."""
    out: dict[str, tuple[int, int]] = {}
    for w in season["weeks"]:
        if w["races"] or w["kind"] != "load":
            continue
        minutes: Counter = Counter()
        keys: Counter = Counter()
        for s in w["sessions"]:
            if s.get("fixed") or s["sport"] in LIGHT:
                continue
            minutes[s["date"]] += s["minutes"]
            keys[s["date"]] += s.get("role") in KEY_ROLES
        most = out.get(w["phase"], (0, 0))
        out[w["phase"]] = (
            max(most[0], max(minutes.values(), default=0)),
            max(most[1], max(keys.values(), default=0)),
        )
    return out


def _race_week_load(ctx, case, season, plan, kb) -> list[Failure]:
    """A B race's week loses volume, it does not crowd its other days (#290 F30): the
    planned minutes before the race within the week's hours (the KB's ``week_hours_share``
    already in them), nothing moved to another day for the race, and no day with more
    minutes or key sessions than a normal load day of the phase."""
    normal = _normal_days(season)
    out = []
    for w in season["weeks"]:
        b_races = [date.fromisoformat(r["date"]) for r in w["races"] if r.get("priority") == "B"]
        if not b_races:
            continue
        first = min(b_races)
        mine = [s for s in w["sessions"] if not s.get("fixed") and s["sport"] not in LIGHT]
        before = [s for s in w["sessions"] if _day(s) < first and _counted(case, s, w)]
        planned = sum(s["minutes"] for s in before)
        slack = ROUND_MIN * max(len(before), 1)
        if planned > w["hours"] * 60 + slack:
            out.append(
                _fail(
                    "race.week_load",
                    case,
                    w["start"],
                    f"{planned} min before the race for {w['hours'] * 60:.0f} min",
                )
            )
            continue
        moved = [s for s in mine if s.get("moved_for") == "race"]
        if moved:
            out.append(
                _fail("race.week_load", case, moved[0]["date"], f"{moved[0]['name']} moved for it")
            )
            continue
        most = normal.get(w["phase"])
        if most is None:
            continue
        minutes: Counter = Counter()
        keys: Counter = Counter()
        for s in mine:
            minutes[s["date"]] += s["minutes"]
            keys[s["date"]] += s.get("role") in KEY_ROLES and not s.get("eased_for")
        for day in sorted(minutes):
            if minutes[day] > most[0] + ROUND_MIN or keys[day] > max(most[1], 1):
                out.append(
                    _fail(
                        "race.week_load",
                        case,
                        day,
                        f"{minutes[day]} min, {keys[day]} key sessions; a normal day "
                        f"{most[0]} min, {most[1]} key",
                    )
                )
                break
    return out


def _race_own_load(ctx, case, season, plan, kb) -> list[Failure]:
    """A B or C race's own estimated time counts in its week's hours (#734): the week's
    hours for its sessions plus the race (at the KB's ``[races.<P>] race_load_share``, together
    at most ``race_load_max_share`` of the week's hours) fit the hours the week had before the
    race, after the B or C race's ``week_hours_share``. Without the rules or a race length
    there is nothing to hold it to. A stored week does not keep its hours before the race;
    they were at most the athlete's maximum (``race_budget``), so it is held to that."""
    from vibesynergy.query import season_method

    out = []
    for w in season["weeks"]:
        cut = 1.0
        for r in w["races"]:
            share = season_method.number(kb, "races", r["priority"], "week_hours_share")
            cut *= share if share else 1.0
        target = w.get("race_budget", _planned(w)) * cut
        own = 0.0
        cap = 1.0
        for r in w.get("race_load", ()):
            if r.get("priority") not in ("B", "C") or r.get("minutes") is None:
                continue
            load = season_method.number(kb, "races", r["priority"], "race_load_share")
            if load is None:
                continue
            own += r["minutes"] / 60 * load
            limit = season_method.number(kb, "races", r["priority"], "race_load_max_share")
            cap = min(cap, limit) if limit is not None else cap
        own = min(own, target * cap)
        if own <= 0:
            continue
        # The week's hours (what its sessions are built to) plus the race fit the week's hours
        # before the race; how close the sessions come to those hours is ``week.hours``.
        if w["hours"] + own > target + ROUND_HOURS + 0.01:
            out.append(
                _fail(
                    "week.race_load",
                    case,
                    w["start"],
                    f"{w['hours']} h for the sessions and {own:.2f} h of race in {target:.2f} h",
                )
            )
    return out


def _race_long_session(ctx, case, season, plan, kb) -> list[Failure]:
    """No long session of a sport in a week whose B or C race of that sport takes at least
    as long as that long session (#290 F31)."""
    from vibesynergy.query import plan_builder, race_blocks

    out = []
    for r in _case_races(case):
        minutes = plan_builder.race_minutes(r, kb)
        sport = race_blocks.sport_of(r)
        if minutes is None or sport is None:
            continue
        monday = r["date"] - timedelta(days=r["date"].weekday())
        for w in season["weeks"]:
            if w["start"] != monday.isoformat():
                continue
            for s in w["sessions"]:
                if (
                    s.get("role") == "long"
                    and not s.get("fixed")
                    and _family(s) == sport
                    and s["minutes"] <= minutes
                ):
                    out.append(
                        _fail(
                            "race.long_session",
                            case,
                            s["date"],
                            f"{s['name']} in the week of a {minutes:.0f}-min {sport} race",
                        )
                    )
    return out


def _race_recovery(ctx, case, season, plan, kb) -> list[Failure]:
    """No test and no key or hard session in the recovery days after a B or C race (the
    KB's ``[races.<P>] recovery_days`` by the race's length, #290 F32). A key session as
    its easier template is fine."""
    from vibesynergy.query import plan_builder

    days: set[date] = set()
    for r in _case_races(case):
        n = plan_builder.recovery_days(r, kb, set()) or 0
        days |= {r["date"] + timedelta(days=k) for k in range(1, n + 1)}
    out = []
    for _w, s in _sessions(season):
        if s.get("fixed") or s["sport"] in LIGHT or _day(s) not in days:
            continue
        role = s.get("role")
        if role == "test" or (_is_key(ctx, s) and not s.get("eased_for")) or _is_hard(ctx, s):
            seen = f"{s['name']} ({role}) after a race"
            out.append(_fail("race.recovery", case, s["date"], seen))
    # No strength in those days when the KB says so (#783).
    gym: set[date] = set()
    for r in _case_races(case):
        if plan_builder.recovery_strength_off(kb, r.get("priority")):
            n = plan_builder.recovery_days(r, kb, set()) or 0
            gym |= {r["date"] + timedelta(days=k) for k in range(1, n + 1)}
    for _w, s in _sessions(season):
        if s["sport"] == "strength" and not s.get("fixed") and _day(s) in gym:
            out.append(
                _fail("race.recovery", case, s["date"], f"{s['name']} (strength) after a race")
            )
    return out


def _b_races(season: dict[str, Any], case: Any, priorities: tuple[str, ...] = ("B",)):
    """(race, its week, the week after) for each race of those priorities in the case that
    has a week in the season and is not the one that closes it (that week is the race week
    itself)."""
    weeks = {w["start"]: w for w in season["weeks"]}
    for r in _case_races(case):
        if r.get("priority") not in priorities:
            continue
        monday = r["date"] - timedelta(days=r["date"].weekday())
        week = weeks.get(monday.isoformat())
        if week is None or week["kind"] == "race":
            continue
        yield r, week, weeks.get((monday + timedelta(days=7)).isoformat())


def _after_race(ctx, case, season, plan, kb) -> list[Failure]:
    """After a B or C race that takes longer than ``[races.<P>] recovery_week_over_minutes``
    the next week is a recovery week in the rhythm (a taper or race week is one already), and
    its long session of a sport is at most ``recovery_week_long_share`` of the longest long
    session of that sport before it (#730, #783)."""
    from vibesynergy.query import plan_builder, season_method

    out = []
    for r, _week, after in _b_races(season, case, ("B", "C")):
        priority = r["priority"]
        over = season_method.number(kb, "races", priority, "recovery_week_over_minutes")
        share = season_method.number(kb, "races", priority, "recovery_week_long_share")
        minutes = plan_builder.race_minutes(r, kb)
        if over is None or minutes is None or minutes <= over or after is None:
            continue
        if after["kind"] in ("taper", "race"):
            continue
        if after["kind"] != "recovery":
            out.append(
                _fail(
                    "rhythm.after_race",
                    case,
                    after["start"],
                    f"a {after['kind']} week after a {minutes:.0f}-min {priority} race",
                )
            )
            continue
        if share is None:
            continue
        longest: dict[str, int] = {}
        for w in season["weeks"]:
            if w["start"] >= after["start"]:
                break
            for s in w["sessions"]:
                if s.get("role") == "long" and not s.get("fixed"):
                    longest[_family(s)] = max(longest.get(_family(s), 0), s["minutes"])
        for s in after["sessions"]:
            cap = longest.get(_family(s), 0) * share
            if (
                s.get("role") == "long"
                and not s.get("fixed")
                and cap
                and s["minutes"] > cap + ROUND_MIN
            ):
                out.append(
                    _fail(
                        "rhythm.after_race",
                        case,
                        s["date"],
                        f"{s['name']} is {s['minutes']} min after a {priority} race, "
                        f"at most {cap:.0f}",
                    )
                )
    return out


def _b_race_shape(ctx, case, season, plan, kb) -> list[Failure]:
    """The week of a B race: per sport at most ``[races.B] sharpen_per_sport`` sharpening
    sessions (a key or hard session or a test, not eased for the race), and no hard strength
    session in the ``heavy_strength_days`` before the race, also when those start in the week
    before (#730)."""
    from vibesynergy.query import season_method

    sharpen = season_method.number(kb, "races", "B", "sharpen_per_sport")
    stop = season_method.number(kb, "races", "B", "heavy_strength_days")
    out = []
    weeks = {w["start"]: w for w in season["weeks"]}
    for r, week, _after in _b_races(season, case):
        counts: Counter = Counter()
        monday = date.fromisoformat(week["start"])
        before = weeks.get((monday - timedelta(days=7)).isoformat()) or {}
        gym = [s for s in before.get("sessions", ()) if s["sport"] == "strength"]
        for s in [*gym, *week["sessions"]]:
            if s.get("fixed"):
                continue
            if s["sport"] == "strength":
                days = (r["date"] - _day(s)).days
                if stop is not None and s.get("load") == "hard" and 0 <= days <= stop:
                    out.append(
                        _fail(
                            "week.b_race_shape",
                            case,
                            s["date"],
                            f"{s['name']} (strength) {days} days before a B race",
                        )
                    )
            elif (
                s["sport"] not in LIGHT
                and not s.get("eased_for")
                and (s.get("role") in (*KEY_ROLES, "test") or s.get("load") == "hard")
            ):
                counts[_family(s)] += 1
        for sport, n in sorted(counts.items()):
            if sharpen is not None and n > sharpen:
                out.append(
                    _fail(
                        "week.b_race_shape",
                        case,
                        week["start"],
                        f"{n} sharpening {sport} sessions in a B race week",
                    )
                )
    return out


def _endurance_once(ctx, case, season, plan, kb) -> list[Failure]:
    """One endurance session (easy, long, recovery) of a sport a day (#290 F23)."""
    from vibesynergy.query import plan_preferences

    out = []
    for w in season["weeks"]:
        seen = Counter(
            (s["date"], _family(s)) for s in w["sessions"] if plan_preferences.is_endurance(s)
        )
        for (day, sport), n in sorted(seen.items()):
            if n > 1:
                out.append(_fail("day.endurance_once", case, day, f"{n} {sport} sessions"))
    return out


def _multisport_whole(ctx, case, season, plan, kb) -> list[Failure]:
    """A planned multisport is one workout (#806): its parts on a day are numbered 1, 2, ...
    each once. A part that is gone (replaced, skipped) leaves a hole; a part twice is a double."""
    from vibesynergy.query import multisport

    out = []
    for w in season["weeks"]:
        groups: dict[tuple[str, str], list[int]] = {}
        for s in w["sessions"]:
            part = multisport.slot_part(s.get("slot"))
            if part is not None:
                groups.setdefault((s["date"], part[0]), []).append(part[1])
        for (day, _group), orders in sorted(groups.items()):
            if sorted(orders) != list(range(1, len(orders) + 1)):
                parts = ",".join(str(o) for o in sorted(orders))
                out.append(_fail("multisport.whole", case, day, f"parts {parts}"))
    return out


def _race_sim_matches(ctx, case, season, plan, kb) -> list[Failure]:
    """A planned multisport (a race simulation) of a triathlon takes its sport, terrain and
    intensity band from the KB's race profile of the format and distance (#786); a band that
    differs has a reason in the text."""
    from vibesynergy.query import race_profile

    if case.sport != "triathlon":
        return []
    found = race_profile.load(getattr(ctx, "engine", None))
    profile = race_profile.profile_for(found, "triathlon", case.distance)
    if profile is None:
        return []
    legs = (found.get("legs") or {}).get("triathlon") or []
    out = []
    sessions = [s for w in season["weeks"] for s in w["sessions"]]
    for (day, _group), parts in sorted(race_profile.simulations(sessions).items()):
        for seen in race_profile.mismatches(parts, profile, found, legs):
            out.append(_fail("race_sim.matches_race", case, day, seen))
    return out


def _hard_day_sessions(ctx: Context, w: dict[str, Any]) -> list[dict[str, Any]]:
    """The sessions of a week that make a day a hard one: key, hard or test, not the athlete's
    own fixed moments and not light ones (strength, mobility, core). The run of a template's
    brick goes with its ride: together they are one."""
    from vibesynergy.query import triathlon_templates as tt

    rides = {s["date"] for s in w["sessions"] if s.get("template") in (tt.RACE_RIDE, tt.PLAIN_RIDE)}
    return [
        s
        for s in w["sessions"]
        if s["sport"] not in LIGHT
        and not s.get("fixed")
        and not s.get("eased_for")
        and (_is_key(ctx, s) or s.get("role") == "test" or _is_hard(ctx, s))
        and not (_of_template(s) and s.get("role") == "brick" and s["date"] in rides)
    ]


def _one_hard(ctx, case, season, plan, kb) -> list[Failure]:
    """One hard session a day, whatever the sport (#740): the method counts hard days, so two
    hard sessions on one day (a brick of two hard parts, a hard swim next to a hard run) are
    two days' load on one."""
    out = []
    for w in season["weeks"]:
        hard = _hard_day_sessions(ctx, w)
        # The method's double day (#805) is one hard day: its pair counts once per sport.
        per_day = Counter(s["date"] for s in hard if not s.get("double"))
        per_day.update(
            day for day, _sport in {(s["date"], s["sport"]) for s in hard if s.get("double")}
        )
        # The athlete's own hard moment makes its day a hard one: a session of the plan on it
        # is a second hard one (#784).
        for day, kind in _pinned_hard(w).items():
            if kind == "moment" and day.isoformat() in per_day:
                per_day[day.isoformat()] += 1
        for day, n in sorted(per_day.items()):
            if n > 1:
                out.append(_fail("day.one_hard", case, day, f"{n} hard sessions"))
    return out


def _main_targets(s: dict[str, Any]) -> list[tuple[str, float, float]]:
    """The targets of a session's own work (not warm-up, cool-down or recovery steps) as
    (type, low, high); steps without a range are left out."""
    out = []
    for step, _times in _leaves(_steps(s).steps):
        target = step.get("target") or {}
        low, high = target.get("low"), target.get("high")
        if (
            step.get("kind") == "work"
            and target.get("type")
            and low is not None
            and high is not None
        ):
            out.append((str(target["type"]), float(low), float(high)))
    return out


def _work_targets(s: dict[str, Any]) -> set[Any]:
    """The different targets of a session's work steps; None for work without a range."""
    work = [step for step, _ in _leaves(_steps(s).steps) if step.get("kind") == "work"]
    targets = [step.get("target") or {} for step in work]
    return {(t["type"], t["low"], t["high"]) if t.get("low") is not None else None for t in targets}


def _same_target(
    easy: tuple[str, float, float], hard: tuple[str, float, float], hard_all: set[Any]
) -> bool:
    """Whether an easy session's target and one of a hard session (``hard_all``: all of that
    session's) share a range. Ranges that only touch (80-90 % and 90-100 %) do not. A target
    of one value (``Z2 HR``, ``90% LTHR``) has no width: it is shared by the same value, by a
    range around it and, for a zone, by a range of zones that names it. A hard session with
    other targets too, or work without one, may have easy work beside its hard work (easy
    kilometres around a tempo block): there the shared single value is that easy part, no
    contradiction."""
    (kind, al, ah), (other, bl, bh) = easy, hard
    if kind != other:
        return False
    if al < bh and bl < ah:
        return True
    if (al != ah and bl != bh) or len(hard_all) > 1:
        return False
    return (al, ah) == (bl, bh) or (kind.endswith("_zone") and al <= bh and bl <= ah)


def _pacing_consistent(ctx, case, season, plan, kb) -> list[Failure]:
    """Pacing across the sessions of one week (#740): an easy or recovery session's work and
    a hard session's work of the same sport, in the same kind of target (heart-rate zone,
    % of threshold, pace zone), do not share a range; the easy one would be the hard one."""
    out = []
    for w in season["weeks"]:
        by_sport: dict[str, dict[str, list[tuple[dict[str, Any], tuple[str, float, float]]]]] = {}
        for s in w["sessions"]:
            if s["sport"] not in ENDURANCE or s.get("fixed") or s.get("role") == "test":
                continue
            if s.get("load") not in ("easy", "hard") or s.get("eased_for"):
                continue
            side = by_sport.setdefault(_family(s), {"easy": [], "hard": []})[s["load"]]
            side += [(s, t) for t in _main_targets(s)]
        for sport, sides in sorted(by_sport.items()):
            clash = next(
                (
                    (e, h)
                    for e, easy_target in sides["easy"]
                    for h, hard_target in sides["hard"]
                    if _same_target(easy_target, hard_target, _work_targets(h))
                ),
                None,
            )
            if clash:
                easy, hard = clash
                out.append(
                    _fail(
                        "pacing.consistent",
                        case,
                        easy["date"],
                        f"{sport}: {easy['name']} and {hard['name']} share a target range",
                    )
                )
    return out


def _race_practice(ctx, case, season, plan, kb) -> list[Failure]:
    """A season with long sessions in its build or peak load weeks has a race-pace long
    session among them when the workout method has one for the race distance (#740): a
    two-part template of the sport with a ``race_pace`` step named after the distance (its
    cue asks for the race's fuelling too). The knowledge base has no table of fuelling sessions, so
    the check reads that marker only."""
    race = getattr(case, "distance", None)
    out = []
    for tid, values in sorted(ctx.workout.templates.items()):
        steps = values.get("steps")
        # A long session with a race-pace block: two parts, not a hard interval session.
        if not isinstance(steps, dict) or values.get("structure") != "two_part":
            continue
        if values.get("load") == "hard":
            continue
        if not any(
            isinstance(st, dict) and race in (st.get("race_pace") or []) for st in steps.values()
        ):
            continue
        if not {"build", "peak"} & set(values.get("phases") or ["build", "peak"]):
            continue
        from vibesynergy.query import workout_method

        sport = workout_method.template_sport(tid, values)
        if sport not in _sports(case):
            continue
        longs = [
            s
            for w in season["weeks"]
            if w["kind"] == "load" and w["phase"] in ("build", "peak")
            for s in w["sessions"]
            if s["sport"] == sport and s.get("role") == "long" and not s.get("fixed")
        ]
        if longs and not any(s.get("template") == tid for s in longs):
            out.append(
                _fail(
                    "long.race_practice",
                    case,
                    f"{sport} long",
                    f"no {tid} among {len(longs)} long {sport} sessions in build or peak",
                    severity=WARNING,
                )
            )
    return out


# The top intensity class per model (kb-shape: "Intensity keys per model").


def _in_top(step: dict[str, Any], load: Any, bounds: dict[str, Any]) -> bool:
    """Whether a work step is in the method's top class: its target reaching the method's
    bound for that kind of target (``[intensity_check.from]``). A step whose target the method
    gives no bound for, or that has none, takes its session's label: a ``hard`` session's work
    is the top class."""
    target = step.get("target") or {}
    kind = target.get("type")
    bound = bounds.get(kind) if isinstance(kind, str) else None
    reach = target.get("high", target.get("low"))
    if isinstance(bound, (int, float)) and isinstance(reach, (int, float)):
        return reach >= bound
    return load == "hard"


def _intensity_split(ctx, case, season, plan, kb) -> list[Failure]:
    """Per method phase over its load weeks: the share of the method's top class, measured as
    the method says (``[intensity_check]`` of its article, #811): which class, the unit (time or
    sessions), the denominator, and from which target a work step is in the top class. Warm-up,
    cool-down, recovery and rest are never top. Fixed moments are not planned by the builder and
    their intensity is not known: they stay out of the share and are shown apart. Only the top
    class is checked: a ``moderate`` session (a long run in Friel's base) may be low or middle."""
    if plan is None:
        return []
    table = plan.data.get("intensity") or {}
    check = plan.data.get("intensity_check") or {}
    top, tolerance = check.get("top"), table.get("tolerance")
    if not isinstance(top, str) or not isinstance(tolerance, (int, float)):
        return []
    unit = check.get("unit") or table.get("count") or "time"
    denominator = check.get("denominator") or ("sessions" if unit == "sessions" else "planned")
    bounds = check.get("from") or {}
    per_phase: dict[str, dict[str, float]] = {}
    for w in season["weeks"]:
        if w["kind"] != "load" or not w.get("intensity"):
            continue
        tally = per_phase.setdefault(
            w["method_phase"],
            {"top": 0.0, "rest": 0.0, "fixed": 0.0, "fixed_n": 0.0, "weeks": 0.0},
        )
        tally["weeks"] += 1
        for s in w["sessions"]:
            if s["sport"] not in ENDURANCE:
                continue
            if s.get("fixed"):
                tally["fixed"] += float(s.get("minutes") or 0)
                tally["fixed_n"] += 1.0
                continue
            load = s.get("load")
            leaves = _leaves(_steps(s).steps)
            if unit == "sessions":
                hit = any(
                    step.get("kind") == "work" and _in_top(step, load, bounds) for step, _ in leaves
                )
                tally["top" if hit else "rest"] += 1.0
                continue
            for step, times in leaves:
                work = step.get("kind") == "work"
                if denominator == "work" and not work:
                    continue
                cls = "top" if work and _in_top(step, load, bounds) else "rest"
                tally[cls] += _seconds(step, s["sport"]) * times
    out = []
    for phase, tally in per_phase.items():
        total = tally["top"] + tally["rest"]
        split = (plan.intensity(phase, plan.maps_to(phase), "load") or {}).get("split") or {}
        want = split.get(top)
        if not total or not isinstance(want, (int, float)):
            continue
        got = tally["top"] / total
        # What the fixed moments could add is unknown: the share is a range, and only a method
        # share outside it (and the tolerance) is a deviation. Per week a split in sessions
        # cannot be finer than one session.
        fixed = tally["fixed_n"] if unit == "sessions" else tally["fixed"] * 60.0
        low, high = tally["top"] / (total + fixed), (tally["top"] + fixed) / (total + fixed)
        allowed = tolerance
        if unit == "sessions":
            allowed = max(tolerance, tally["weeks"] / total)
        gap = max(low - want, want - high, 0.0)
        if gap > allowed:
            apart = f"; {tally['fixed']:.0f} min fixed, not counted" if tally["fixed"] else ""
            out.append(
                _fail(
                    "intensity.split",
                    case,
                    phase,
                    f"{top} {got:.0%} of {unit}, method {want:.0%} ± {allowed:.0%}{apart}",
                    deviation=gap,
                )
            )
    return out


def _rest_days(ctx, case, season, plan, kb) -> list[Failure]:
    out = []
    rest = set(case.rest_days)
    for _w, s in _sessions(season):
        # Mobility and core may go on a rest day when their placement asks for it (#126).
        if (
            not s.get("fixed")
            and s["sport"] not in ("mobility", "core")
            and _day(s).weekday() in rest
        ):
            out.append(_fail("days.rest", case, s["date"], f"{s['name']} on a rest day"))
            break
    return out


def _race_days(ctx, case, season, plan, kb) -> list[Failure]:
    out = []
    days = {d for d, _ in _races(season, case)}
    for _w, s in _sessions(season):
        if _day(s) in days and not s.get("fixed"):
            out.append(_fail("race.day_free", case, s["date"], f"{s['name']} on a race day"))
    return out


_MOMENT_FAMILIES = {"strength": ("strength", "core"), "core": ("strength", "core")}


def _event_session(
    sessions: list[dict[str, Any]], m: dict[str, Any], day: date, stamped: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The planned session that stands for an event's moment on ``day``: a stamped fixed
    one, else one of the event's sport (any session when the event's sport is not a known
    family). With several, the one nearest the moment's length; None when there is none."""
    from vibesynergy.query import fixed_events, plan

    sport = plan.family(fixed_events.SESSION_SPORT.get(m["kind"], "other"))
    families = _MOMENT_FAMILIES.get(sport or "", (sport,))
    mine = [
        s
        for s in sessions
        if s["date"] == day.isoformat()
        and ((s.get("fixed") and s in stamped) or sport is None or s["sport"] in families)
    ]
    if not mine:
        return None
    return min(mine, key=lambda s: abs(s["minutes"] - m["minutes"]))


def _fixed(ctx, case, season, plan, kb) -> list[Failure]:
    from vibesynergy.query import plan_builder

    out = []
    for m in case.fixed:
        for w in season["weeks"]:
            monday = date.fromisoformat(w["start"])
            day = monday + timedelta(days=m["day"])
            if not plan_builder.in_week(m, monday):
                continue  # a moment from an event is for its own date only (#424)
            present = [s for s in w["sessions"] if s.get("fixed") and m["name"] in s["name"]]
            if m["frequency"] == "optional":
                if present:
                    out.append(
                        _fail("fixed.optional_empty", case, w["start"], f"{m['name']} planned")
                    )
                    break
                moved = [
                    s for s in w["sessions"] if s.get("eased_for") in ("fixed", "fixed_single")
                ]
                if moved and not any(f["frequency"] != "optional" for f in case.fixed):
                    out.append(
                        _fail("fixed.optional_empty", case, w["start"], "a session eased for it")
                    )
                    break
                continue
            if w["kind"] == "race" or any(date.fromisoformat(r["date"]) == day for r in w["races"]):
                continue
            if m["frequency"] == "biweekly":
                first = date.fromisoformat(m["start"])
                first -= timedelta(days=first.weekday())
                if ((monday - first).days // 7) % 2:
                    continue
            if m.get("event_id"):
                # A moment that lives as an event (#450): the event has its occurrence on
                # this day, so any planned session of its sport that day is the moment (the
                # one made for it, or a stamped one), at about its length.
                found = _event_session(w["sessions"], m, day, present)
                if found is None:
                    out.append(
                        _fail("fixed.honoured", case, w["start"], f"{m['name']} not on its day")
                    )
                    break
                present = [found]
            elif not present or present[0]["date"] != day.isoformat():
                out.append(_fail("fixed.honoured", case, w["start"], f"{m['name']} not on its day"))
                break
            if abs(present[0]["minutes"] - m["minutes"]) > ROUND_MIN:
                out.append(
                    _fail(
                        "fixed.honoured",
                        case,
                        w["start"],
                        f"{m['name']} {present[0]['minutes']} min for {m['minutes']} min",
                    )
                )
                break
    return out


def _event_exists(ctx, case, season, plan, kb) -> list[Failure]:
    """A fixed-moment session carries its event's key (``event:<id>``, an occurrence id for
    a date of a repeating event); the event must be one the case has: the audit makes one
    repeating event per fixed moment, ``audit-fixed-<n>`` (#751)."""
    from vibesynergy.query import plan_week_hours, race_series

    keys = {plan_week_hours.moment_key(m) for m in case.fixed}
    events = {f"audit-fixed-{n}" for n in range(len(case.fixed))}
    out = []
    for w, s in _sessions(season):
        stamp = s.get("moment") or ""
        if not (s.get("fixed") and stamp.startswith("event:")) or stamp in keys:
            continue
        if race_series.split_id(stamp[len("event:") :])[0] not in events:
            out.append(_fail("fixed.event_exists", case, w["start"], f"{s['name']} has no event"))
            break
    return out


# Why a day preference was not met (``plan_preferences`` ``why``): a hard limit of the athlete's
# own week (a rest day, a race or a day not available, a fixed moment) wins over a preference;
# anything else is a soft one (the method's spacing and hard-day rules, the week's pattern).
HARD_LIMITS = ("rest", "blocked", "fixed")


def _prefs(ctx, case, season, plan, kb) -> list[Failure]:
    """A session off its preferred days is fine when a hard limit of the athlete's week kept it
    there and the plan's notes say so. When a soft limit (the method's own rules) made the
    preference give way, that is a warning naming it. No note for that week and preference is
    an error (#811)."""
    from vibesynergy.query import plan_preferences

    prefs = plan_preferences.stored(case.settings())
    if not prefs:
        return []
    notes = [n for n in season.get("notes") or [] if n.get("kind") == "preference"]
    named = _named(season, "preference", "preferences")
    out: list[Failure] = []
    done: set[str] = set()
    for w, s in _sessions(season):
        found = plan_preferences.wanted(s, prefs)
        if not found or _day(s).weekday() in found[0]:
            continue
        key = found[1]
        mine = [
            n for n in notes if n.get("preference") == key and w["start"] in (n.get("weeks") or [])
        ]
        why = str(mine[0].get("why")) if mine else None
        if why in HARD_LIMITS or key in done:
            continue
        done.add(key)
        text = f"{s['name']} not on {key} {found[0]}"
        if why is not None:
            out.append(
                _fail(
                    "prefs.honoured",
                    case,
                    s["date"],
                    f"{text}; gave way to {why}",
                    severity=WARNING,
                )
            )
        else:
            out.append(_fail("prefs.honoured", case, s["date"], text, named))
    return out


def _key_day(ctx, case, season, plan, kb) -> list[Failure]:
    """A key session keeps to its sport's own days (#290 F33): not on the day of another
    sport's long session nor the day after a long session while another of the sport's
    chosen days (``<sport>_days``; since #335 only the swim days) is free: not a rest day, no
    key, long, brick, test or hard session on it, not the day after a long session, and the
    method's hard-day spacing kept. Weeks with a race are left to the race rules."""
    from vibesynergy.query import plan_builder, plan_preferences

    settings = case.settings()
    prefs = plan_preferences.stored(settings)
    if not prefs:
        return []
    off = set(plan_builder.rest_days(settings))
    gap = max(plan.min_gap_days if plan is not None else 1, 1)
    out = []
    for w in season["weeks"]:
        if w["races"] or w["kind"] in ("race", "taper"):
            continue
        monday = date.fromisoformat(w["start"])
        mine = [s for s in w["sessions"] if not s.get("fixed") and s["sport"] not in LIGHT]
        longs = [_day(s) for s in mine if s.get("role") == "long"]
        heavy = [
            s
            for s in mine
            if s.get("role") in (*KEY_ROLES, "long", "brick", "test") or s.get("load") == "hard"
        ]
        for k in mine:
            if k.get("role") not in KEY_ROLES or k.get("eased_for"):
                continue
            sport, day = _family(k), _day(k)
            poor = (
                any(_day(s) == day and _family(s) != sport for s in mine if s.get("role") == "long")
                or (day - timedelta(days=1)) in longs
            )
            own = prefs.get(f"{sport}_days") or []
            if not poor or not own:
                continue
            hard = [_day(s) for s in heavy if s is not k]
            free = [
                d
                for d in own
                if d not in off
                and (here := monday + timedelta(days=d)) != day
                and here not in hard
                and here - timedelta(days=1) not in longs
                and all(abs((here - h).days) >= gap for h in hard if h != here)
            ]
            if free:
                out.append(
                    _fail(
                        "prefs.key_day",
                        case,
                        k["date"],
                        f"{k['name']} next to a long session; free {sport} days {free}",
                    )
                )
                break
    return out


def _blocks(ctx, case, season, plan, kb) -> list[Failure]:
    """A race block's sizable session (its template takes a scale, not minutes) at its
    template's own length: the dose's minutes did not size it (#254, #285)."""
    from vibesynergy.query import workout_library

    out = []
    for _w, s in _sessions(season):
        if not s.get("block") or s["sport"] not in ENDURANCE:
            continue
        template = s["template"]
        if "minutes" in workout_library.defaults(template, ctx.workout):
            continue
        own = workout_library.defaults(template, ctx.workout)
        params = s.get("params") or {}
        if workout_library.sizable(template, ctx.workout) and {
            k: params.get(k) for k in own if k != "week"
        } == {k: v for k, v in own.items() if k != "week"}:
            out.append(
                _fail(
                    "block.sized",
                    case,
                    s["date"],
                    f"{s['name']} at its template's own {s['minutes']} min",
                )
            )
            break
    for m in case.fixed:
        if m["kind"] not in ("swim", "open_water") or m["frequency"] == "optional":
            continue
        for _w, s in _sessions(season):
            if (
                s.get("fixed")
                and m["name"] in s["name"]
                and abs(s["minutes"] - m["minutes"]) > ROUND_MIN
            ):
                out.append(
                    _fail(
                        "block.sized",
                        case,
                        s["date"],
                        f"fixed swim {s['minutes']} min for {m['minutes']} min",
                    )
                )
                break
    return out


def _work_seconds(s: dict[str, Any]) -> float:
    return sum(
        _seconds(step, s["sport"]) * times
        for step, times in _leaves(_steps(s).steps)
        if step.get("kind") == "work"
    )


def _progression(ctx, case, season, plan, kb) -> list[Failure]:
    series: dict[tuple[str, str, str], list[tuple[str, str, float]]] = {}
    for w in season["weeks"]:
        if w["kind"] != "load":
            continue
        for s in w["sessions"]:
            if s.get("role") in KEY_ROLES and not s.get("eased_for"):
                key = (w.get("method_phase") or w["phase"], s["sport"], s["role"])
                series.setdefault(key, []).append((w["start"], s["template"], _work_seconds(s)))
    for (phase, sport, role), rows in series.items():
        for (_d1, t1, a), (d2, t2, b) in pairwise(rows):
            if t1 == t2 and b < a - 60:
                return [
                    _fail(
                        "workout.progression",
                        case,
                        d2,
                        f"{sport} {role} in {phase}: work {a / 60:.0f} to {b / 60:.0f} min",
                    )
                ]
    return []


def _work_signature(s: dict[str, Any]) -> tuple[Any, ...]:
    """What a key session asks of the athlete: its work time and the time at each target of its
    work steps (a longer block at race pace asks more in the same session). Progression is a
    change in it from week to week; wording and warm-up do not count."""
    at: dict[tuple[str, Any, Any], float] = {}
    for step, times in _leaves(_steps(s).steps):
        if step.get("kind") == "work" and (t := step.get("target") or {}):
            key = (str(t.get("type")), t.get("low"), t.get("high"))
            at[key] = at.get(key, 0.0) + _seconds(step, s["sport"]) * times
    targets = sorted((key, round(seconds)) for key, seconds in at.items())
    return (round(_work_seconds(s)), tuple(targets))


def _variety(ctx, case, season, plan, kb) -> list[Failure]:
    """A key session that asks the same work in every load week of a phase longer than the
    method's cycle does not progress (#811). A method that repeats its key sessions on purpose
    says so (``[variety] repeat = true``); the check then has nothing to say."""
    from vibesynergy.query import plan_methods

    if plan is None or (plan.data.get("variety") or {}).get("repeat") is True:
        return []
    cycle = plan_methods.CYCLE.get(plan.rhythm_for(case.rhythm)) or 0
    if not cycle:
        return []
    series: dict[tuple[str, str, str], list[tuple[Any, ...]]] = {}
    for w in season["weeks"]:
        if w["kind"] != "load":
            continue
        for s in w["sessions"]:
            if s.get("role") in KEY_ROLES and not s.get("eased_for"):
                key = (w.get("method_phase") or w["phase"], s["sport"], s["role"])
                series.setdefault(key, []).append(_work_signature(s))
    for (phase, sport, role), signs in series.items():
        if len(signs) > cycle and len(set(signs)) == 1:
            return [
                _fail(
                    "workout.variety",
                    case,
                    phase,
                    f"{sport} {role} asks the same work in all {len(signs)} load weeks",
                )
            ]
    return []


# The season and week checks, each ``fn(ctx, case, season, plan, kb) -> [Failure]``, in the
# order ``check`` runs them; ``plan_checks`` runs the same ones on a stored plan (#382).
SEASON_CHECKS = (
    _input_named,
    _phase_order,
    _phase_weeks,
    _recovery,
    _taper,
    _ramp,
    _hours,
    _note_matches,
    _hours_fields,
    _complete,
    _limits,
    _strength_dose,
    _strength_stop,
    _strength_after_key,
    _limit_reaches,
    _long_reaches,
    _long_reaches_max,
    _swim_css_set,
    _swim_continuous,
    _rest_streak,
    _brick_grows,
    _recent_floor,
    _long_grows,
    _hard,
    _before_race,
    _test_long,
    _test_spacing,
    _test_near_race,
    _test_before_long,
    _test_near_simulation,
    _test_per_week,
    _retest_due,
    _race_easy_days,
    _race_week_load,
    _race_own_load,
    _race_long_session,
    _race_recovery,
    _after_race,
    _b_race_shape,
    _endurance_once,
    _multisport_whole,
    _race_sim_matches,
    _one_hard,
    _pacing_consistent,
    _race_practice,
    _intensity_split,
    _rest_days,
    _race_days,
    _fixed,
    _event_exists,
    _prefs,
    _key_day,
    _blocks,
    _progression,
    _variety,
)
# What holds whichever builder made the season (``plan_checks.ANY_BUILDER``).
ANY_BUILDER = (
    _tight_named,
    _endurance_once,
    _one_hard,
    _rest_days,
    _event_exists,
    _before_race,
    _hard,
    _multisport_whole,
    _race_days,
    _race_easy_days,
    _race_recovery,
    _rest_streak,
    _test_before_long,
    _test_near_race,
    _test_long,
)


# --- workouts -----------------------------------------------------------------------------------

_TARGETS = {
    "run": {"hr_zone", "pct_lthr", "pct_pace", "pace_zone", "none"},
    "ride": {"pct_ftp", "pct_lthr", "hr_zone", "none"},
    "swim": {"pace_zone", "none"},
}


def _zones(kind: str, sport: str) -> set[int]:
    from vibesynergy.query import thresholds

    if kind == "hr_zone":
        found = thresholds.hr_zones(sport, WATCH_VALUES["lthr"], WATCH_VALUES["max_hr"])
    else:
        found = thresholds.pace_zones(sport, WATCH_VALUES["threshold_pace"])
    return {int(z["zone"]) for z in found}


def _workouts(ctx: Context, case: Any, season: dict[str, Any]) -> list[Failure]:
    """The workout invariants, once per distinct session text (they depend on it alone)."""
    out: list[Failure] = []
    seen: set[tuple[str, str]] = set()
    reported: set[str] = set()
    for _w, s in _sessions(season):
        key = (s.get("name") or "", s.get("description") or "")
        if key in seen:
            continue
        seen.add(key)
        for f in _workout(ctx, case, s):
            if f.invariant not in reported:  # one example per invariant and case
                reported.add(f.invariant)
                out.append(f)
    return out


def workout_failures(ctx: Context, case: Any, s: dict[str, Any]) -> list[Failure]:
    """Every workout invariant for one session (``plan_checks`` reports each session)."""
    return _workout(ctx, case, s)


def _workout(ctx: Context, case: Any, s: dict[str, Any]) -> list[Failure]:
    from vibesynergy.query import (
        garmin_strength,
        plan_lint,
        self_contained,
        workout_library,
        workout_model,
    )

    out: list[Failure] = []
    where = f"{s['date']} {s.get('name')}"
    parsed = _steps(s)
    text = "\n".join([parsed.intro, *self_contained.cues(parsed.steps)])
    if self_contained.references(text):
        out.append(_fail("workout.self_contained", case, where, self_contained.references(text)[0]))
    # One check with the plan writes' refusal and the delivery (#445).
    gap = garmin_strength.watch_gap(s["sport"], s.get("description"))
    if s["sport"] in garmin_strength.BLOCK_FAMILIES:
        try:
            garmin_strength.check_description(s.get("description"))
            if gap:
                out.append(_fail("workout.watch", case, where, gap[:200]))
        except ValueError as exc:
            out.append(_fail("workout.watch", case, where, str(exc)[:200]))
        return out
    if s.get("fixed") or s["sport"] not in ENDURANCE:
        return out
    sport = s["sport"]
    if parsed.unparsed or gap:
        out.append(
            _fail(
                "workout.parses",
                case,
                where,
                f"unparsed: {parsed.unparsed[:2]}" if parsed.unparsed else "no steps",
            )
        )
        return out
    empty = workout_library.without_length(parsed.steps)
    if empty:
        out.append(_fail("workout.step_length", case, where, f"no length: {empty[0]}"[:200]))
        return out
    seconds, _metres = workout_model.planned_totals(parsed.steps, swim=sport == "swim")
    timed = workout_model.total_seconds(parsed.steps)
    if seconds is None and timed / 60 - s["minutes"] > 1:
        seconds = timed  # steps in distance beside them: the timed ones alone are too long
    if seconds is not None and abs(seconds / 60 - s["minutes"]) > 1:
        out.append(
            _fail(
                "workout.adds_up", case, where, f"steps {seconds / 60:.0f} min, plan {s['minutes']}"
            )
        )
    if sport == "swim":
        out += _swim_zone_pace(case, s, parsed.steps, where)
        out += _swim_text_pace(case, parsed.steps, where)
    stated = plan_lint.name_minutes(s.get("name"))
    if re.search(r"\d[.,]\d+\s*'", s.get("name") or ""):
        stated = None  # "8x2.5'": a part, which plan_lint.name_minutes reads as 5'
    if stated is not None and abs(stated - s["minutes"]) * 60 > plan_lint.NAME_SLACK_S:
        out.append(
            _fail(
                "workout.adds_up",
                case,
                where,
                f"name says {stated}', plan {s['minutes']}'",
                severity=WARNING,
            )
        )
    if sport == "swim":
        out += _name_metres(case, s, parsed.steps, where)
    structure = _method_of(ctx, s).values(s.get("template") or "").get("structure")
    out += _structure(case, s, parsed.steps, where, strides=structure == "strides")
    out += _reps(ctx, case, s, parsed.steps, where)
    out += _targets(case, sport, parsed.steps, where, _of_template(s))
    out += _watch(ctx, case, s, parsed, where)
    out += _texts(ctx, case, s, where)
    return out


def _structure(
    case: Any, s: dict[str, Any], steps: list[dict[str, Any]], where: str, strides: bool = False
) -> list[Failure]:
    out = []
    kinds = [step["kind"] for step in steps]
    if "repeat" in kinds and s.get("load") in ("moderate", "hard"):
        first, last = kinds.index("repeat"), len(kinds) - 1 - kinds[::-1].index("repeat")
        if "warmup" not in kinds[:first]:
            out.append(_fail("workout.structure", case, where, "intervals without a warm-up"))
        elif "cooldown" not in kinds[last:]:
            out.append(_fail("workout.structure", case, where, "intervals without a cool-down"))
    if s.get("load") == "hard":
        work = [st for st, _ in _leaves(steps) if st["kind"] == "work"]
        warm = [st for st, _ in _leaves(steps) if st["kind"] == "warmup"]
        kinds = {(st.get("target") or {}).get("type") for st in [*work, *warm]}
        if (
            work
            and warm
            and len(kinds) == 1
            and None not in kinds
            and _level(max(work, key=_level)) <= _level(warm[0])
        ):
            out.append(_fail("workout.intensity", case, where, "hard, but no work above warm-up"))
    if (
        not strides
        and s.get("load") == "easy"
        and s.get("role") not in (None, "test")
        and any(
            st["kind"] == "repeat" and any(x["kind"] == "recovery" for x in st["steps"])
            for st in steps
        )
    ):
        out.append(_fail("workout.intensity", case, where, "an easy session with intervals"))
    return out


def _swim_zone_pace(case: Any, s: dict[str, Any], steps: list[dict[str, Any]], where: str):
    """A swim's minutes against its steps worked out apart from ``workout_model``: each
    distance at the pace of its zone (the middle of the zone's edges in % of CSS speed,
    ``thresholds.SWIM_PACE_PCT``) from the CSS pace in use, plus the timed steps."""
    from vibesynergy.query import thresholds, workout_model

    edges = [1 / p for p in thresholds.SWIM_PACE_PCT]

    def pace(step: dict[str, Any]) -> float:
        target = step.get("target") or {}
        zone = (target["low"] + target["high"]) / 2 if target.get("type") == "pace_zone" else 2
        z = min(max(round(zone), 1), len(edges) + 1)
        if z == 1:
            share = edges[0] + (edges[0] - edges[1]) / 2
        elif z == len(edges) + 1:
            share = edges[-1] - (edges[-2] - edges[-1]) / 2
        else:
            share = (edges[z - 2] + edges[z - 1]) / 2
        return workout_model.swim_css() * share

    total = 0.0
    for step, times in _leaves(steps):
        if step.get("distance_m") and not step.get("duration_s"):
            total += times * float(step["distance_m"]) / 100 * pace(step)
        else:
            total += times * float(step.get("duration_s") or 0)
    if abs(total / 60 - s["minutes"]) > 1:
        return [
            _fail(
                "swim.zone_pace",
                case,
                where,
                f"zone paces give {total / 60:.0f} min, plan {s['minutes']}",
            )
        ]
    return []


_NAME_METRES = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s?(k?)m\b", re.IGNORECASE)


def _name_metres(case: Any, s: dict[str, Any], steps: list[dict[str, Any]], where: str):
    """A distance in a swim's name is its total, one of its steps or one repeat block."""
    from vibesynergy.query import workout_model

    found = _NAME_METRES.findall(s.get("name") or "")
    if len(found) != 1:
        return []
    number, kilo = found[0]
    said = float(number.replace(",", ".")) * (1000 if kilo else 1)
    total = workout_model.total_metres(steps)
    parts = [total]
    for step, times in _leaves(steps):
        metres = float(step.get("distance_m") or 0)
        parts += [metres, metres * times]
    if not total or any(abs(said - p) < 1 for p in parts):
        return []
    return [
        _fail(
            "workout.adds_up",
            case,
            where,
            f"name says {said:.0f} m, steps {total:.0f} m",
            severity=WARNING,
        )
    ]


_CSS_TEXT = re.compile(r"CSS\s*\+(\d+)(?:\s*-\s*(\d+))?\s*s/100\s*m")


def _swim_text_pace(case: Any, steps: list[dict[str, Any]], where: str) -> list[Failure]:
    """A swim step whose text says ``CSS +6 s/100 m`` has a zone whose pace holds that
    (#782): text and target are one pace. The zone's edges are those of ``thresholds``."""
    from vibesynergy.query import thresholds, workout_model

    edges = [1 / p for p in thresholds.SWIM_PACE_PCT]
    css = workout_model.swim_css()
    out: list[Failure] = []
    for step, _times in _leaves(steps):
        target = step.get("target") or {}
        found = _CSS_TEXT.search(step.get("cue") or "")
        if not found or target.get("type") != "pace_zone":
            continue
        zone = round((float(target["low"]) + float(target["high"])) / 2)
        if not 2 <= zone <= len(edges):
            continue
        low = (edges[zone - 1] - 1) * css
        high = (edges[zone - 2] - 1) * css
        said = [int(found.group(1)), int(found.group(2) or found.group(1))]
        if said[0] < low - 1 or said[1] > high + 1:
            out.append(
                _fail(
                    "swim.text_pace",
                    case,
                    where,
                    f"text says CSS +{found.group(1)}"
                    + (f"-{found.group(2)}" if found.group(2) else "")
                    + f" s, zone {zone} is +{low:.0f}-{high:.0f} s",
                )
            )
    return out


def _level(step: dict[str, Any]) -> float:
    target = step.get("target") or {}
    return float(target.get("high") or 0)


def _reps(
    ctx: Context, case: Any, s: dict[str, Any], steps: list[dict[str, Any]], where: str
) -> list[Failure]:
    """Repeats within the template's ``scale`` (or its own count), and work:rest within a
    factor two of the template's own ratio at its default parameters."""
    from vibesynergy.query import workout_library, workout_model

    out: list[Failure] = []
    template = s.get("template")
    method = _method_of(ctx, s)
    if not template or template == "fixed" or workout_library.template(template, method) is None:
        return out
    values = method.values(template)
    scale = values.get("scale") if isinstance(values.get("scale"), dict) else None
    params = values.get("params") or {}
    repeats = [st for st in steps if st["kind"] == "repeat"]
    if scale and scale.get("param") in ("reps", "sets") and repeats:
        n = max(int(r["times"]) for r in repeats)
        if not int(scale["min"]) <= n <= int(scale["max"]):
            out.append(
                _fail(
                    "workout.reps_sane",
                    case,
                    where,
                    f"{n} repeats, scale {scale['min']}-{scale['max']}",
                )
            )
    elif "reps" in params and repeats and not scale:
        n = max(int(r["times"]) for r in repeats)
        if n != int(params["reps"]) and n > 2 * int(params["reps"]):
            out.append(
                _fail("workout.reps_sane", case, where, f"{n} repeats, template {params['reps']}")
            )
    try:
        own = workout_library.render(template, "nl", method)
    except ValueError:
        return out
    ref = _ratio(workout_model.parse_intervals(own["text"]).steps, s["sport"])
    got = _ratio(steps, s["sport"])
    if ref and got and not ref / 2 <= got <= ref * 2:
        out.append(
            _fail("workout.reps_sane", case, where, f"work:rest {got:.2f}, template {ref:.2f}")
        )
    return out


def _ratio(steps: list[dict[str, Any]], sport: str) -> float | None:
    for st in steps:
        if st["kind"] != "repeat":
            continue
        work = sum(_seconds(x, sport) for x in st["steps"] if x["kind"] == "work")
        rest = sum(_seconds(x, sport) for x in st["steps"] if x["kind"] in ("recovery", "rest"))
        if work and rest:
            return work / rest
    return None


def _of_template(s: dict[str, Any]) -> bool:
    """Whether a plan template made the session's workout; only such a run is in power."""
    from vibesynergy.query import template_season

    return isinstance(s.get(template_season.MEASURED), dict)


def _targets(
    case: Any, sport: str, steps: list[dict[str, Any]], where: str, of_template: bool = False
) -> list[Failure]:
    out = []
    for step, _ in _leaves(steps):
        target = step.get("target")
        if not target:
            continue
        kind = target.get("type")
        if kind not in _TARGETS[sport] and not (
            of_template and (sport, kind) == ("run", "pct_ftp")
        ):
            out.append(_fail("workout.targets", case, where, f"{kind} target on a {sport}"))
            break
        if kind == "none":
            continue
        low, high = target.get("low"), target.get("high")
        if not isinstance(low, int) or not isinstance(high, int) or low > high or low <= 0:
            out.append(_fail("workout.targets", case, where, f"{kind} {low}-{high}"))
            break
        if kind in ("hr_zone", "pace_zone"):
            zones = _zones(kind, sport)
            if zones and (low not in zones or high not in zones):
                out.append(_fail("workout.targets", case, where, f"{kind} Z{low}-Z{high}"))
                break
    return out


def _flat_plan(steps: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    out: list[tuple[Any, ...]] = []
    for st in steps:
        if st["kind"] == "repeat":
            out.append(("repeat", int(st["times"])))
            out += _flat_plan(st["steps"])
        elif st.get("until_lap"):
            out.append(("lap",))
        elif "distance_m" in st:
            out.append(("distance", float(st["distance_m"])))
        else:
            out.append(("time", float(st.get("duration_s") or 0)))
    return out


def _flat_watch(steps: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    out: list[tuple[Any, ...]] = []
    for st in steps:
        if st["type"] == "RepeatGroupDTO":
            out.append(("repeat", int(st["numberOfIterations"])))
            out += _flat_watch(st["workoutSteps"])
            continue
        cond = st["endCondition"]["conditionTypeKey"]
        if cond == "lap.button":
            out.append(("lap",))
        elif cond == "distance":
            out.append(("distance", float(st["endConditionValue"])))
        else:  # time or a rest at the wall
            out.append(("time", float(st["endConditionValue"])))
    return out


def _targeted(steps: list[dict[str, Any]]) -> tuple[int, int]:
    """(steps with a target, of which the watch has one) for the payload's steps."""
    have = total = 0
    for st in steps:
        if st["type"] == "RepeatGroupDTO":
            a, b = _targeted(st["workoutSteps"])
            have, total = have + a, total + b
        else:
            total += 1
            if st["targetType"]["workoutTargetTypeKey"] != "no.target":
                have += 1
    return have, total


def _watch(ctx: Context, case: Any, s: dict[str, Any], parsed: Any, where: str) -> list[Failure]:
    """The Garmin payload equals the plan's steps; with the made-up thresholds every plan
    target becomes a watch target; without thresholds it still builds (no targets)."""
    from vibesynergy.query import garmin_endurance, workout_method

    sport = s["sport"]
    trimmed = garmin_endurance.trim_rest_before_lap(parsed.steps)
    try:
        if sport == "swim":
            table = ctx.workout.settings.get(workout_method.GARMIN_SWIM)
            payload = garmin_endurance.build_swim(s["name"], parsed, table)
            bare = None
        else:
            build = garmin_endurance.build_run if sport == "run" else garmin_endurance.build_ride
            values = dict(WATCH_VALUES)
            if sport == "run" and not _of_template(s):
                del values["threshold_power"]  # as the watch gets it (``garmin_endurance``)
            payload = build(s["name"], parsed, values)
            bare = build(s["name"], parsed, {})
    except Exception as exc:
        return [_fail("workout.watch", case, where, f"{type(exc).__name__}: {exc}"[:200])]
    steps = payload["workoutSegments"][0]["workoutSteps"]
    if _flat_watch(steps) != _flat_plan(trimmed):
        return [_fail("workout.watch", case, where, "watch steps differ from the plan's")]
    if sport != "swim":
        planned = sum(
            1
            for st, _ in _leaves(trimmed)
            if (st.get("target") or {}).get("type") not in (None, "none")
        )
        have, _total = _targeted(steps)
        if have < planned:
            return [
                _fail("workout.watch", case, where, f"{planned - have} targets lost on the watch")
            ]
        if bare is not None and _flat_watch(
            bare["workoutSegments"][0]["workoutSteps"]
        ) != _flat_plan(trimmed):
            return [_fail("workout.watch", case, where, "without thresholds the steps differ")]
    return []


def _method_of(ctx: Context, s: dict[str, Any]) -> Any:
    """The workout method that made a session: a plan template's workout has its own
    (``template_season.method_for``)."""
    from vibesynergy.query import template_season

    return template_season.method_for(s, ctx.workout)


def _texts(ctx: Context, case: Any, s: dict[str, Any], where: str) -> list[Failure]:
    """The same session rendered in English: a name, no placeholders, the same steps."""
    from vibesynergy.query import workout_library, workout_model

    template = s.get("template")
    method = _method_of(ctx, s)
    if not template or template == "fixed" or workout_library.template(template, method) is None:
        return []
    params = dict(s.get("params") or {})
    try:
        en = workout_library.render(template, "en", method, **params)
    except ValueError as exc:
        return [_fail("workout.texts", case, where, f"no English text: {exc}"[:200])]
    for lang, name in (("nl", s.get("name") or ""), ("en", en["name"])):
        if "{" in name or not name.strip() or name == template:
            return [_fail("workout.texts", case, where, f"{lang} name {name!r}")]
    nl_steps = _flat_plan(_steps(s).steps)
    en_steps = _flat_plan(workout_model.parse_intervals(en["text"]).steps)
    if nl_steps != en_steps:
        return [_fail("workout.texts", case, where, "English steps differ from the Dutch")]
    return []


# --- revisions ------------------------------------------------------------------------------------


def _state(engine: Any) -> list[tuple[Any, ...]]:
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session, plan_week

    with engine.connect() as conn:
        sessions = [
            ("s", str(r.id), str(r.date), r.name, r.sport, r.description, r.status)
            for r in conn.execute(select(plan_session))
        ]
        weeks = [
            ("w", *[str(v) for k, v in r._mapping.items() if k not in ("version",)])
            for r in conn.execute(select(plan_week))
        ]
    return sorted(sessions + weeks)


def _changed_days(result: dict[str, Any]) -> list[date]:
    out = []
    for item in (result.get("changes") or {}).get("sessions") or []:
        for state in (item.get("before"), item.get("after")):
            if state and state.get("date"):
                out.append(date.fromisoformat(str(state["date"])[:10]))
    return out


def _waited(result: dict[str, Any], monday: date) -> bool:
    """Whether the changes after the week from ``monday`` are those of a plan from a template
    that waits for a key session the week lost: its hard work grows in steps, so the key
    sessions that follow come a step later (docs/design/plan-templates.md). Every session keeps
    its day, its sport and its place in the plan; only what it holds is another."""
    from vibesynergy.query import template_season

    def made(state: Any) -> dict[str, Any]:
        stamp = ((state or {}).get("workout") or {}).get("template") or {}
        return stamp.get(template_season.MEASURED) or {}

    lost, after = False, []
    for item in (result.get("changes") or {}).get("sessions") or []:
        was, now = item.get("before"), item.get("after")
        day = date.fromisoformat(str((was or now)["date"])[:10])
        if monday <= day <= monday + timedelta(days=6):
            gone = not now or now.get("status") != "planned" or made(now).get("role") != "key"
            lost = lost or (made(was).get("role") == "key" and gone)
        else:
            after.append((day, was, now))
    return lost and all(
        day > monday
        and was
        and now
        and all(was.get(k) == now.get(k) for k in ("date", "sport", "status"))
        for day, was, now in after
    )


def check_revisions(rt: Any, case: Any, season: dict[str, Any]) -> list[Failure]:
    """Build, apply, re-apply, a C race and an unavailable day, and their undo, in a scratch
    database (``rt`` is a copy; this writes to it)."""
    from vibesynergy.query import (
        plan_builder,
        plan_changes,
        plan_model,
        plan_revision,
        season_method,
    )
    from vibesynergy.query.plan_audit import TODAY, with_races
    from vibesynergy.store.schema import plan_session

    out: list[Failure] = []
    engine, data_dir = rt.engine, rt.settings.data_dir
    plan_model.create_plan(
        engine,
        name="Season",
        start=case.start,
        end=case.race_date,
        reason="audit",
        author="athlete",
    )
    horizon = case.race_date + timedelta(days=7)

    def apply(reason: str, until: date | None = None) -> dict[str, Any]:
        try:
            return plan_builder.apply(
                engine,
                data_dir,
                TODAY,
                reason=reason,
                author="athlete",
                horizon_end=horizon,
                until=until,
                judge=False,
            )
        except plan_builder.Stays:  # a plan from a template that cannot hold it: no change
            return {}

    with with_races(engine, case), plan_builder.pending(case.settings()):
        apply("audit build")
        from sqlalchemy import select

        with engine.connect() as conn:
            stored = sorted(
                (str(r.date), r.name, json.dumps((r.workout or {}).get("steps"), sort_keys=True))
                for r in conn.execute(select(plan_session))
            )
        drafted = sorted(
            (s["date"], s["name"], json.dumps(_steps(s).steps, sort_keys=True))
            for _w, s in _sessions(season)
        )
        if stored != drafted:
            missing = len(set(drafted) - set(stored))
            extra = len(set(stored) - set(drafted))
            out.append(
                _fail(
                    "revise.build_equals_apply",
                    case,
                    "",
                    f"{missing} drafted sessions not stored, {extra} stored not drafted",
                )
            )
        again = apply("audit again")
        if any((again.get("counts") or {}).values()):
            out.append(_fail("revise.idempotent", case, "", f"changes {again.get('counts')}"))
        out += _check_stored(engine, data_dir, case)
        if len(season["weeks"]) >= 6:
            out += check_replan(rt, case)
        before = _state(engine)
        # A C race in the middle of the season: only its week and its easy days change.
        weeks = len(season["weeks"])
        if weeks >= 6:
            week = weeks // 2
            day = case.start + timedelta(days=7 * week + 5)
            _add(engine, "audit-c", "Parkside race", day, "C", "race", case)
            state = {"date": day.isoformat(), "priority": "C", "kind": "race"}
            until = plan_changes.window_end(
                engine, settings=False, states=[state], last=case.race_date
            )
            changed = apply("audit C race", until)
            after = season_method.number(ctx_kb(engine), "races", "C", "easy_days_after") or 0
            taper = season_method.number(ctx_kb(engine), "races", "C", "taper_weeks") or 0
            low = case.start + timedelta(days=7 * (week - int(taper)))
            high = day + timedelta(days=int(after) + 7)
            outside = [d for d in _changed_days(changed) if not low <= d <= high]
            if outside:
                out.append(
                    _fail(
                        "revise.local",
                        case,
                        "C race",
                        f"{len(outside)} changes outside {low}..{high}, first {min(outside)}",
                    )
                )
            if changed.get("revision"):
                plan_revision.revert(engine, changed["revision"], author="athlete", today=TODAY)
                if _state(engine) != before:
                    out.append(_fail("revise.revert_exact", case, "C race", "state differs"))
            _remove(engine, "audit-c")
            # An unavailable stretch of three days: only its week changes.
            start = case.start + timedelta(days=7 * (week - 1) + 1)
            _add(engine, "audit-off", "Away", start, None, "unavailable", case, days=3)
            changed = apply("audit unavailable")
            monday = start - timedelta(days=start.weekday())
            outside = [
                d for d in _changed_days(changed) if not monday <= d <= monday + timedelta(days=6)
            ]
            if outside and _template_season(season) and _waited(changed, monday):
                outside = []
            if outside:
                out.append(
                    _fail(
                        "revise.local",
                        case,
                        "unavailable",
                        f"{len(outside)} changes outside week {monday}, first {min(outside)}",
                    )
                )
            _remove(engine, "audit-off")
        out += _local_setting(engine, data_dir, case, horizon)
    return out


def _slot_of(ident: str) -> str:
    return ident.rsplit(":", 1)[-1].split("-")[0]


def _local_setting(engine: Any, data_dir: Any, case: Any, horizon: date) -> list[Failure]:
    """A change of mobility (not about hours or days, #739) changes only mobility sessions
    and no week, and the day pattern of every other session stays as it was."""
    from vibesynergy.query import plan_builder, plan_revision
    from vibesynergy.query.plan_audit import TODAY

    out: list[Failure] = []
    mobility = dict(case.mobility or {"on": False})
    toggled = {**case.settings(), "mobility": {**mobility, "on": not mobility.get("on")}}
    cause = {"kind": "settings", "items": [{"kind": "settings", "settings": ["mobility"]}]}
    before = _state(engine)
    with plan_builder.pending(toggled):
        try:
            changed = plan_builder.apply(
                engine,
                data_dir,
                TODAY,
                reason="audit mobility",
                author="athlete",
                cause=cause,
                horizon_end=horizon,
                judge=False,
            )
        except plan_builder.Stays:  # a plan from a template that cannot hold it: no change
            changed = {}
    items = (changed.get("changes") or {}).get("sessions") or []
    other = [i["id"] for i in items if _slot_of(i["id"]) != "mobility"]
    counts = changed.get("counts") or {}
    if other or counts.get("weeks") or counts.get("targets"):
        out.append(
            _fail(
                "revise.local_setting",
                case,
                "mobility",
                f"{len(other)} other sessions, {counts.get('weeks', 0)} weeks, "
                f"{counts.get('targets', 0)} targets changed",
            )
        )

    def pattern(state: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
        return [x for x in state if x[0] == "w" or _slot_of(x[1]) != "mobility"]

    if pattern(_state(engine)) != pattern(before):
        out.append(_fail("revise.day_pattern", case, "mobility", "a session or week moved"))
    if changed.get("revision"):
        plan_revision.revert(engine, changed["revision"], author="athlete", today=TODAY)
        if _state(engine) != before:
            out.append(_fail("revise.revert_exact", case, "mobility", "state differs"))
    return out


def _check_stored(
    engine: Any, data_dir: Any, case: Any, revision: int | None = None
) -> list[Failure]:
    """The plan checks (``plan_checks``, what the tools show an AI coach) on the stored plan,
    or the weeks of a revision: they run, and no check stops with an error."""
    from vibesynergy.query import plan_checks

    try:
        found = plan_checks.check(engine, data_dir, revision=revision)
    except Exception as exc:
        return [_fail("revise.checks_run", case, "", f"{type(exc).__name__}: {exc}")]
    stopped = [x for x in found.get("not_checked") or [] if x.get("error")]
    if stopped:
        names = ", ".join(f"{','.join(x['ids'])}: {x['error']}" for x in stopped)
        return [_fail("revise.checks_run", case, "", f"{len(stopped)} checks stopped ({names})")]
    return []


def check_replan(rt: Any, case: Any) -> list[Failure]:
    """The replan tool (``plan_replan``, #643) on the stored plan: a preview that writes
    nothing, an apply from a day with more hours that changes nothing before that day, the
    plan checks on its weeks, its undo, and a replan with unchanged settings. ``rt`` is a
    copy with the season applied; this writes to it."""
    from dataclasses import replace

    from vibesynergy.query import plan_builder, plan_replan, plan_revision
    from vibesynergy.query.plan_audit import HOURS_RANGE, TODAY

    out: list[Failure] = []
    engine, data_dir = rt.engine, rt.settings.data_dir
    first = case.start + timedelta(days=14)
    more = replace(
        case,
        hours=(
            min(case.hours[0] * 1.15, HOURS_RANGE[1] - 1),
            min(case.hours[1] * 1.15, HOURS_RANGE[1]),
        ),
    )
    before = _state(engine)
    with plan_builder.pending(more.settings()):
        try:
            preview = plan_replan.preview(engine, data_dir, TODAY, from_day=first)
        except Exception as exc:
            return [_fail("replan.runs", case, "preview", f"{type(exc).__name__}: {exc}")]
        if preview.get("error"):
            return [_fail("replan.runs", case, "preview", str(preview["error"]))]
        if _state(engine) != before:
            out.append(_fail("replan.preview_dry", case, "", "the preview changed the plan"))
        try:
            done = plan_replan.apply(
                engine, data_dir, TODAY, reason="audit replan", author="athlete", from_day=first
            )
        except Exception as exc:
            return [*out, _fail("replan.runs", case, "apply", f"{type(exc).__name__}: {exc}")]
    early = [d for d in _changed_days({"changes": done.get("changes")}) if d < first]
    if _state_before(engine, before, first):
        out.append(_fail("replan.from_day", case, str(first), "sessions before the day changed"))
    elif early:
        out.append(_fail("replan.from_day", case, str(first), f"first {min(early)}"))
    revision = done.get("revision")
    if revision:
        out += _check_stored(engine, data_dir, case, int(revision))
        plan_revision.revert(engine, int(revision), author="athlete", today=TODAY)
        if _state(engine) != before:
            out.append(_fail("replan.revert_exact", case, "", "state differs"))
    with plan_builder.pending(case.settings()):
        same = plan_replan.apply(
            engine, data_dir, TODAY, reason="audit same", author="athlete", from_day=first
        )
    if any((same.get("counts") or {}).values()):
        out.append(_fail("replan.idempotent", case, "", f"changes {same.get('counts')}"))
    return out


def _state_before(engine: Any, before: list[tuple[Any, ...]], first: date) -> bool:
    """True when a session dated before ``first`` differs from the stored state ``before``."""
    now = {x for x in _state(engine) if x[0] == "s" and x[2] < first.isoformat()}
    was = {x for x in before if x[0] == "s" and x[2] < first.isoformat()}
    return now != was


def ctx_kb(engine: Any) -> dict[str, Any]:
    from vibesynergy.query import season_method

    return season_method.load(engine)


def _add(
    engine: Any,
    ident: str,
    name: str,
    day: date,
    priority: str | None,
    kind: str,
    case: Any,
    days: int = 1,
) -> None:
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.store.schema import calendar_item

    now = utc_now()
    sport = "run" if case.sport == "triathlon" else case.sport
    with engine.begin() as conn:
        conn.execute(
            calendar_item.insert().values(
                id=ident,
                subject_id=1,
                name=name,
                date=day,
                end_date=day + timedelta(days=days - 1) if days > 1 else None,
                kind=kind,
                priority=priority,
                sport=sport if kind == "race" else None,
                links={},
                origin="own",
                created_at=now,
                updated_at=now,
            )
        )


def _remove(engine: Any, ident: str) -> None:
    from vibesynergy.store.schema import calendar_item

    with engine.begin() as conn:
        conn.execute(calendar_item.delete().where(calendar_item.c.id == ident))


# --- the knowledge base ---------------------------------------------------------------------------


def _source_text() -> str:
    """The builder's source code, to see which method keys it reads at all."""
    root = Path(__file__).resolve().parents[1]
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(root.rglob("*.py")))


def _key_paths(node: Any, prefix: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            out.append((path, str(key)))
            out += _key_paths(value, path)
    return out


# Tables whose keys are names chosen in the article (phase ids, template ids, per-phase
# values), not keys the code looks up by name.
_FREE_TABLES = (
    "templates",
    "roles",
    "pattern",
    "intensity",
    "variants",
    "hard_days.per_week",
    "limits",
    "split",
    "adjust",
    "zones",
    "tests",
    "addons",
    "season.week_kinds",
    "races",
    "needs",
    "method.distances",
    "method.sport_methods",
    "method.name",
)


def check_kb(ctx: Context, engine: Any) -> list[Failure]:
    """The KB's own checks: patterns for every sport a season method is offered for, the
    evidence grade in the article and in its block, method keys no code reads, and the
    season method's rules the builder needs."""
    from sqlalchemy import select

    from vibesynergy.query import plan_methods
    from vibesynergy.query.plan_audit import declared
    from vibesynergy.store.schema import kb_article

    out: list[Failure] = []
    source = _source_text()
    with engine.connect() as conn:
        grades = {
            r.slug: r.evidence_grade
            for r in conn.execute(select(kb_article.c.slug, kb_article.c.evidence_grade))
        }
    for ident, defn in sorted(ctx.defs.items()):
        if "season" not in defn.kinds or not defn.complete:
            continue
        for sport in sorted({s for s, _ in declared(defn, ctx.defs)}):
            distance = next(d for s, d in declared(defn, ctx.defs) if s == sport)
            settings = {"method": ident, "sport": sport, "distance": distance}
            plan, _ = plan_methods.season_plan(engine, settings, ctx.workout)
            if plan is None:
                continue
            sports = ["swim", "ride", "run"] if sport == "triathlon" else [sport]
            for plan_sport in sports:
                keys = [p["id"] for p in plan.phases] + ["base", "build"]
                if plan.pattern(plan_sport, keys) is None:
                    out.append(
                        _fail(
                            "kb.pattern_covers_sports",
                            ident,
                            f"method-{ident} {sport}",
                            f"no pattern for {plan_sport}",
                        )
                    )
        grade = (defn.method.get("evidence") or "").strip()
        stored = grades.get(f"method-{ident}")
        if grade and stored and grade != stored:
            out.append(
                _fail(
                    "kb.evidence_grade",
                    ident,
                    f"method-{ident}",
                    f"article {stored}, block {grade}",
                )
            )
        unread = sorted(
            {
                path
                for path, key in _key_paths(defn.data)
                if not any(path == t or path.startswith(f"{t}.") for t in _FREE_TABLES)
                and f'"{key}"' not in source
                and f"'{key}'" not in source
            }
        )
        if unread:
            out.append(_fail("kb.unread_keys", ident, f"method-{ident}", ", ".join(unread)))
    for rule in ("limits", "split", "recent", "blocks", "races.A", "races.B", "races.C"):
        node: Any = ctx.kb
        for part in rule.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            out.append(_fail("kb.rule_missing", "season-method", "season-method", f"no [{rule}]"))
    return out
