"""The workout method: every coaching value of the workout library, from the knowledge base.

The maintainer, 21-11-2026: "Dit soort dingen moeten überhaupt niet in de code vastzitten, maar uit
een methode/instructie komen" (#142). The library's code knows the structure of a workout
(which steps, repeats, how it is rendered for intervals.icu, Zwift and Garmin); the values
(cadence bands, cues, % FTP, zones, warm-up and cool-down minutes, distances, rests,
exercises, names and descriptions) are in the knowledge-base article ``workout-method``.

The article holds one fenced ``toml`` block, one table per template (see
``docs/workout-method.md`` for the form). It is read each time a workout is built, so an
approved change applies to every new workout at once: no code, no deploy. An AI coach
changes a value with ``vibesynergy_kb_propose_change``; the athlete approves it.

The seed is ``docs/workout-method.md`` (packaged into the wheel as ``_docs/``). Migration 0058
copies it into the knowledge base once. It is also the fallback: a value the article lacks or
holds in the wrong form comes from the seed, and ``fallback`` names it (the render's
``method`` stamp, ``vibesynergy_explain`` with metric ``workout:<template>``, and a lint
warning on the article).
"""

from __future__ import annotations

import copy
import itertools
import re
import tomllib
from dataclasses import dataclass, field
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.core import localisation

SLUG = "workout-method"
TOPIC = "workout-method"
TITLE = "Trainingsmethode: waarden van de workoutbibliotheek"
SEED_DOC = "docs/workout-method.md"
SEED_AUTHOR = "seed:" + SEED_DOC
PACKAGED_DOC = Path(__file__).resolve().parents[1] / "_docs" / "workout-method.md"

_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)
_LEADING_COMMENT = re.compile(r"\A\s*<!--.*?-->\s*", re.DOTALL)

TARGETS = ("ftp_pct", "lthr_pct", "hr_zone", "pace_zone", "pace_pct")
# The workout model's name of each target (workout_model: pct_ftp, pct_lthr, hr_zone, pace_zone,
# pct_pace: % of threshold pace, #253).
MODEL_TARGET = {
    "ftp_pct": "pct_ftp",
    "lthr_pct": "pct_lthr",
    "hr_zone": "hr_zone",
    "pace_zone": "pace_zone",
    "pace_pct": "pct_pace",
}
# Targets a training method names in its own words (#253). They stay relative (ICU-6): the
# step shows them as a cue (``RPE 8-9``, ``T-tempo``, ``CSS +6 s/100 m``) and renders the
# relative target the step also names (a zone or a percentage), or, for a method template,
# the one its ``[zones.<sport>]`` gives for that name (``plan_methods``). A swim never gets a
# pace target in m/s (#244). The step fields are in STEP_FIELDS; ``annotation`` words them.
# Structures a template from the knowledge base can have (``structure``, #253): the step
# builders of the workout library. A template with a structure needs no code of its own.
STRUCTURES = (
    "one_step",
    "long",
    "intervals",
    "endurance",
    "test",
    "swim_sets",
    "swim_continuous",
    "strides",
    "two_part",
    "long_blocks",
)
SPORTS = ("run", "ride", "swim")
LANGS = ("nl", "en")
LOADS = ("easy", "moderate", "hard")

# Mobility (#126) comes from the knowledge base only. Its templates (``mobility_*``) and the
# ``[mobility]`` table (the builder's default frequency, length, placement and the templates
# per plan sport) are new coaching content: an article without them has no mobility. They
# never come from the seed, so an install whose article predates them makes no mobility
# session and the builder names the missing rule (``kb_rule_missing``) instead.
KB_ONLY_PREFIX = "mobility"
# Core and stability (#250) is the same: its templates (``core_*``) and the ``[core]`` table
# come from the article only.
KB_ONLY_PREFIXES = (KB_ONLY_PREFIX, "core")
MOBILITY = "mobility"  # the [mobility] table: not a template
CORE = "core"  # the [core] table: not a template
# Where a mobility session goes in the week (the builder's setting, #126).
MOBILITY_PLACEMENTS = ("after_easy", "rest_day", "before_run")
# Where a core session goes in the week (the builder's setting, #250).
CORE_PLACEMENTS = ("after_easy", "rest_day", "with_strength")
# What a mobility or core template must have to be built (no seed value fills one in).
MOBILITY_REQUIRED = ("name", "cue", "load", "params", "round_minutes", "exercises")


# How a swim step's intensity shows on a Garmin watch (#244): the plan's words (``Licht``,
# ``Middel``, ``Zwaar``) and pace zones as Garmin's swim intensities. Which word is which
# intensity is a coaching choice, so it comes from the article only: without the table a swim
# step goes to Garmin with no target and its text, never with a speed.
GARMIN_SWIM = "garmin_swim"
# Garmin's swim intensities (``swim.instruction``), in Garmin's own order (ids 1-10).
GARMIN_SWIM_INTENSITIES = (
    "recovery",
    "very_easy",
    "easy",
    "moderate",
    "hard",
    "very_hard",
    "all_out",
    "fast",
    "ascend",
    "descend",
)


# Fixed moments in the plan builder (#249). ``[fixed_kinds]``: which category a kind of fixed
# moment counts as (``mobility``: one fewer mobility session that week; ``strength``: it takes
# the place of that day's strength session; ``core``: one fewer core and stability session,
# #250). ``[fixed_templates]``: per sport (run, ride, swim) and load (easy, moderate,
# hard) the template a fixed sport moment is built from. Both come from the article only:
# without ``[fixed_kinds]`` no moment lowers or replaces anything of another kind; without a
# template a sport moment is an open timed workout with its name and load.
FIXED_KINDS = "fixed_kinds"
FIXED_TEMPLATES = "fixed_templates"
FIXED_CATEGORIES = ("mobility", "core", "strength")
FIXED_TEMPLATE_SPORTS = ("run", "ride", "swim")
# Running power zones (#327): the zone model the run test's power threshold gives. Running
# power is an estimate that differs between devices, so which zones fit is a coaching choice
# of the method: from the article only. Without the table there are no running power zones.
RUN_POWER = "run_power"
# Tables that are not templates.
# The [group_training] table (#447): ``easy_words``, the words that mark the easy part of a
# group training's block as a recovery step.
GROUP_TRAINING = "group_training"
GROUP_TRAINING_FIELDS = {
    "easy_words": lambda v: _strings(v) and bool(v) and all(w.strip() for w in v),
}
# The [swim_drills] table (#155): the swim technique session's drill rotation (``foci``, the
# drills of each focus, the equipment, the words of the intro). A value the article lacks or
# holds in the wrong form comes from the seed, and ``fallback["swim_drills"]`` names it.
SWIM_DRILLS = "swim_drills"
# The [strength_kit] table (#256): what a strength exercise needs and what takes its place
# when the athlete cannot use that. ``equipment``: the items to tick off; ``needs``: per
# Garmin code ``any`` (one of these items will do) and optionally ``instead`` (the exercise in
# its place, with its own repetitions and rest; it may need something in turn). Without
# ``instead`` the exercise is left out. An article without the table, or with a part in the
# wrong form, takes the seed's.
STRENGTH_KIT = "strength_kit"
# The [variation] table: exercises that can take each other's place, for an athlete who wants
# variation (``standing_agreements``). ``groups``: per movement the exercises with their dose,
# the ``kind`` of session, after how many ``weeks`` they turn, and whether they are a heavy leg
# exercise (``loaded``); ``most``: how many exercises of a strength session turn at most;
# ``intro_sets``: the most sets in the first week of a new heavy one; ``quiet_days``: per race
# priority the days before it in which nothing new starts. From the article as a whole, else
# the seed's.
VARIATION = "variation"
# The [ride_power] table (#256): a ride for an athlete without what measures power.
# ``equipment``: the items to tick off; ``heart_rate``: points (% FTP, % LTHR), ascending, a
# target between two points on the line between them; ``above``: from this % FTP up heart rate
# says too little and the step goes on feel, with ``rpe``; ``band``: how many % FTP under a
# single value the range starts; ``note``: the workout's words for it. From the article as a
# whole, else the seed's.
RIDE_POWER = "ride_power"
# Not a table of the article: what each effort is in the measure a plan template is made for.
EFFORT = "effort"
# The [feel] table: how each zone feels, for reading a workout. ``effort``: per zone the effort
# from 1 to 10; ``words`` and ``talk``: per zone and language a word and how well you can talk;
# ``other_from_s``: a step at least this long also names the zone's other measures (heart rate
# lags behind in a short one). From the article as a whole, else the seed's.
FEEL = "feel"
# The [run_flat] table (#256): hill sessions for an athlete without a hill. ``equipment``: the
# items to tick off; ``templates``: the ones that need them; ``name``, ``cue``, ``work`` and
# ``recovery``: their words on the flat (steps, targets and rest stay); ``note``: the workout's
# words for the change. From the article as a whole, else the seed's.
RUN_FLAT = "run_flat"
# The [swim_pool] table (#256): ``equipment``, what a swim session needs; without it the session
# is left out. From the article as a whole, else the seed's.
SWIM_POOL = "swim_pool"
# The [profiles.<sport>] tables (#443): per sport which fields a workout step can have (how it
# ends, which kind of target, cadence, exercise, reps, weight). The workout library reads
# them to check a workout's steps and to grey a field that does not fit; the values and
# targets themselves stay in the templates. A sport the article lacks or gets wrong comes
# from the seed.
PROFILES = "profiles"
PROFILE_FIELDS = (
    "time",
    "distance",
    "reps",
    "lap",
    "pace",
    "heart_rate",
    "power",
    "cadence",
    "stroke",
    "rest",
    "exercise",
    "weight",
)
SETTING_TABLES = (
    MOBILITY,
    CORE,
    GARMIN_SWIM,
    FIXED_KINDS,
    FIXED_TEMPLATES,
    RUN_POWER,
    GROUP_TRAINING,
    SWIM_DRILLS,
    STRENGTH_KIT,
    VARIATION,
    RIDE_POWER,
    FEEL,
    RUN_FLAT,
    SWIM_POOL,
    PROFILES,
)


def kb_only(table: str) -> bool:
    """A table that comes from the article only, never from the seed (mobility, #126; the
    Garmin swim intensities, #244; the fixed moments, #249; core and stability, #250)."""
    return table in SETTING_TABLES or any(table.startswith(p + "_") for p in KB_ONLY_PREFIXES)


# --- the form of the block ------------------------------------------------------------------


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _bounds(value: Any) -> bool:
    return isinstance(value, list) and 1 <= len(value) <= 2 and all(_number(v) for v in value)


def _cadence(value: Any) -> bool:
    return isinstance(value, list) and len(value) <= 2 and all(_number(v) for v in value)


def _text(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(value.get(lang), str) for lang in LANGS)


def _words(value: Any) -> bool:
    """A step cue or exercise label: one text, or ``{ nl, en }`` (#273)."""
    return isinstance(value, str) or _text(value)


def word(value: Any, lang: str) -> str:
    """The text of a cue or label in ``lang``; one written as a single string is shown as
    it is, and Dutch stands in for a language a table lacks."""
    if isinstance(value, dict):
        return str(value.get(lang) or value.get("nl") or "")
    return str(value or "")


def localised_exercises(exercises: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
    """The exercises with their label in ``lang``; ``label_all`` keeps every language, so
    a limit worded in one matches the label in the other."""
    out = []
    for exercise in exercises:
        label = exercise.get("label")
        if isinstance(label, dict):
            every = " ".join(str(v) for v in label.values())
            exercise = {**exercise, "label": word(label, lang), "label_all": every}
        out.append(exercise)
    return out


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _count_or(param: str):
    def check(value: Any) -> bool:
        return value == param or (isinstance(value, int) and not isinstance(value, bool))

    return check


def _labels(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 1 and isinstance(value[0], str)


def _scale(value: Any) -> bool:
    """``{ param, min, max }``: a parameter and the whole numbers it may take."""
    if not isinstance(value, dict) or set(value) != {"param", "min", "max"}:
        return False
    low, high = value["min"], value["max"]
    return (
        isinstance(value["param"], str)
        and all(isinstance(x, int) and not isinstance(x, bool) for x in (low, high))
        and 1 <= low <= high
    )


STEP_FIELDS = {
    "minutes": _number,
    "seconds": _number,
    "metres": _number,
    "min_minutes": _number,
    **dict.fromkeys(TARGETS, _bounds),
    "target": lambda v: v in TARGETS,
    "cadence": _cadence,
    "cue": _words,
    "cue_repeat": lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 1,
    # A method's own words for the intensity (#253): shown as a cue (``annotation``).
    "rpe": _bounds,
    "lactate": _bounds,
    "hr_cap": lambda v: isinstance(v, str) and bool(v.strip()),
    "css_offset": lambda v: isinstance(v, list) and len(v) == 1 and isinstance(v[0], (int, float)),
    "race_pace": _labels,
    "daniels_pace": _labels,
    # With race_pace: seconds per km faster (negative) or slower, or a % slower band.
    "offset_s_km": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "slower_pct": _bounds,
    # With hr_cap: how far under the cap the step may go, in beats.
    "cap_width": _number,
}
EXERCISE_FIELDS = {
    "code": lambda v: isinstance(v, str) and bool(v.strip()),
    "sets": _count_or("sets"),
    "reps": _count_or("reps"),
    "reps_max": lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 1,
    "time": lambda v: isinstance(v, str) and bool(v.strip()),
    "side": lambda v: isinstance(v, str) and bool(v.strip()),
    "rest_s": _number,
    "label": _words,
    # What a mobility or core exercise needs (#256), in the form of ``[strength_kit.needs]``.
    "kit": lambda v: _kit_need(v),
}
TEMPLATE_FIELDS = {
    "name": _text,
    "purpose": _text,
    "cue": _text,
    # The cue when an exercise gave way to the athlete's equipment (#256).
    "cue_plain": _text,
    "phases": _strings,
    "load": lambda v: v in LOADS,
    "params": lambda v: isinstance(v, dict) and all(_number(x) for x in v.values()),
    # How a test is evaluated (#84): numbers only, e.g. ``{ ftp_pct = 95 }``.
    "evaluation": lambda v: isinstance(v, dict) and all(_number(x) for x in v.values()),
    "easier": lambda v: isinstance(v, str),
    "kb_rules": _strings,
    # Mobility (#126): the minutes of one round through the exercises; a longer session
    # does each exercise more sets.
    "round_minutes": lambda v: _number(v) and v > 0,
    # A template from the knowledge base only (#253): the step builder it uses and its sport.
    "structure": lambda v: v in STRUCTURES,
    "sport": lambda v: v in SPORTS,
    # Which parameter sets the session's length when the plan asks for minutes (#285), for a
    # template without ``minutes``: ``{ param = "reps", min = 2, max = 8 }``.
    "scale": _scale,
    # steps and exercises are checked per item
}
# What a template from the knowledge base must have (#253).
STRUCTURED_REQUIRED = ("structure", "name", "cue", "load", "params", "steps")


def _count(low: int, high: int):
    def check(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high

    return check


def _rotation(value: Any) -> bool:
    return isinstance(value, dict) and all(
        isinstance(v, list) and v and all(isinstance(x, str) and kb_only(x) for x in v)
        for v in value.values()
    )


# The [mobility] table: the builder's defaults and which templates a plan sport rotates.
MOBILITY_FIELDS = {
    "per_week": _count(1, 7),
    "minutes": _count(5, 90),
    "placement": lambda v: v in MOBILITY_PLACEMENTS,
    "rotation": _rotation,
    # The pause between exercises, in seconds; an article may leave it out (then none).
    "change_over_s": _count(0, 60),
}
MOBILITY_OPTIONAL = ("change_over_s",)
# The [core] table (#250): the same, plus whether a strength session's own core work counts
# as one of the week's core sessions.
CORE_FIELDS = {
    "per_week": _count(1, 7),
    "minutes": _count(5, 90),
    "placement": lambda v: v in CORE_PLACEMENTS,
    "rotation": _rotation,
    "strength_counts": lambda v: isinstance(v, bool),
}


def _intensities(keys) -> Any:
    def check(value: Any) -> bool:
        return (
            isinstance(value, dict)
            and bool(value)
            and all(keys(k) and v in GARMIN_SWIM_INTENSITIES for k, v in value.items())
        )

    return check


# The [garmin_swim] table (#244): per word (the first word of a step's cue) and per pace zone
# the Garmin swim intensity the watch shows. A step's word goes first, then its zone.
GARMIN_SWIM_FIELDS = {
    "words": _intensities(lambda k: bool(k.strip()) and " " not in k),
    "pace_zone": _intensities(lambda k: k.isdigit()),
}


def _ascending(value: Any) -> bool:
    """Zone upper bounds in % of the threshold: at least two, each above the one before."""
    return (
        isinstance(value, list)
        and len(value) >= 2
        and all(_number(v) and v > 0 for v in value)
        and all(a < b for a, b in itertools.pairwise(value))
    )


# The [run_power] table (#327): ``model`` (a name), ``upper_pct`` (the top of each zone in %
# of the running power threshold; the last zone is open) and, optionally, ``names`` (one per
# zone, ``len(upper_pct) + 1``).
RUN_POWER_FIELDS = {
    "model": lambda v: isinstance(v, str) and bool(v.strip()),
    "upper_pct": _ascending,
    "names": _strings,
}


def _run_power_settings(mine: Any, problems: list[str], missing: list[str]) -> dict | None:
    """The [run_power] table from the article alone (#327), or None when it is not complete."""
    if not isinstance(mine, dict):
        if mine is not None:
            problems.append(f"{RUN_POWER} is not a table")
        missing.append(RUN_POWER)
        return None
    out: dict[str, Any] = {}
    for key, value in mine.items():
        check = RUN_POWER_FIELDS.get(key)
        if check is None:
            problems.append(f"{RUN_POWER}.{key} is not a running power value")
        elif check(value):
            out[key] = value
        else:
            problems.append(f"{RUN_POWER}.{key} has the wrong form")
    if "names" in out and len(out["names"]) != len(out.get("upper_pct") or []) + 1:
        problems.append(f"{RUN_POWER}.names must name each zone")
        del out["names"]
    lacking = [key for key in ("model", "upper_pct") if key not in out]
    if lacking:
        missing += [f"{RUN_POWER}.{key}" for key in lacking]
        return None
    return out


def _exercises_ok(value: Any) -> bool:
    if not isinstance(value, list):
        return False
    for item in value:
        if not isinstance(item, dict) or set(item) - set(EXERCISE_FIELDS):
            return False
        if not all(EXERCISE_FIELDS[k](v) for k, v in item.items()):
            return False
        if "code" not in item or "sets" not in item or ("reps" in item) == ("time" in item):
            return False
    return True


def parse(body_md: str | None) -> tuple[dict[str, Any] | None, list[str]]:
    """The block's tables, or ``None`` with what is wrong (no block, not TOML). Reading a
    text is kept, as several checks of one page ask for it; each call gets its own copy."""
    return copy.deepcopy(_parsed(body_md or ""))


@lru_cache(maxsize=16)
def _parsed(body_md: str) -> tuple[dict[str, Any] | None, list[str]]:
    found = _BLOCK.search(body_md)
    if found is None:
        return None, ["the article has no ```toml block"]
    try:
        return tomllib.loads(found.group(1)), []
    except tomllib.TOMLDecodeError as exc:
        return None, [f"the toml block does not read: {exc}"]


# --- the seed --------------------------------------------------------------------------------


def seed_path() -> Path | None:
    """The seed the wheel carries; in a checkout (an editable install, the tests) the
    repository's own file."""
    if PACKAGED_DOC.is_file():
        return PACKAGED_DOC
    for parent in Path(__file__).resolve().parents:
        candidate = parent / SEED_DOC
        if candidate.is_file():
            return candidate
    return None


def seed_body() -> str | None:
    """The seed article's text, without its copy note."""
    path = seed_path()
    if path is None:
        return None
    return _LEADING_COMMENT.sub("", path.read_text(encoding="utf-8"), count=1).strip() or None


@cache
def _seed_tables() -> dict[str, Any]:
    data, _errors = parse(seed_body())
    return data or {}


# --- the method in use -----------------------------------------------------------------------


@dataclass
class Method:
    """The values every template reads, with where they came from."""

    templates: dict[str, dict[str, Any]]
    source: str  # knowledge_base | seed
    version: int | None  # the article's version; None when the seed is used
    fallback: dict[str, list[str]] = field(default_factory=dict)  # template -> seed keys
    problems: list[str] = field(default_factory=list)  # what the article got wrong
    # Tables that come from the article only (mobility, #126) and are not (fully) there:
    # ``mobility_hips``, or ``mobility.per_week`` for one value.
    missing: list[str] = field(default_factory=list)
    # Tables that are not templates: ``mobility`` (the builder's mobility defaults) and
    # ``garmin_swim`` (the swim intensities on a Garmin watch, #244).
    settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The language the plan builder writes this method's workouts in (#273).
    lang: str = "nl"
    # What the athlete cannot use (#256, ``equipment.athlete``); empty: everything.
    equipment: dict[str, Any] = field(default_factory=dict)
    # The athlete's standing agreements (``standing_agreements.Agreements``); None: none.
    agreements: Any = None

    def values(self, template_id: str) -> dict[str, Any]:
        return self.templates.get(template_id) or {}

    def has(self, template_id: str) -> bool:
        """Whether the method can build this template (a mobility one only from the article)."""
        return template_id in self.templates

    def stamp(self, template_id: str) -> dict[str, Any]:
        """What a rendered workout records: which method version built it."""
        used = list(self.fallback.get(template_id, []))
        if template_id == "swim_technique":  # its drills come from [swim_drills] (#155)
            used += [f"{SWIM_DRILLS}.{key}" for key in self.fallback.get(SWIM_DRILLS, [])]
        return {"slug": SLUG, "version": self.version, "source": self.source, "fallback": used}


def _merge_steps(
    tid: str, mine: Any, seed: dict[str, Any], fallback: list[str], problems: list[str]
) -> dict[str, Any]:
    if mine is None:
        mine = {}
    if not isinstance(mine, dict):
        problems.append(f"{tid}.steps is not a table")
        fallback.append("steps")
        return dict(seed)
    out: dict[str, Any] = {}
    for name in sorted(set(seed) | set(mine), key=lambda n: (n not in seed, n)):
        base = seed.get(name)
        given = mine.get(name)
        if given is None:
            if base is not None:
                fallback.append(f"steps.{name}")
                out[name] = dict(base)
            continue
        if not isinstance(given, dict):
            problems.append(f"{tid}.steps.{name} is not a table")
            fallback.append(f"steps.{name}")
            out[name] = dict(base or {})
            continue
        if base is None:
            problems.append(f"{tid}.steps.{name} is not a step of this template")
            continue
        step: dict[str, Any] = {}
        for key in list(base) + [k for k in given if k not in base]:
            if key not in STEP_FIELDS:
                problems.append(f"{tid}.steps.{name}.{key} is not a step value")
                continue
            if key in given:
                if STEP_FIELDS[key](given[key]):
                    step[key] = given[key]
                    continue
                problems.append(f"{tid}.steps.{name}.{key} has the wrong form")
            if key in base:
                fallback.append(f"steps.{name}.{key}")
                step[key] = base[key]
        out[name] = step
    return out


def _kb_only_template(
    tid: str, mine: Any, problems: list[str], missing: list[str]
) -> dict[str, Any] | None:
    """A mobility (#126) or core (#250) template from the article alone: its values in the
    right form, or None when it is not there or lacks a value it needs. No seed value fills
    one in."""
    if not isinstance(mine, dict):
        if mine is not None:
            problems.append(f"{tid} is not a table")
        missing.append(tid)
        return None
    out: dict[str, Any] = {}
    for key, value in mine.items():
        if key == "steps":
            steps = {}
            for name, step in (value or {}).items() if isinstance(value, dict) else ():
                if isinstance(step, dict) and all(
                    k in STEP_FIELDS and STEP_FIELDS[k](v) for k, v in step.items()
                ):
                    steps[name] = step
                else:
                    problems.append(f"{tid}.steps.{name} has the wrong form")
            out["steps"] = steps
            continue
        check = _exercises_ok if key == "exercises" else TEMPLATE_FIELDS.get(key)
        if check is None:
            problems.append(f"{tid}.{key} is not a template value")
        elif check(value):
            out[key] = value
        else:
            problems.append(f"{tid}.{key} has the wrong form")
    lacking = [key for key in MOBILITY_REQUIRED if key not in out]
    if "params" in out and set(out["params"]) != {"minutes"}:
        problems.append(f"{tid}.params must name minutes")
        lacking.append("params")
    if lacking:
        missing += [f"{tid}.{key}" for key in dict.fromkeys(lacking)]
        return None
    return out


def template_sport(tid: str, values: dict[str, Any]) -> str | None:
    """The sport of a template from the knowledge base (#253): its ``sport``, else the sport
    its id names (``run_tempo``, ``maf_test_ride``)."""
    if values.get("sport") in SPORTS:
        return values["sport"]
    return next((part for part in tid.split("_") if part in SPORTS), None)


def structured_template(
    tid: str, mine: Any, problems: list[str], missing: list[str]
) -> dict[str, Any] | None:
    """A template that exists in the knowledge base only and names its ``structure`` (#253):
    its values in the right form, or None when it lacks one it needs. No seed fills it in."""
    if not isinstance(mine, dict):
        problems.append(f"{tid} is not a table")
        return None
    out: dict[str, Any] = {}
    for key, value in mine.items():
        if key == "steps":
            steps = {}
            for name, step in (value or {}).items() if isinstance(value, dict) else ():
                bad = [
                    k
                    for k, v in (step.items() if isinstance(step, dict) else ())
                    if k not in STEP_FIELDS or not STEP_FIELDS[k](v)
                ]
                if isinstance(step, dict) and not bad:
                    steps[name] = step
                else:
                    problems.append(f"{tid}.steps.{name} has the wrong form")
            out["steps"] = steps
            continue
        check = TEMPLATE_FIELDS.get(key)
        if check is None:
            problems.append(f"{tid}.{key} is not a template value")
        elif check(value):
            out[key] = value
        else:
            problems.append(f"{tid}.{key} has the wrong form")
    lacking = [key for key in STRUCTURED_REQUIRED if key not in out]
    if template_sport(tid, out) is None:
        lacking.append("sport")
    if lacking:
        missing += [f"{tid}.{key}" for key in lacking]
        return None
    out["sport"] = template_sport(tid, out)
    _check_scale(tid, out, problems)
    return out


def _light_settings(
    table: str,
    fields: dict[str, Any],
    mine: Any,
    templates: dict[str, Any],
    problems: list[str],
    missing: list[str],
) -> dict[str, Any] | None:
    """The [mobility] (#126) or [core] (#250) table from the article alone, or None when it
    is not complete."""
    if not isinstance(mine, dict):
        if mine is not None:
            problems.append(f"{table} is not a table")
        missing.append(table)
        return None
    out: dict[str, Any] = {}
    for key, value in mine.items():
        check = fields.get(key)
        if check is None:
            problems.append(f"{table}.{key} is not a {table} value")
        elif check(value):
            out[key] = value
        else:
            problems.append(f"{table}.{key} has the wrong form")
    lacking = [key for key in fields if key not in out and key not in MOBILITY_OPTIONAL]
    if lacking:
        missing += [f"{table}.{key}" for key in lacking]
        return None
    for sport, ids in out["rotation"].items():
        unknown = [tid for tid in ids if tid not in templates or not tid.startswith(table + "_")]
        if unknown:
            missing += [f"{table}.rotation.{sport}: {tid}" for tid in unknown]
    return out


def _garmin_swim_settings(
    mine: Any, problems: list[str], missing: list[str]
) -> dict[str, Any] | None:
    """The [garmin_swim] table from the article alone (#244), or None when it is not there or
    holds nothing usable."""
    if not isinstance(mine, dict):
        if mine is not None:
            problems.append(f"{GARMIN_SWIM} is not a table")
        missing.append(GARMIN_SWIM)
        return None
    out: dict[str, Any] = {}
    for key, value in mine.items():
        check = GARMIN_SWIM_FIELDS.get(key)
        if check is None:
            problems.append(f"{GARMIN_SWIM}.{key} is not a Garmin swim value")
        elif check(value):
            out[key] = dict(value)
        else:
            problems.append(f"{GARMIN_SWIM}.{key} has the wrong form")
    if not out:
        missing.append(GARMIN_SWIM)
        return None
    return out


def _group_training_settings(mine: Any, seed: Any, problems: list[str]) -> dict[str, Any] | None:
    """The [group_training] table (#447): the article's values, a value it lacks or gets
    wrong from the seed's."""
    given = mine if isinstance(mine, dict) else {}
    if mine is not None and not isinstance(mine, dict):
        problems.append(f"{GROUP_TRAINING} is not a table")
    base = seed if isinstance(seed, dict) else {}
    out: dict[str, Any] = {}
    for key, check in GROUP_TRAINING_FIELDS.items():
        if key in given and check(given[key]):
            out[key] = list(given[key])
            continue
        if key in given:
            problems.append(f"{GROUP_TRAINING}.{key} has the wrong form")
        if key in base and check(base[key]):
            out[key] = list(base[key])
    problems += [
        f"{GROUP_TRAINING}.{key} is not a group training value"
        for key in given
        if key not in GROUP_TRAINING_FIELDS
    ]
    return out or None


def _profiles_settings(mine: Any, seed: Any, problems: list[str]) -> dict[str, Any] | None:
    """The [profiles] tables (#443): per sport the article's field list, a sport it lacks or
    gets wrong from the seed's. ``{sport: {"fields": [...]}}``."""
    given = mine if isinstance(mine, dict) else {}
    if mine is not None and not isinstance(mine, dict):
        problems.append(f"{PROFILES} is not a table")
    base = seed if isinstance(seed, dict) else {}

    def fields_of(entry: Any) -> list[str] | None:
        found = entry.get("fields") if isinstance(entry, dict) else None
        if not isinstance(found, list) or not found:
            return None
        if not all(isinstance(f, str) and f in PROFILE_FIELDS for f in found):
            return None
        return list(dict.fromkeys(found))

    out: dict[str, Any] = {}
    for sport in dict.fromkeys([*base, *given]):
        mine_fields = fields_of(given.get(sport)) if sport in given else None
        if sport in given and mine_fields is None:
            problems.append(f"{PROFILES}.{sport} has the wrong form")
        chosen = mine_fields or fields_of(base.get(sport))
        if chosen:
            out[sport] = {"fields": chosen}
    return out or None


def _swim_text_with(token: str):
    def check(value: Any) -> bool:
        return _text(value) and all(token in value[lang] for lang in LANGS)

    return check


def _swim_kit(value: Any) -> bool:
    return _strings(value) and all(k.strip() for k in value)


def _swim_hundred(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {*LANGS, "equipment"}
        and _text(value)
        and _swim_kit(value["equipment"])
    )


def _swim_words(value: Any) -> bool:
    return _text(value) and all(value[lang].strip() for lang in LANGS)


def _swim_drill(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"cue", "equipment", "plain", "how"}
        and all(_swim_words(value[k]) for k in ("cue", "plain", "how"))
        and _swim_kit(value["equipment"])
    )


def _swim_focus(value: Any) -> bool:
    drills = value.get("drills") if isinstance(value, dict) else None
    return (
        isinstance(value, dict)
        and set(value) == {"name", "hundred", "drills"}
        and _swim_words(value["name"])
        and _swim_hundred(value["hundred"])
        and isinstance(drills, list)
        and bool(drills)
        and all(_swim_drill(d) for d in drills)
    )


def _swim_foci(value: Any) -> bool:
    return (
        _strings(value)
        and bool(value)
        and len(set(value)) == len(value)
        and all(x.strip() for x in value)
    )


# The [swim_drills] values besides the focus tables (#155).
SWIM_DRILLS_FIELDS = {
    "foci": _swim_foci,
    "equipment": _swim_kit,
    "easy": _swim_words,
    "drills_label": _swim_words,
    "intro": _swim_text_with("{focus}"),
}


def _swim_drills_settings(
    mine: Any, seed: Any, problems: list[str], fallback: list[str]
) -> dict[str, Any] | None:
    """The [swim_drills] table (#155): the article's values, a value or focus it lacks or gets
    wrong from the seed's (named in ``fallback``). ``foci`` leaves out a focus that has no
    usable table in either."""
    base = seed if isinstance(seed, dict) else {}
    if not isinstance(mine, dict):
        if mine is not None:
            problems.append(f"{SWIM_DRILLS} is not a table")
        fallback.append("*")
        mine = {}
    out: dict[str, Any] = {}
    for key, check in SWIM_DRILLS_FIELDS.items():
        if key in mine and check(mine[key]):
            out[key] = mine[key]
            continue
        if key in mine:
            problems.append(f"{SWIM_DRILLS}.{key} has the wrong form")
        if key in base and check(base[key]):
            out[key] = base[key]
            if "*" not in fallback:
                fallback.append(key)
    problems += [
        f"{SWIM_DRILLS}.{key} is not a swim drills value"
        for key in mine
        if key not in SWIM_DRILLS_FIELDS and key != "focus"
    ]
    if "focus" in mine and not isinstance(mine["focus"], dict):
        problems.append(f"{SWIM_DRILLS}.focus is not a table")
    given = mine["focus"] if isinstance(mine.get("focus"), dict) else {}
    seeded = base["focus"] if isinstance(base.get("focus"), dict) else {}
    focus: dict[str, Any] = {}
    for fid in out.get("foci", []):
        if fid in given and _swim_focus(given[fid]):
            focus[fid] = given[fid]
            continue
        if fid in given:
            problems.append(f"{SWIM_DRILLS}.focus.{fid} has the wrong form")
        if fid in seeded and _swim_focus(seeded[fid]):
            focus[fid] = seeded[fid]
            if "*" not in fallback:
                fallback.append(f"focus.{fid}")
        else:
            problems.append(f"{SWIM_DRILLS}.focus.{fid} is not a focus with drills")
    if "foci" in out:
        out["foci"] = [f for f in out["foci"] if f in focus]
    out["focus"] = focus
    if not out.get("foci") or set(SWIM_DRILLS_FIELDS) - set(out):
        return None
    return out


def _kit_instead(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) - {"side", "rest_s"}
        in ({"code", "reps", "label"}, {"code", "time", "label"})
        and all(EXERCISE_FIELDS[k](v) for k, v in value.items())
        and isinstance(value.get("reps", 1), int)
    )


def _kit_need(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) - {"instead"} == {"any"}
        and bool(value["any"])
        and _swim_kit(value["any"])
        and ("instead" not in value or _kit_instead(value["instead"]))
    )


STRENGTH_KIT_FIELDS = {
    "equipment": _swim_kit,
    "needs": lambda v: isinstance(v, dict) and all(_kit_need(x) for x in v.values()),
}


def light_kit(method: Method) -> list[str]:
    """What the mobility and core exercises can need (#256), each item once: the ``kit`` of
    the exercises themselves. A strength exercise can need the same item."""
    found = [
        item
        for tid in method.templates
        if kb_only(tid)
        for exercise in method.values(tid).get("exercises") or []
        for item in (exercise.get("kit") or {}).get("any") or []
    ]
    return list(dict.fromkeys(found))


def _strength_kit_settings(mine: Any, seed: Any, problems: list[str]) -> dict[str, Any] | None:
    """The [strength_kit] table (#256): the article's values, one it lacks or gets wrong from
    the seed's."""
    given = mine if isinstance(mine, dict) else {}
    if mine is not None and not isinstance(mine, dict):
        problems.append(f"{STRENGTH_KIT} is not a table")
    base = seed if isinstance(seed, dict) else {}
    out: dict[str, Any] = {}
    for key, check in STRENGTH_KIT_FIELDS.items():
        if key in given and check(given[key]):
            out[key] = given[key]
            continue
        if key in given:
            problems.append(f"{STRENGTH_KIT}.{key} has the wrong form")
        if key in base and check(base[key]):
            out[key] = base[key]
    problems += [
        f"{STRENGTH_KIT}.{key} is not a strength kit value"
        for key in given
        if key not in STRENGTH_KIT_FIELDS
    ]
    return out if set(out) == set(STRENGTH_KIT_FIELDS) else None


def _points(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > 1
        and all(isinstance(p, list) and len(p) == 2 and all(map(_number, p)) for p in value)
        and all(a[0] < b[0] and a[1] <= b[1] for a, b in itertools.pairwise(value))
    )


RIDE_POWER_FIELDS = {
    "equipment": lambda v: _swim_kit(v) and bool(v),
    "heart_rate": _points,
    "above": _number,
    "rpe": _bounds,
    "band": _number,
    "note": _text,
    "test": lambda v: isinstance(v, str) and bool(v),
}


FEEL_ZONES = 7


def _per_zone(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and {"nl", "en"} <= set(value)
        and all(_strings(v) and len(v) == FEEL_ZONES for v in value.values())
    )


FEEL_FIELDS = {
    "effort": lambda v: (
        isinstance(v, list)
        and len(v) == FEEL_ZONES
        and all(type(n) is int and 1 <= n <= 10 for n in v)
        and v == sorted(v)
    ),
    "words": _per_zone,
    "talk": _per_zone,
    "other_from_s": _number,
}


RUN_FLAT_FIELDS = {
    "equipment": lambda v: _swim_kit(v) and bool(v),
    "templates": lambda v: _swim_kit(v) and bool(v),
    "name": _text,
    "cue": _text,
    "work": _text,
    "recovery": _text,
    "note": _text,
}


SWIM_POOL_FIELDS = {"equipment": lambda v: _swim_kit(v) and bool(v)}


def _variation_exercise(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) - {"side", "rest_s", "kit"}
        in ({"code", "reps", "label"}, {"code", "time", "label"})
        and all(EXERCISE_FIELDS[k](v) for k, v in value.items())
        and isinstance(value.get("reps", 1), int)
    )


def _whole_number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


VARIATION_GROUP_FIELDS = {
    "id": lambda v: isinstance(v, str) and bool(v),
    "kind": lambda v: v in ("strength", "core", "mobility"),
    "weeks": _whole_number,
    "loaded": lambda v: isinstance(v, bool),
    "name": _text,
    "note": _text,
    "exercises": lambda v: (
        isinstance(v, list)
        and len(v) > 1
        and all(map(_variation_exercise, v))
        and len({e["code"] for e in v}) == len(v)
    ),
}


def _variation_group(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == set(VARIATION_GROUP_FIELDS)
        and all(check(value[key]) for key, check in VARIATION_GROUP_FIELDS.items())
    )


VARIATION_FIELDS = {
    "most": _whole_number,
    "intro_sets": _whole_number,
    "quiet_days": lambda v: isinstance(v, dict) and all(map(_whole_number, v.values())),
    "groups": lambda v: isinstance(v, list) and all(map(_variation_group, v)),
}


def _whole_table(
    table: str, fields: dict[str, Any], mine: Any, seed: Any, problems: list[str]
) -> dict[str, Any] | None:
    """A table (#256) read whole: the article's when it is right, else the seed's."""
    for source in (mine, seed):
        if source is None:
            continue
        if (
            isinstance(source, dict)
            and set(source) == set(fields)
            and all(check(source[key]) for key, check in fields.items())
        ):
            return dict(source)
        problems.append(f"{table} has the wrong form")
    return None


def ride_kit(method: Method) -> list[str]:
    """What a ride can need (#256)."""
    return list((method.settings.get(RIDE_POWER) or {}).get("equipment") or [])


def pool_kit(method: Method) -> list[str]:
    """What every swim session needs (#256)."""
    return list((method.settings.get(SWIM_POOL) or {}).get("equipment") or [])


def swim_kit(method: Method) -> list[str]:
    """What a swim can need (#256): the pool and the drills' gear."""
    return pool_kit(method) + list((method.settings.get(SWIM_DRILLS) or {}).get("equipment") or [])


def run_kit(method: Method) -> list[str]:
    """What a run can need (#256)."""
    return list((method.settings.get(RUN_FLAT) or {}).get("equipment") or [])


def _fixed_kinds_settings(mine: Any, problems: list[str], missing: list[str]) -> dict | None:
    """The [fixed_kinds] table from the article alone (#249): kind -> category."""
    if not isinstance(mine, dict):
        if mine is not None:
            problems.append(f"{FIXED_KINDS} is not a table")
        missing.append(FIXED_KINDS)
        return None
    out: dict[str, str] = {}
    for key, value in mine.items():
        if value in FIXED_CATEGORIES:
            out[key] = value
        else:
            problems.append(f"{FIXED_KINDS}.{key} has the wrong form")
    return out or None


def _fixed_templates_settings(
    mine: Any, templates: dict[str, Any], problems: list[str]
) -> dict | None:
    """The [fixed_templates] table from the article alone (#249): sport -> load -> template."""
    if mine is None:
        return None
    if not isinstance(mine, dict):
        problems.append(f"{FIXED_TEMPLATES} is not a table")
        return None
    out: dict[str, dict[str, str]] = {}
    for sport, loads in mine.items():
        if sport not in FIXED_TEMPLATE_SPORTS or not isinstance(loads, dict):
            problems.append(f"{FIXED_TEMPLATES}.{sport} has the wrong form")
            continue
        for load, tid in loads.items():
            if load not in LOADS or tid not in templates or not str(tid).startswith(sport):
                problems.append(f"{FIXED_TEMPLATES}.{sport}.{load} has the wrong form")
                continue
            out.setdefault(sport, {})[load] = tid
    return out or None


def _structured(value: Any) -> bool:
    return isinstance(value, dict) and "structure" in value


def merge_all(
    data: dict[str, Any] | None, seed: dict[str, Any]
) -> tuple[dict, dict, list[str], list[str], dict[str, dict[str, Any]]]:
    """``merge`` plus the tables that come from the article only (mobility, #126):
    (templates, fallback, problems, missing, settings)."""
    data = data or {}
    # A template with its own ``structure`` (#253) is read whole, never key by key over the
    # seed: from the article, else from the seed (which holds the methods' shared templates
    # since #331).
    seeded = {k for k, v in seed.items() if _structured(v) and not kb_only(k)}
    templates, fallbacks, problems = merge(
        {k: v for k, v in data.items() if not kb_only(k) and k not in seeded},
        {k: v for k, v in seed.items() if not kb_only(k) and k not in seeded},
    )
    problems += [
        f"{tid} is not a template"
        for tid in data
        if kb_only(tid) and tid not in seed and tid not in SETTING_TABLES
    ]
    structured = {
        tid: v for tid, v in data.items() if (tid not in seed or tid in seeded) and _structured(v)
    }
    for tid in sorted(seeded - set(structured)):
        structured[tid] = seed[tid]
        fallbacks[tid] = ["*"]
    problems[:] = [p for p in problems if p.split(" ", 1)[0] not in structured]
    missing: list[str] = []
    for tid in seed:
        if kb_only(tid) and tid not in SETTING_TABLES:
            found = _kb_only_template(tid, data.get(tid), problems, missing)
            if found is not None:
                templates[tid] = found
    for tid, mine in structured.items():
        found = structured_template(tid, mine, problems, missing)
        if found is not None:
            templates[tid] = found
    settings: dict[str, dict[str, Any]] = {}
    for table, fields in ((MOBILITY, MOBILITY_FIELDS), (CORE, CORE_FIELDS)):
        if table in seed:
            found = _light_settings(table, fields, data.get(table), templates, problems, missing)
            if found is not None:
                settings[table] = found
    if GARMIN_SWIM in seed:
        found = _garmin_swim_settings(data.get(GARMIN_SWIM), problems, missing)
        if found is not None:
            settings[GARMIN_SWIM] = found
    if GROUP_TRAINING in seed:
        found = _group_training_settings(data.get(GROUP_TRAINING), seed[GROUP_TRAINING], problems)
        if found is not None:
            settings[GROUP_TRAINING] = found
    if SWIM_DRILLS in seed:
        swim_fallback: list[str] = []
        found = _swim_drills_settings(
            data.get(SWIM_DRILLS), seed[SWIM_DRILLS], problems, swim_fallback
        )
        if found is not None:
            settings[SWIM_DRILLS] = found
        if swim_fallback:
            fallbacks[SWIM_DRILLS] = swim_fallback
    if STRENGTH_KIT in seed:
        found = _strength_kit_settings(data.get(STRENGTH_KIT), seed[STRENGTH_KIT], problems)
        if found is not None:
            settings[STRENGTH_KIT] = found
    for table, fields in (
        (RIDE_POWER, RIDE_POWER_FIELDS),
        (FEEL, FEEL_FIELDS),
        (RUN_FLAT, RUN_FLAT_FIELDS),
        (SWIM_POOL, SWIM_POOL_FIELDS),
        (VARIATION, VARIATION_FIELDS),
    ):
        if table in seed:
            found = _whole_table(table, fields, data.get(table), seed[table], problems)
            if found is not None:
                settings[table] = found
    if PROFILES in seed:
        found = _profiles_settings(data.get(PROFILES), seed[PROFILES], problems)
        if found is not None:
            settings[PROFILES] = found
    if FIXED_KINDS in seed:
        found = _fixed_kinds_settings(data.get(FIXED_KINDS), problems, missing)
        if found is not None:
            settings[FIXED_KINDS] = found
    found = _fixed_templates_settings(data.get(FIXED_TEMPLATES), templates, problems)
    if found is not None:
        settings[FIXED_TEMPLATES] = found
    if RUN_POWER in seed:
        found = _run_power_settings(data.get(RUN_POWER), problems, missing)
        if found is not None:
            settings[RUN_POWER] = found
    return templates, fallbacks, problems, missing, settings


def merge(data: dict[str, Any] | None, seed: dict[str, Any]) -> tuple[dict, dict, list[str]]:
    """The article's tables over the seed's: (templates, fallback per template, problems)."""
    data = data or {}
    templates: dict[str, dict[str, Any]] = {}
    fallbacks: dict[str, list[str]] = {}
    problems: list[str] = [f"{tid} is not a template" for tid in data if tid not in seed]
    for tid, base in seed.items():
        mine = data.get(tid)
        fallback: list[str] = []
        if not isinstance(mine, dict):
            if tid in data:
                problems.append(f"{tid} is not a table")
            templates[tid] = dict(base)
            fallbacks[tid] = ["*"]
            continue
        out: dict[str, Any] = {}
        for key in list(base) + [k for k in mine if k not in base]:
            if key == "steps":
                out["steps"] = _merge_steps(
                    tid, mine.get("steps"), base.get("steps") or {}, fallback, problems
                )
                continue
            check = _exercises_ok if key == "exercises" else TEMPLATE_FIELDS.get(key)
            if check is None:
                problems.append(f"{tid}.{key} is not a template value")
                continue
            if key in mine:
                if check(mine[key]):
                    out[key] = mine[key]
                    continue
                problems.append(f"{tid}.{key} has the wrong form")
            if key in base:
                fallback.append(key)
                out[key] = base[key]
        if "params" in out and set(out["params"]) != set(base.get("params") or {}):
            problems.append(f"{tid}.params must name {', '.join(base.get('params') or {})}")
            fallback.append("params")
            out["params"] = base.get("params") or {}
        _check_scale(tid, out, problems)
        templates[tid] = out
        if fallback:
            fallbacks[tid] = fallback
    return templates, fallbacks, problems


def _check_scale(tid: str, values: dict[str, Any], problems: list[str]) -> None:
    """A ``scale`` must name one of the template's own parameters (#285); else it is left
    out and named."""
    scale = values.get("scale")
    if scale is not None and scale["param"] not in (values.get("params") or {}):
        problems.append(f"{tid}.scale names no parameter of the template")
        del values["scale"]


def from_body(body_md: str | None, *, version: int | None) -> Method:
    """The method an article text gives, over the seed (mobility from the article only)."""
    seed = _seed_tables()
    data, problems = parse(body_md)
    templates, fallbacks, more, missing, settings = merge_all(data, seed)
    if data is None:
        fallbacks = {tid: ["*"] for tid in seed if not kb_only(tid)}
        if SWIM_DRILLS in seed:
            fallbacks[SWIM_DRILLS] = ["*"]
    return Method(
        templates, "knowledge_base", version, fallbacks, problems + more, missing, settings
    )


def seed_method() -> Method:
    templates, _f, _p, missing, settings = merge_all(_seed_tables(), _seed_tables())
    return Method(templates, "seed", None, missing=missing, settings=settings)


def article(engine: Engine | None) -> dict[str, Any] | None:
    """The active ``workout-method`` article (slug, version, body), or None."""
    if engine is None:
        return None
    from vibesynergy.store.schema import kb_article

    with engine.connect() as conn:
        row = conn.execute(select(kb_article).where(kb_article.c.slug == SLUG)).mappings().first()
    if row is None or row["status"] != "active":
        return None
    return dict(row)


def load(engine: Engine | None) -> Method:
    """The method in use now: the active article over the seed, else the seed; plus the
    templates of the training methods in the knowledge base (``plan_methods``, #253)."""
    use_athlete_css(engine)
    found = article(engine)
    if found is None:
        method = seed_method()
    else:
        method = from_body(found["body_md"], version=found["version"])
    return with_plan_methods(engine, method)


def athlete_css(engine: Engine) -> float | None:
    """The athlete's confirmed CSS pace (s/100 m), None when there is none (#781)."""
    from vibesynergy.query import thresholds

    try:
        row = thresholds.current_values(engine).get("swim", {}).get("css")
        return thresholds.stored_value(row) if row else None
    except Exception:  # a store without thresholds yet: the reference pace
        return None


def use_athlete_css(engine: Engine | None) -> None:
    """Swim times follow the athlete's confirmed CSS pace (#781) in this context. Without a
    database nothing changes: reading the library's metadata must not reset the pace of a
    build that is under way (#800)."""
    from vibesynergy.query import workout_model

    if engine is not None:
        workout_model.set_athlete_css(athlete_css(engine))


def with_plan_methods(engine: Engine | None, method: Method) -> Method:
    """The method with the templates the training-method articles define (``[templates.*]``
    of ``method-<id>``, #253). A template id the workout method has wins."""
    if engine is None:
        return method
    from vibesynergy.query import plan_methods

    for tid, values in plan_methods.templates(engine).items():
        method.templates.setdefault(tid, values)
    return method


def versions(engine: Engine | None) -> list[Method]:
    """Every stored version of the article, newest first, then the seed: what a workout in
    the plan may have been built from."""
    out: list[Method] = []
    if engine is not None:
        from vibesynergy.store.schema import kb_article, kb_article_revision

        with engine.connect() as conn:
            rows = conn.execute(
                select(kb_article_revision.c.version, kb_article_revision.c.body_md)
                .join(kb_article, kb_article.c.id == kb_article_revision.c.article_id)
                .where(kb_article.c.slug == SLUG)
                .order_by(kb_article_revision.c.version.desc())
            ).all()
        out = [from_body(r.body_md, version=r.version) for r in rows]
    out.append(seed_method())
    return out


# --- lint and explain ------------------------------------------------------------------------


def lint_body(body_md: str | None) -> list[str]:
    """The values the article lacks, holds in the wrong form or does not know, as dotted keys
    (``ride_endurance.steps.work.cadence``); the library takes the first two from the seed.
    ``toml`` when the block is missing or does not read."""
    data, _errors = parse(body_md)
    if data is None:
        return ["toml"]
    method = from_body(body_md, version=None)
    out: list[str] = []
    for tid, keys in method.fallback.items():
        out += [tid if key == "*" else f"{tid}.{key}" for key in keys]
    out += [problem.split(" ", 1)[0] for problem in method.problems]
    # Mobility (#126) and the Garmin swim intensities (#244) are optional: an article without
    # them is fine, one with part of them is not.
    absent = {*SETTING_TABLES, *(t for t in _seed_tables() if kb_only(t))}
    out += [name.split(":", 1)[0] for name in method.missing if name not in absent]
    return list(dict.fromkeys(out))


def explain(engine: Engine | None, template_id: str | None = None) -> dict[str, Any]:
    """Where the workout values come from: the article (or the seed), its version, and per
    template the values in use and the ones taken from the seed."""
    method = load(engine)
    ids = [template_id] if template_id else list(method.templates)
    unknown = [tid for tid in ids if tid not in method.templates]
    if unknown:
        raise ValueError(f"unknown template {unknown[0]!r}; see vibesynergy_workout_library")
    return {
        "article": SLUG,
        "source": method.source,
        "version": method.version,
        "how_to_change": (
            "Propose the whole new article text with vibesynergy_kb_propose_change (kind "
            f"article, target {SLUG}); the athlete approves it. New workouts use it at once; "
            "planned ones change with vibesynergy_workout_rerender."
        ),
        "problems": method.problems,
        "missing": method.missing,
        "mobility": method.settings.get(MOBILITY),
        "core": method.settings.get(CORE),
        "garmin_swim": method.settings.get(GARMIN_SWIM),
        "group_training": method.settings.get(GROUP_TRAINING),
        "swim_drills": method.settings.get(SWIM_DRILLS),
        "strength_kit": method.settings.get(STRENGTH_KIT),
        "profiles": method.settings.get(PROFILES),
        "fixed_kinds": method.settings.get(FIXED_KINDS),
        "fixed_templates": method.settings.get(FIXED_TEMPLATES),
        "templates": {
            tid: {"values": method.values(tid), "from_seed": method.fallback.get(tid, [])}
            for tid in ids
        },
    }


# --- the step a template asks for ------------------------------------------------------------


_RACE_NAMES = {
    "nl": {"5k": "5 km", "10k": "10 km", "half": "halve marathon", "marathon": "marathon"},
    "en": {"5k": "5k", "10k": "10k", "half": "half marathon", "marathon": "marathon"},
}
_WORDS = {
    "nl": {
        "pace": "{name}-tempo",
        "race": "racetempo {name}",
        "slower": "{range} % trager dan {said}",
        "cap": "onder je {name}-hartslag",
        "width": "tot {width:g} slagen eronder",
        "css": "CSS-tempo",
        "css_off": "CSS {offset} s/100 m",
        "lactate": "lactaat {range} mmol/L",
    },
    "en": {
        "pace": "{name} pace",
        "race": "{name} race pace",
        "slower": "{range} % slower than {said}",
        "cap": "under your {name} heart rate",
        "width": "up to {width:g} beats below",
        "css": "CSS pace",
        "css_off": "CSS {offset} s/100 m",
        "lactate": "lactate {range} mmol/L",
    },
}


def swim_zone_offsets(zone: Any) -> str | None:
    """The pace of a swim step's zone as seconds per 100 m slower than the CSS pace in use,
    ``+6-14``, from the zone edges (``thresholds.SWIM_PACE_PCT``): the one source for what
    a step asks and what its text says (#782). None for a zone without two edges."""
    from vibesynergy.query import thresholds, workout_model

    if not isinstance(zone, list) or len(zone) != 1 or not isinstance(zone[0], (int, float)):
        return None
    edges = [1 / p for p in thresholds.SWIM_PACE_PCT]  # slow to fast
    number = int(zone[0])
    if not 2 <= number <= len(edges):
        return None
    css = workout_model.swim_css()
    low, high = (round((edges[number - 1] - 1) * css), round((edges[number - 2] - 1) * css))
    return f"{low:+g}-{high:g}"


def _range(value: list[float]) -> str:
    low, high = value[0], value[-1]
    return f"{low:g}" if low == high else f"{low:g}-{high:g}"


def annotation(entry: dict[str, Any], lang: str = "nl") -> str:
    """A method's own words for a step's intensity (#253), as cue text: ``T-tempo``,
    ``racetempo marathon``, ``RPE 8-9``, ``lactaat 2-3 mmol/L``, ``CSS +6 s/100 m``."""
    words = _WORDS.get(lang, _WORDS["nl"])
    out: list[str] = []
    if entry.get("daniels_pace"):
        out.append(words["pace"].format(name=entry["daniels_pace"][0]))
    if entry.get("race_pace"):
        name = entry["race_pace"][0]
        said = words["race"].format(name=_RACE_NAMES.get(lang, {}).get(name, name))
        if entry.get("offset_s_km"):
            said += " " + localisation.pace_offset(entry["offset_s_km"])
        if entry.get("slower_pct"):
            said = words["slower"].format(range=_range(entry["slower_pct"]), said=said)
        out.append(said)
    if entry.get("hr_cap"):
        said = words["cap"].format(name=str(entry["hr_cap"]).upper())
        if entry.get("cap_width"):
            said += " (" + words["width"].format(width=entry["cap_width"]) + ")"
        out.append(said)
    if entry.get("css_offset"):
        offset = entry["css_offset"][0]
        zone = swim_zone_offsets(entry.get("pace_zone")) if offset else None
        if zone is not None:  # the step's own zone is the one source of the pace (#782)
            out.append(words["css_off"].format(offset=zone))
        else:
            out.append(
                words["css"] if not offset else words["css_off"].format(offset=f"{offset:+g}")
            )
    if entry.get("lactate"):
        out.append(words["lactate"].format(range=_range(entry["lactate"])))
    if entry.get("rpe"):
        out.append(f"RPE {_range(entry['rpe'])}")
    return ", ".join(out)


class Values:
    """One template's values, as the library's structure code reads them."""

    def __init__(
        self,
        template_id: str,
        values: dict[str, Any],
        lang: str = "nl",
        settings: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.id = template_id
        self.data = values
        self.lang = lang
        # The method's tables that are not templates (``[swim_drills]``, #155).
        self.settings = settings or {}

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def text(self, key: str, lang: str) -> str:
        found = self.data.get(key) or {}
        return found.get(lang, "") if isinstance(found, dict) else ""

    def entry(self, name: str) -> dict[str, Any]:
        return (self.data.get("steps") or {}).get(name) or {}

    def minutes(self, name: str) -> float:
        """A step's length in minutes (``minutes`` or ``seconds``). The method must give it."""
        entry = self.entry(name)
        if "minutes" in entry:
            return entry["minutes"]
        if "seconds" in entry:
            return entry["seconds"] / 60
        raise ValueError(f"the workout method gives no length for {self.id}.steps.{name}")

    def floor(self, name: str) -> float:
        """The shortest a step may be, in minutes (``min_minutes``; none is no floor)."""
        return self.entry(name).get("min_minutes", 0)

    def metres(self, name: str) -> int:
        entry = self.entry(name)
        if "metres" not in entry:
            raise ValueError(f"the workout method gives no distance for {self.id}.steps.{name}")
        return int(entry["metres"])

    def target(self, name: str, bounds: tuple[float, float] | None = None) -> dict | None:
        """The step's target in the workout model's form; ``bounds`` (from parameters) with
        the kind of target the method names in ``target``."""
        entry = self.entry(name)
        if bounds is not None:
            kind = entry.get("target") or next((k for k in TARGETS if k in entry), None)
            if kind is None:
                return None
            return {"type": MODEL_TARGET[kind], "low": bounds[0], "high": bounds[1]}
        for kind in TARGETS:
            if kind in entry:
                low, *rest = entry[kind]
                return {"type": MODEL_TARGET[kind], "low": low, "high": rest[0] if rest else low}
        return None

    def step(
        self,
        name: str,
        kind: str | None = None,
        *,
        minutes: float | None = None,
        metres: int | None = None,
        bounds: tuple[float, float] | None = None,
        cue: str | None = None,
    ) -> dict[str, Any]:
        """One step: its length from the structure (``minutes``/``metres``) or the method,
        the target, cadence and cue from the method."""
        entry = self.entry(name)
        step: dict[str, Any] = {"kind": kind or name}
        if metres is not None:
            step["distance_m"] = metres
        elif minutes is not None:
            step["duration_s"] = round(minutes * 60)
        elif "metres" in entry:
            step["distance_m"] = int(entry["metres"])
        else:
            step["duration_s"] = round(self.minutes(name) * 60)
        # A step of a plan template names its effort; the table says what that is in the
        # athlete's measure (``plan_templates``).
        effort = (self.settings.get(EFFORT) or {}).get(entry.get(EFFORT) or "")
        if effort is not None:
            step[EFFORT] = entry[EFFORT]
            entry = {**entry, "rpe": effort["rpe"]} if effort.get("rpe") else entry
        # A swim keeps its own target: it goes by the swim threshold in every measure.
        if effort is None or effort.get("own"):
            target = self.target(name, bounds)
        else:
            target = effort.get("target")
        if target:
            step["target"] = dict(target)
        if entry.get("cadence"):
            step["cadence"] = list(entry["cadence"])
        text = cue if cue is not None else word(entry.get("cue"), self.lang)
        said = annotation(entry, self.lang)
        if said:
            text = f"{text} ({said})" if text else said
        if text:
            step["cue"] = text
        return step
