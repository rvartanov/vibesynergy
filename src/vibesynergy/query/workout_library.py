"""The workout library: reusable endurance workouts as parametrised templates.

The code here is the **structure** of each template only: which steps in which order, the
repeats, which parameter sets a length, and how the result is rendered (``to_intervals``,
the ``[garmin]`` strength block). Every coaching value is read from the workout method in
the knowledge base when a workout is built (``workout_method``, article ``workout-method``,
#142): cadence bands, cues, % FTP / % LTHR / zones, warm-up and cool-down minutes,
distances, rests, exercises, names, purposes, phases, load, the easier alternative and the
parameters' defaults. An approved change to that article applies to the next workout, with
no code change and no deploy. ``tests/test_workout_method.py`` fails when a coaching value
is written here again.

Targets are relative only (% FTP, % LTHR, HR or pace zone; ICU-6), so a workout scales with
a new threshold. ``render`` returns the intervals.icu text the plan and the Garmin delivery
read, and the ``method`` stamp: which version of the method built it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from vibesynergy.core.timeutil import user_today
from vibesynergy.query import (
    equipment,
    exercise_time,
    garmin_strength,
    gear_line,
    workout_method,
)
from vibesynergy.query.workout_method import Method, Values, word
from vibesynergy.query.workout_model import (
    SWIM_HUNDRED_M,
    Workout,
    swim_seconds,
    to_intervals,
    total_minutes,
)

Steps = list[dict[str, Any]]


def _repeat(times: int, steps: Steps) -> dict:
    return {"kind": "repeat", "times": times, "steps": steps}


@dataclass(frozen=True)
class Template:
    id: str
    sport: str  # run, ride, swim, strength, mobility, core
    build: Callable[..., Steps]  # (values, **params) -> steps
    # Strength and mobility: the [garmin] exercise lines instead of steps (garmin_strength).
    garmin: Callable[..., list[str]] | None = None


# --- structure per template ------------------------------------------------------------------


def _one_step(v: Values, minutes: float) -> Steps:
    return [v.step("work", minutes=minutes)]


def _main_minutes(v: Values, minutes: float, *around: str) -> float | None:
    """The minutes the main step has when the steps ``around`` it keep their own length, or
    None when that is less than its shortest length (``min_minutes`` of the ``work`` step in
    the workout method; without one: when nothing is left). #290 F5: a 20-minute ride with a
    15-minute warm-up and a 10-minute cool-down had a main step of minus five minutes."""
    left = minutes - sum(v.minutes(name) for name in around)
    return left if left > 0 and left >= v.floor("work") else None


def _run_long(v: Values, minutes: float) -> Steps:
    main = _main_minutes(v, minutes, "warmup")
    if main is None:  # too short for a warm-up of its own: the main step alone
        return _one_step(v, minutes)
    return [v.step("warmup"), v.step("work", minutes=main)]


def _run_intervals(
    v: Values, reps: int, work_min: float, rest_min: float, low: float, high: float
) -> Steps:
    return [
        v.step("warmup"),
        _repeat(
            reps,
            [
                v.step("work", minutes=work_min, bounds=(low, high)),
                v.step("recovery", minutes=rest_min),
            ],
        ),
        v.step("cooldown"),
    ]


def _test(v: Values, minutes: float) -> Steps:
    return [v.step("warmup"), v.step("work", minutes=minutes), v.step("cooldown")]


def _ride_endurance(v: Values, minutes: float) -> Steps:
    main = _main_minutes(v, minutes, "warmup", "cooldown")
    if main is None:  # too short for a warm-up and a cool-down of their own (#290 F5)
        return _one_step(v, minutes)
    return [v.step("warmup"), v.step("work", minutes=main), v.step("cooldown")]


def _ride_brick(v: Values, minutes: float, reps: float = 0, work_min: float = 0) -> Steps:
    """The ride of a brick (BRICK-4): a warm-up, then the main set to the end and no
    cool-down, so the run starts straight off the bike's effort. A long brick ride (BRICK-2)
    has ``reps`` race-pace blocks of ``work_min`` minutes in its main set, with the method's
    ``recovery`` step between them; the last block runs to the end. Without the method's
    ``race`` step, or when the blocks are more than half of the main set, it is the plain
    main set."""
    main = _main_minutes(v, minutes, "warmup")
    if main is None:
        return _one_step(v, minutes)
    reps = int(reps)
    if reps >= 1 and work_min > 0 and v.entry("race") and v.entry("recovery"):
        blocks = reps * work_min + (reps - 1) * v.minutes("recovery")
        first = main - blocks
        if blocks + blocks <= main and first >= v.floor("work"):
            out = [v.step("warmup"), v.step("work", minutes=first)]
            for i in range(reps):
                out.append(v.step("race", "work", minutes=work_min))
                if i < reps - 1:
                    out.append(v.step("recovery"))
            return out
    return [v.step("warmup"), v.step("work", minutes=main)]


def _ride_force(v: Values, reps: int, work_min: float, minutes: float) -> Steps:
    main = reps * (work_min + v.minutes("recovery"))
    cool = max(v.floor("cooldown"), minutes - v.minutes("warmup") - main)
    out = [
        v.step("warmup"),
        _repeat(reps, [v.step("work", minutes=work_min), v.step("recovery")]),
    ]
    if cool > 0:  # no minutes left and no shortest cool-down in the method: none
        out.append(v.step("cooldown", minutes=cool))
    return out


def _ride_sweetspot(v: Values, reps: int, work_min: float) -> Steps:
    return [
        v.step("warmup"),
        _repeat(reps, [v.step("work", minutes=work_min), v.step("recovery")]),
        v.step("cooldown"),
    ]


def _ride_ftp_test(v: Values, minutes: float) -> Steps:
    return [
        v.step("warmup"),
        v.step("opener", "work"),
        v.step("recovery"),
        v.step("work", minutes=minutes),
        v.step("cooldown"),
    ]


def _swim_technique(v: Values, drills: int, sets: int, week: int) -> Steps:
    """Technique with this ISO week's drill focus (swim_drills): each drill cue
    ``cue_repeat`` times in a row, by name."""
    from vibesynergy.query import swim_drills

    plan = v.settings[workout_method.SWIM_DRILLS]
    focus = swim_drills.focus_for_week(plan, int(week))
    cues = swim_drills.drill_cues(plan, focus, v.lang)
    each = v.entry("drill").get("cue_repeat") or 1
    pairs = []
    for i in range(int(drills)):
        pairs += [
            v.step("drill", "work", cue=cues[(i // each) % len(cues)]),
            v.step("drill_rest", "rest"),
        ]
    return [
        v.step("warmup"),
        *pairs,
        _repeat(
            sets,
            [
                v.step("hundred", "work", cue=swim_drills.hundred_cue(plan, focus, v.lang)),
                v.step("hundred_rest", "rest"),
            ],
        ),
        v.step("cooldown"),
    ]


def _swim_endurance(v: Values, reps: int, metres: int) -> Steps:
    return [
        v.step("warmup"),
        _repeat(reps, [v.step("work", metres=metres), v.step("rest")]),
        v.step("cooldown"),
    ]


def _swim_css_test(v: Values) -> Steps:
    return [
        v.step("warmup"),
        v.step("long_effort", "work"),
        v.step("rest"),
        v.step("short_effort", "work"),
        v.step("cooldown"),
    ]


def _strength(v: Values, change_over_s: float = 0, **params: Any) -> list[str]:
    """The [garmin] lines: the warm-up, then each exercise of the method in order."""
    warmup = v.entry("warmup")
    lines = []
    if warmup:
        cue = workout_method.word(warmup.get("cue"), v.lang)
        lines.append(f'warmup time={warmup.get("minutes", 0):g}m "{cue}"')
    for ex in v.get("exercises") or []:
        sets = params[ex["sets"]] if isinstance(ex["sets"], str) else ex["sets"]
        if "reps" in ex:
            reps = params[ex["reps"]] if isinstance(ex["reps"], str) else ex["reps"]
            if "reps_max" in ex:
                reps = min(reps, ex["reps_max"])
            amount = f"reps={reps}"
        else:
            amount = f"time={ex['time']}"
        side = f" side={ex['side']}" if ex.get("side") else ""
        pause = ex.get("rest_s", change_over_s)
        rest = f" rest={pause:g}s" if pause else ""
        # The block reads the text in double quotes: a quote or backslash from the athlete's own
        # words (a substitute, an instruction) would break the line.
        label = workout_method.word(ex.get("label"), v.lang)
        label = " ".join(label.replace('"', "'").replace("\\", "/").split())
        lines.append(f'{ex["code"]} sets={sets} {amount}{side}{rest} "{label}"')
    return lines


def _filled(v: Values, minutes: float, lines: Callable[[int], list[str]]) -> list[str]:
    """The lines with the number of sets that comes closest to ``minutes`` (#1111), by what
    the exercises take (``exercise_time``), and never clearly longer. The method's rounds
    (one per ``round_minutes``) are the guide: at most one set more than those."""
    goal = timedelta(minutes=minutes).total_seconds()
    most = max(1, round(minutes / v.get("round_minutes"))) + 1

    def takes(sets: int) -> int:
        return exercise_time.seconds(exercise_time.block_of("\n".join(lines(sets)))) or 0

    fits = [n for n in range(1, most + 1) if takes(n) <= goal + exercise_time.OVER_S]
    return lines(min(fits, key=lambda n: abs(takes(n) - goal), default=1))


def _mobility(v: Values, **params: Any) -> list[str]:
    """A mobility session (#126) on Garmin's mobility sport: the warm-up when the method has
    one, then each exercise of the method. The session's length sets how many times each
    exercise does its ``"sets"``. The method's ``[mobility] change_over_s`` is the rest after
    a set, for an exercise without its own; those rests count in the length."""
    change_over = v.settings.get(workout_method.MOBILITY, {}).get("change_over_s", 0)
    return _filled(
        v,
        params["minutes"],
        lambda sets: [
            garmin_strength.sport_line(garmin_strength.MOBILITY),
            *_strength(v, change_over, sets=sets),
        ],
    )


def _core(v: Values, **params: Any) -> list[str]:
    """A core and stability session (#250): Garmin's strength type, flowing from exercise to
    exercise like mobility; the number of sets as for mobility."""
    return _filled(
        v,
        params["minutes"],
        lambda sets: [garmin_strength.sport_line(garmin_strength.CORE), *_strength(v, sets=sets)],
    )


def _s_one_step(v: Values, minutes: float, **_: Any) -> Steps:
    return _one_step(v, minutes)


def _s_long(v: Values, minutes: float, **_: Any) -> Steps:
    return _run_long(v, minutes)


def _s_intervals(
    v: Values,
    reps: int,
    work_min: float,
    rest_min: float | None = None,
    low: float | None = None,
    high: float | None = None,
    **_: Any,
) -> Steps:
    """Warm-up, ``reps`` x (work, recovery), cool-down (#253). The recovery's length comes
    from ``rest_min`` or the method; the work's bounds from ``low``/``high`` when given."""
    bounds = (low, high) if low is not None and high is not None else None
    rest = v.step("recovery", minutes=rest_min) if rest_min else v.step("recovery")
    steps = [v.step("work", minutes=work_min, bounds=bounds), rest]
    out = [v.step("warmup")] if v.entry("warmup") else []
    out.append(_repeat(reps, steps))
    if v.entry("cooldown"):
        out.append(v.step("cooldown"))
    return out


def _s_endurance(v: Values, minutes: float, **_: Any) -> Steps:
    return _ride_endurance(v, minutes)


def _s_test(v: Values, minutes: float | None = None, **_: Any) -> Steps:
    work = v.step("work", minutes=minutes) if minutes else v.step("work")
    return [v.step("warmup"), work, v.step("cooldown")]


def _s_swim_sets(v: Values, reps: int, metres: int, **_: Any) -> Steps:
    return _swim_endurance(v, reps, metres)


def _s_swim_continuous(v: Values, hundreds: int, **_: Any) -> Steps:
    """Warm-up, one continuous swim of ``hundreds`` x 100 m, cool-down (#738): the open-water
    long swim, without rests."""
    return [
        v.step("warmup"),
        v.step("work", metres=int(hundreds) * SWIM_HUNDRED_M),
        v.step("cooldown"),
    ]


def _s_strides(v: Values, minutes: float, reps: int, **_: Any) -> Steps:
    """An easy run, then ``reps`` short strides with a jog or walk between (#253)."""
    block = reps * (v.minutes("stride") + v.minutes("stride_rest"))
    easy = max(minutes - block, v.floor("work"))
    if easy <= 0:  # too short for the strides after it: the easy run alone (#290 F5)
        return _one_step(v, minutes)
    return [
        v.step("work", minutes=easy),
        _repeat(reps, [v.step("stride", "work"), v.step("stride_rest", "recovery")]),
    ]


def _s_two_part(v: Values, minutes: float, block_minutes: float, **_: Any) -> Steps:
    """Warm-up, an easy part, then a block (race pace) to the end (#253)."""
    warm = v.minutes("warmup") if v.entry("warmup") else 0
    out = [v.step("warmup")] if warm > 0 else []
    first = max(minutes - warm - block_minutes, 0)
    if first > 0:
        out.append(v.step("part_a", "work", minutes=first))
    out.append(v.step("part_b", "work", minutes=block_minutes))
    return out


def _s_long_blocks(
    v: Values, minutes: float, reps: int, work_min: float, rest_min: float, **_: Any
) -> Steps:
    """A long session with blocks near its end: warm-up, an easy part, ``reps`` x (block,
    easy between), an easy end. The easy part takes what is left of ``minutes``."""
    blocks = reps * (work_min + rest_min)
    first = minutes - v.minutes("warmup") - blocks - v.minutes("cooldown")
    if first < 0:
        raise ValueError(f"{reps}x{work_min:g} min does not fit in {minutes:g} minutes")
    block = [v.step("work", minutes=work_min), v.step("recovery", minutes=rest_min)]
    easy = [v.step("part_a", "work", minutes=first)] if first else []
    return [v.step("warmup"), *easy, _repeat(reps, block), v.step("cooldown")]


# The step builder per ``structure`` of a template from the knowledge base (#253).
STRUCTURES: dict[str, Callable[..., Steps]] = {
    "one_step": _s_one_step,
    "long": _s_long,
    "intervals": _s_intervals,
    "endurance": _s_endurance,
    "test": _s_test,
    "swim_sets": _s_swim_sets,
    "swim_continuous": _s_swim_continuous,
    "strides": _s_strides,
    "two_part": _s_two_part,
    "long_blocks": _s_long_blocks,
}


def template(template_id: str, method: Method | None = None) -> Template | None:
    """A template of the library, or one the knowledge base defines with its structure."""
    found = BY_ID.get(template_id)
    if found is not None:
        return found
    values = _method(method).values(template_id)
    # Every mobility session the knowledge base holds (#292), not only the four the library
    # names: the same Garmin mobility workout, built from its exercises.
    if template_id.startswith(workout_method.KB_ONLY_PREFIX + "_") and values.get("exercises"):
        return Template(template_id, "mobility", lambda v, **_: [], garmin=_mobility)
    build = STRUCTURES.get(values.get("structure") or "")
    if build is None or values.get("sport") not in ("run", "ride", "swim"):
        return None
    return Template(template_id, values["sport"], build)


TEMPLATES: tuple[Template, ...] = (
    Template("run_recovery", "run", _one_step),
    Template("run_easy", "run", _one_step),
    Template("run_long", "run", _run_long),
    Template("run_brick", "run", _one_step),
    Template("run_intervals", "run", _run_intervals),
    Template("run_test", "run", _test),
    Template("ride_endurance", "ride", _ride_endurance),
    Template("ride_brick", "ride", _ride_brick),
    Template("ride_force", "ride", _ride_force),
    Template("ride_sweetspot", "ride", _ride_sweetspot),
    Template("ride_ftp_test", "ride", _ride_ftp_test),
    Template("mtb", "ride", _one_step),
    Template("swim_technique", "swim", _swim_technique),
    Template("swim_endurance", "swim", _swim_endurance),
    Template("swim_css_test", "swim", _swim_css_test),
    *(
        Template(f"strength_{name}", "strength", lambda v, **_: [], garmin=_strength)
        for name in ("aa", "mt_a", "mt_b", "ms", "sm")
    ),
    # Mobility (#126): only when the workout method in the knowledge base has them.
    *(
        Template(f"mobility_{name}", "mobility", lambda v, **_: [], garmin=_mobility)
        for name in ("hips", "ankle", "thoracic", "general")
    ),
    # Core and stability (#250): only when the workout method in the knowledge base has them.
    *(
        Template(f"core_{name}", "core", lambda v, **_: [], garmin=_core)
        for name in ("anti_rotation", "hip_stability", "runner", "swimmer")
    ),
)
BY_ID = {template.id: template for template in TEMPLATES}
# intervals.icu's type per sport. Mobility is Yoga there: intervals.icu has no mobility type,
# and Yoga is the one it matches a stretching or mobility activity with (#126).
_ICU_TYPE = {
    "run": "Run",
    "ride": "Ride",
    "swim": "Swim",
    "strength": "WeightTraining",
    "mobility": "Yoga",
    "core": "WeightTraining",  # core and stability (#250)
    "pilates": "Pilates",
    "yoga": "Yoga",
}


def icu_type(sport: str) -> str:
    """intervals.icu's activity type of a sport; a sport it has no type for is a Workout."""
    return _ICU_TYPE.get(sport, "Workout")


def _method(method: Method | None) -> Method:
    return method if method is not None else workout_method.load(None)


def defaults(template_id: str, method: Method | None = None) -> dict[str, Any]:
    """A template's parameters with the method's defaults."""
    return dict(_method(method).values(template_id).get("params") or {})


def _scale(template_id: str, method: Method) -> tuple[str, int, int] | None:
    """The parameter that sets a template's length and its range (``scale`` in the workout
    method, #285), or None: the template has none, or it names no parameter of its own."""
    values = method.values(template_id)
    found = values.get("scale")
    if not isinstance(found, dict) or found.get("param") not in (values.get("params") or {}):
        return None
    return found["param"], int(found["min"]), int(found["max"])


def sizable(template_id: str, method: Method | None = None) -> bool:
    """Whether the plan can ask this template for a length in minutes: it takes ``minutes``,
    or the workout method names the parameter that scales it (#285)."""
    method = _method(method)
    return "minutes" in defaults(template_id, method) or _scale(template_id, method) is not None


def sized(
    template_id: str,
    minutes: float,
    method: Method | None = None,
    *,
    over: float = 0,
    **params: Any,
) -> dict[str, Any]:
    """The parameters that give a session of about ``minutes`` (#285): ``minutes`` itself
    when the template takes it; else the largest value of its ``scale`` parameter whose
    session is not more than ``over`` minutes longer (the caller's rounding), or the
    smallest one. A template that cannot be sized keeps its own length."""
    method = _method(method)
    if "minutes" in defaults(template_id, method):
        return {**params, "minutes": minutes}
    found = template(template_id, method)
    scale = _scale(template_id, method)
    if found is None or scale is None:
        return dict(params)
    name, low, high = scale
    v = Values(found.id, method.values(found.id), "nl", method.settings)
    known = {**(v.get("params") or {}), **params}
    best = low
    for n in range(low, high + 1):
        steps = found.build(v, **{**known, name: n})
        seconds = swim_seconds(steps)
        if seconds > timedelta(minutes=minutes + over).total_seconds():
            break
        best = n
    return {**params, name: best}


def measures_power(template_id: str, method: Method) -> bool:
    """Whether a template is a test of FTP; a ride test by heart rate (MAF) is not."""
    found = template(template_id, method)
    evaluation = method.values(template_id).get("evaluation") if found else None
    return found is not None and found.sport == "ride" and "ftp_pct" in (evaluation or {})


def steps_of(
    template_id: str, params: dict[str, Any], method: Method | None = None
) -> list[dict[str, Any]] | None:
    """The steps a template writes with these parameters, or None when it cannot."""
    method = _method(method)
    found = template(template_id, method)
    if found is None or found.garmin is not None or not method.has(found.id):
        return None
    v = Values(found.id, method.values(found.id), method.lang, method.settings)
    try:
        return found.build(v, **{**(v.get("params") or {}), **params})
    except (TypeError, ValueError, KeyError):  # parameters of an older version of the method
        return None


def without_power(template_id: str, params: dict[str, Any], method: Method, day: date) -> Any:
    """The template and parameters that stand in for a test of FTP on a day without what
    measures power (#256): the method's ``[ride_power] test`` at the test's length. None when
    the test can go on, or is not one of power."""
    rule = method.settings.get(workout_method.RIDE_POWER)
    found = template(template_id, method)
    if not rule or found is None or not method.has(rule["test"]):
        return None
    if not measures_power(template_id, method):
        return None
    if not equipment.missing(rule["equipment"], method.equipment, day):
        return None
    v = Values(found.id, method.values(found.id), method.lang, method.settings)
    minutes = total_minutes(found.build(v, **{**(v.get("params") or {}), **params}))
    return rule["test"], sized(rule["test"], minutes, method)


def progressed(
    template_id: str,
    params: dict[str, Any],
    rule: Any,
    weeks_left: int,
    method: Method | None = None,
    *,
    sized_by_week: bool = False,
) -> dict[str, Any]:
    """``params`` at this week's step of a key session's progression (#789). ``rule``: the
    season method's ``[progression]`` entry of the template, per parameter a list of values;
    ``share``: per step a share of the count of the template's ``scale`` in ``params``, never
    below its minimum. The steps are counted back from the end of the phase (``weeks_left``:
    the load weeks left in it, this one included), so a replan in the middle of a phase keeps
    them; a phase longer than the list starts on its first step. A session the week sizes in
    minutes (``sized_by_week``) keeps that size: only ``share`` applies to it. Without a rule,
    or with one that does not fit the template, ``params`` stay."""
    if not isinstance(rule, dict):
        return params
    out = dict(params)
    for name, values in rule.items():
        if not isinstance(values, list) or not values:
            continue
        step = values[max(len(values) - weeks_left, 0)]
        if isinstance(step, bool) or not isinstance(step, (int, float)) or step <= 0:
            continue
        if name == "share":
            scale = _scale(template_id, _method(method))
            if scale is not None and scale[0] in out:
                out[scale[0]] = max(scale[1], round(out[scale[0]] * min(step, 1)))
        elif name in out and not sized_by_week:
            # The template's own value is the most: an article with a smaller session keeps it.
            usual = out[name]
            known = isinstance(usual, (int, float)) and not isinstance(usual, bool)
            out[name] = min(step, usual) if known else step
    return out


def _leaves(steps: Steps) -> Steps:
    out: Steps = []
    for step in steps:
        out += _leaves(step["steps"]) if step["kind"] == "repeat" else [step]
    return out


def without_length(steps: Steps) -> list[dict[str, Any]]:
    """The steps that have no length above zero (#290 F5). A workout with one cannot be read
    back or sent to a watch, so ``render`` refuses it."""
    return [
        step
        for step in _leaves(steps)
        if not ((step.get("duration_s") or 0) > 0 or (step.get("distance_m") or 0) > 0)
    ] + [s for s in steps if s["kind"] == "repeat" and int(s.get("times") or 0) < 1]


def _half_up(x: float) -> int:
    """A length rounded to whole minutes, a half up (22.5 is 23, not Python's even 22)."""
    return int(Decimal(str(x)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _name_values(values: dict[str, Any], lang: str) -> dict[str, Any]:
    """The parameters as a name shows them: a whole session in whole minutes (#788: a brick run
    sized to 22.5 min is "23'"), the length of one interval (``work_min``, ``rest_min``) as it
    is: "3,5'"; below a minute ``_name`` writes seconds."""
    out: dict[str, Any] = {}
    for key, x in values.items():
        if isinstance(x, float) and "min" in key:
            if key.endswith("_min") and not x.is_integer():
                x = f"{x:g}".replace(".", "," if lang == "nl" else ".")
            else:
                x = _half_up(x)
        out[key] = x
    return out


# An interval's length in a name with its minute mark: ``{work_min}'``.
_INTERVAL = re.compile(r"\{(\w+_min)\}'")


def _name(v: Values, lang: str, values: dict[str, Any]) -> str:
    text = v.text("name", lang) or v.id

    def short(match: re.Match[str]) -> str:
        length = values.get(match.group(1))
        if isinstance(length, float) and 0 < length < 1:
            return f"{round(timedelta(minutes=length).total_seconds())}s"
        return match.group(0)

    try:
        return _INTERVAL.sub(short, text).format(**_name_values(values, lang))
    except (KeyError, IndexError, ValueError):
        return text


def catalogue(lang: str = "nl", method: Method | None = None) -> list[dict[str, Any]]:
    """Every template with what it is for, its phases, load and parameters (from the
    method), and which version of the method that is."""
    method = _method(method)
    out = []
    extra = [
        found
        for tid in method.templates
        if tid not in BY_ID and (found := template(tid, method)) is not None
    ]
    for t in (*TEMPLATES, *extra):
        if not method.has(t.id):
            continue  # a mobility or core template the KB does not have yet (#126, #250)
        v = Values(t.id, method.values(t.id), lang, method.settings)
        params = dict(v.get("params") or {})
        out.append(
            {
                "id": t.id,
                "sport": t.sport,
                "name": _name(v, lang, params),
                "purpose": v.text("purpose", lang),
                "phases": list(v.get("phases") or []),
                "load": v.get("load"),
                "params": params,
                "easier": v.get("easier") or None,
                "kb_rules": list(v.get("kb_rules") or []),
            }
        )
    return out


class EmptiedByLimits(ValueError):
    """The athlete's limits leave none of a workout's exercises (#332): the session is
    dropped with a note, never written empty. ``changed`` names the limits, as in
    ``render``'s ``limits``."""

    def __init__(self, template_id: str, changed: list[dict[str, Any]]) -> None:
        super().__init__(f"the limits leave no exercise of {template_id}")
        self.changed = changed


def _within_limits(
    before: list[dict[str, Any]],
    fitted: list[dict[str, Any]],
    swaps: list[tuple[Any, Any]],
    limits: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[tuple[Any, Any]]]:
    """What the equipment put in the place of a limit's own substitute is held to the limits
    too: an exercise they exclude is left out, one they ask care with says so on its step."""
    from vibesynergy.query import limits as athlete_limits

    # Without their substitutes: that is how this exercise came in.
    rules = [
        {
            **limit,
            "exercises": [
                {k: v for k, v in rule.items() if k != "instead"} for rule in limit["exercises"]
            ],
        }
        for limit in limits
    ]
    kept: list[dict[str, Any]] = []
    refused: list[Any] = []
    for exercise in fitted:
        if any(exercise is old for old in before):
            kept.append(exercise)
            continue
        allowed, _ = athlete_limits.filter_exercises([exercise], rules)
        kept += allowed
        if not allowed:
            refused.append(exercise["label"])
    return kept, [(old, None if new in refused else new) for old, new in swaps]


def _with_kit(method: Method, day: date) -> Method:
    """The method with the swim bag less what the athlete cannot use that day (#256)."""
    off = equipment.unavailable(method.equipment, day)
    plan = method.settings[workout_method.SWIM_DRILLS]
    bag = [k for k in plan["equipment"] if k not in off]
    settings = {**method.settings, workout_method.SWIM_DRILLS: {**plan, "equipment": bag}}
    return replace(method, settings=settings)


def render(
    template_id: str,
    lang: str = "nl",
    method: Method | None = None,
    limits: Any = None,  # list[dict] of limits.exercise_rules; Any so **params type-checks
    on: Any = None,  # date: the session's day; Any for the same reason
    **params: Any,
) -> dict[str, Any]:
    """One workout from a template and the method: name, intervals.icu text, planned
    seconds and the ``method`` stamp (article, version, values taken from the seed).

    ``on``: the session's day, for what the athlete cannot use then (#256; None: today). A
    strength, mobility or core exercise that needs it takes the method's substitute, and the
    notes say so.

    ``limits`` (#332): the athlete's limits in force that day (``limits.exercise_rules``).
    A strength, mobility or core workout leaves out the exercises they exclude and says so
    in its notes; ``limits`` in the result names what each changed (absent: nothing). When
    they leave no exercise at all it raises ``EmptiedByLimits``."""
    if lang not in ("nl", "en"):
        raise ValueError("lang is nl or en")
    method = _method(method)
    found = template(template_id, method)
    if found is None:
        raise ValueError(f"unknown template {template_id!r}; see the catalogue")
    if not method.has(found.id):
        raise ValueError(
            f"{template_id} is not in the workout method yet: add [{template_id}] to the "
            f"knowledge-base article {workout_method.SLUG}"
        )
    if found.id == "swim_technique" and method.equipment:
        method = _with_kit(method, on or user_today())
    data = method.values(found.id)
    swaps: list[tuple[Any, Any]] = []
    off: set[str] = set()
    needs: dict[str, Any] = {}
    if found.sport == "strength":
        needs = (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("needs") or {}
    if found.sport in equipment.FITTED and method.equipment:
        off = equipment.unavailable(method.equipment, on or user_today())
        fitted, swaps = equipment.fit_exercises(data.get("exercises") or [], needs, off)
        if swaps and fitted:
            data = {**data, "exercises": fitted, "cue": data.get("cue_plain") or data.get("cue")}
        else:
            swaps = []
    changed: list[dict[str, Any]] = []
    if limits and (found.garmin is not None or found.sport in ("swim", "core", "strength")):
        from vibesynergy.query import limits as athlete_limits

        if found.garmin is not None:
            kept, changed = athlete_limits.filter_exercises(
                workout_method.localised_exercises(data.get("exercises") or [], lang), limits
            )
            if changed and not kept:
                raise EmptiedByLimits(found.id, changed)
            if changed and off:  # a limit's own substitute can need equipment too
                fitted, more = equipment.fit_exercises(kept, needs, off)
                fitted, more = _within_limits(kept, fitted, more, limits)
                if more and not fitted:
                    raise EmptiedByLimits(found.id, changed)
                kept, swaps = fitted, swaps + more
            if changed:
                data = {**data, "exercises": kept}
        if found.sport in athlete_limits.CUE_SPORTS:  # a limit with no reading: its words (#736)
            changed = [*changed, *athlete_limits.cue_items(limits)]
    # A hill session without a hill keeps its steps and targets, with the words for the flat.
    flat = method.settings.get(workout_method.RUN_FLAT)
    if flat and not (
        found.id in flat["templates"]
        and equipment.missing(flat["equipment"], method.equipment, on or user_today())
    ):
        flat = None
    if flat:
        steps_said = {
            key: {**(data.get("steps") or {}).get(key, {}), "cue": flat[key]}
            for key in ("work", "recovery")
        }
        data = {
            **data,
            "name": flat["name"],
            "cue": flat["cue"],
            "steps": {**(data.get("steps") or {}), **steps_said},
        }
    v = Values(found.id, data, lang, method.settings)
    known = dict(v.get("params") or {})
    unknown = set(params) - set(known)
    if unknown:
        raise ValueError(f"{template_id} takes {', '.join(known) or 'no parameters'}")
    values = {**known, **params}
    for key, value in values.items():
        if not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"{key} must be a positive number")
        if isinstance(value, float) and value.is_integer():
            values[key] = int(value)  # 75.0 over MCP is 75: "Duurrit Z2 75'"
    base = {
        "template": found.id,
        "sport": found.sport,
        "name": _name(v, lang, values),
        "type": _ICU_TYPE[found.sport],
        "load": v.get("load"),
        "easier": v.get("easier") or None,
        "params": values,
        "method": method.stamp(found.id),
    }
    if found.garmin is not None:
        lines = found.garmin(v, **values)
        agreed: list[dict[str, str]] = []
        if method.agreements:  # the athlete's standing agreements about exercises
            from vibesynergy.query import standing_agreements

            lines, agreed = standing_agreements.apply(
                lines,
                method,
                kind=found.sport,
                template=found.id,
                day=on or user_today(),
                lang=lang,
            )
        # The session says how long its exercises take, not the length that was asked (#1111).
        taken = exercise_time.minutes("\n".join(lines))
        # ``params`` keeps what was asked: built again from those it is the same workout.
        if taken is not None:
            values = {**values, "minutes": taken}
            base["name"] = _name(v, lang, values)
        # The gear the exercises name (a mat, a band, a foam roller), as the notes' first
        # line (#112).
        intro = gear_line.add(
            v.text("cue", lang),
            [{"cue": line} for line in [v.text("cue", lang), *lines]],
            found.sport,
            lang,
        )
        if swaps:
            intro = f"{intro}\n{equipment.workout_line(swaps, lang)}".strip()
        if changed:
            from vibesynergy.query import limits as athlete_limits

            intro = "\n".join([intro, *athlete_limits.workout_lines(changed, lang)]).strip()
        text = "\n\n".join(
            [
                intro,
                "[garmin]\n" + "\n".join(lines),
                f"- {values['minutes']}m free",
            ]
        )
        out = {
            **base,
            "text": text,
            "seconds": int(timedelta(minutes=values["minutes"]).total_seconds()),
        }
        if found.sport == "strength":
            out["note"] = (
                "No weights: the plan fills in weight= and src= per loaded exercise when it "
                "stores a session of the coming weeks; vibesynergy_strength_loads (pass this "
                "text as block) shows them."
            )
        if changed:
            out["limits"] = changed
        if agreed:
            out["agreed"] = agreed
        return out
    steps = found.build(v, **values)
    if without_length(steps):
        raise ValueError(
            f"{template_id} with {values} has a step without a length: check the steps of "
            f"[{template_id}] in the knowledge-base article {workout_method.SLUG}"
        )
    # A swim on whole lengths of the athlete's pool (#256); a test keeps its distances, which
    # its outcome is worked out from.
    pool = method.equipment.get("pool_m") if found.sport == "swim" else None
    if pool and "test" not in (v.get("phases") or []):
        for step in _leaves(steps):
            if step.get("distance_m"):
                step["distance_m"] = equipment.whole_lengths(step["distance_m"], pool)
        name = base["name"]
        if values.get("metres"):
            swum = equipment.whole_lengths(values["metres"], pool)
            name = _name(v, lang, {**values, "metres": swum})
        elif hundreds := values.get("hundreds"):  # the name writes them as "2500 m"
            metres = int(hundreds) * SWIM_HUNDRED_M
            name = name.replace(str(metres), str(equipment.whole_lengths(metres, pool)))
        base |= {"name": name, "pool_m": pool}
    # A block that does not fit in the asked length makes the session longer: the name
    # and the parameters say what the steps take (#831).
    if v.get("structure") == "two_part" and total_minutes(steps) > values["minutes"]:
        values["minutes"] = total_minutes(steps)
        base["name"] = _name(v, lang, values)
    intro = v.text("cue", lang)
    if found.id == "swim_technique":  # the week's drill focus explained
        from vibesynergy.query import swim_drills

        plan = method.settings[workout_method.SWIM_DRILLS]
        each = v.entry("drill").get("cue_repeat") or 1
        held = None if method.settings.get(swim_drills.EVERY) else -(-int(values["drills"]) // each)
        intro = swim_drills.intro(
            plan, swim_drills.focus_for_week(plan, int(values["week"])), lang, held
        )
    # A ride without a power meter goes by heart rate (#256); a test of FTP stays as it is.
    power = method.settings.get(workout_method.RIDE_POWER)
    if found.sport == "ride" and power and method.equipment and not v.get("evaluation"):
        gone = equipment.missing(power["equipment"], method.equipment, on or user_today())
        if gone and equipment.by_heart_rate(steps, power):
            line = equipment.fitted_line(word(power["note"], lang), lang)
            intro = f"{intro}\n{line}".strip()
    if flat:
        intro = f"{intro}\n{equipment.fitted_line(word(flat['note'], lang), lang)}".strip()
    # The gear its steps name, as the first line of its notes (#112).
    intro = gear_line.add(intro, steps, found.sport, lang)
    if changed:
        from vibesynergy.query import limits as athlete_limits

        intro = "\n".join([intro, *athlete_limits.workout_lines(changed, lang)]).strip()
    workout = Workout(steps=steps, intro=intro)
    out = {
        **base,
        "text": to_intervals(workout),
        "seconds": swim_seconds(steps),
    }
    if changed:
        out["limits"] = changed
    return out
