"""Strength and pilates reach Garmin with real exercise steps.

intervals.icu pushes a strength session to Garmin as one free step, so the watch shows a
single "Other" block without exercises. The plan therefore carries the session's exercises
in a ``[garmin]`` block in the intervals.icu description, one line per step, with Garmin's
own exercise keys::

    [garmin]
    warmup time=5m "Warming-up: 5' rustig fietsen of roeien"
    SQUAT/GOBLET_SQUAT sets=2 reps=15 rest=75s "Goblet squat"
    PLANK/SIDE_PLANK sets=3 time=30s side=both rest=30s "Zijplank"

or, for a group class without exercises, ``pilates "Pilatesles"`` (also ``yoga``, and for a
fixed moment of the plan builder (#249) ``mobility``, ``strength_training`` and ``cardio``):
one open step that ends when the athlete stops it, so no 60-minute countdown runs during the
class, as a workout of that Garmin sport.
A mobility session (#126) starts with ``sport mobility``: Garmin's own mobility workout type,
with the same exercise lines (Garmin's stretches are in its ``WARM_UP`` category) and
``timed`` lines for a step Garmin has no exercise for (``timed sets=2 time=60s side=both
"Foamroller kuiten"``: a timed step with the text; ``name_timed`` gives it the closest Garmin
exercise from the exercise library, or the watch would call it "Go", #1066).
It flows from step to step, without the lap-button pause between stations a strength
workout has. A core and stability session (#250) starts with
``sport core``: Garmin's strength type with the same flowing steps.
The block ends at the first blank line. Key=value keeps the lines clear of intervals.icu's
own step syntax (``- 10m``, ``4x``), so its parser leaves them as text.

``parse_block`` reads and checks the block against Garmin's exercise catalog; the plan
writes refuse an invalid one. ``run`` (a scheduler service) builds the Garmin workout for
each upcoming session with a block and schedules it on that day under the session's name.
Its name starts with ``MARK`` (#64), so the athlete sees on the watch which workouts are
VibeSynergy's. intervals.icu's Garmin push is off since 7-11-2026. VibeSynergy changes and
deletes on Garmin only the workouts its delivery ledger says it created (#302): a same-day
workout with the same name that is not in the ledger may be a copy intervals.icu pushed
earlier, or the athlete's own, so ``possible_copies`` only names it and the plan horizon
guard shows it for the athlete to remove by hand. The planned load stays on the
intervals.icu event, which still matches the activity.
Delivery reads VibeSynergy's plan itself (#232): ``garmin_strength_delivery`` remembers what
was delivered by plan session id, so a session reaches Garmin whether or not intervals.icu
took its copy. A change to the session replaces ours, a removed session (or one that left the
horizon) takes ours off the calendar. A session that is still planned but lost its block or
steps keeps ours, with state ``no_steps`` and why, until it has valid content again (#445).
Running, cycling and swimming stay with intervals.icu until they are switched on
(``garmin_endurance``).
"""

from __future__ import annotations

import logging
import re
import shlex
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy import i18n
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.query import equipment, evidence
from vibesynergy.store.schema import (
    dataset_state,
    garmin_strength_delivery,
    planned_item,
)

log = logging.getLogger(__name__)

JOB = "garmin_strength"
MARKER = "[garmin]"
LOOKAHEAD_DAYS = 21
# A calendar sync this long after a delivery has had time to normalise it.
SEEN_AFTER = timedelta(minutes=10)
# This many sessions of one month gone at once, with no other scheduled workout left in a
# fresh read of it, is doubt about the reading rather than a removal (#323).
DOUBT_MANY = 2
DESCRIPTION_MAX = 1000
CLASSES = {
    "pilates": (8, "pilates"),
    "yoga": (7, "yoga"),
    # A fixed moment of the plan builder (#249): a class of that kind, one open step.
    "mobility": (11, "mobility"),
    "strength_training": (5, "strength_training"),
    "cardio": (6, "cardio_training"),
}
STRENGTH_SPORT = {"sportTypeId": 5, "sportTypeKey": "strength_training"}
# Garmin's workout sport types a block can choose with a ``sport`` line (#126).
MOBILITY = "mobility"
# Core and stability (#250): Garmin's strength type, but flowing like mobility (no lap-button
# pause between stations) and with ``timed`` lines for what Garmin has no exercise for.
CORE = "core"
SPORTS = {MOBILITY: (11, "mobility"), CORE: (5, "strength_training")}
TIMED = "timed"  # a timed step with its text, for what Garmin has no exercise for
_NO_TARGET = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"}
_TIME = {"conditionTypeId": 2, "conditionTypeKey": "time"}
_REPS = {"conditionTypeId": 10, "conditionTypeKey": "reps"}
_ITERATIONS = {"conditionTypeId": 7, "conditionTypeKey": "iterations"}
_LAP_BUTTON = {"conditionTypeId": 1, "conditionTypeKey": "lap.button"}
_STEP_TYPES = {
    "warmup": (1, "warmup"),
    "cooldown": (2, "cooldown"),
    "interval": (3, "interval"),
    "recovery": (4, "recovery"),
    # What Garmin Connect itself puts between strength sets (python-garminconnect's strength
    # builder does too); a "recovery" step in a strength set shows its next step as "Go" (#715).
    "rest": (5, "rest"),
}
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)(s|m|h)?$")
_SIDES = {"both": ("links", "rechts"), "none": ()}


class BlockError(ValueError):
    """A ``[garmin]`` block that cannot become a Garmin workout."""


def sport_line(sport: str) -> str:
    """The block's first line that makes it a workout of another Garmin sport (mobility)."""
    return f"sport {sport}"


@dataclass
class Step:
    kind: str  # warmup, cooldown, exercise, timed, class
    label: str = ""
    category: str | None = None
    name: str | None = None
    sets: int = 1
    reps: int | None = None
    seconds: int | None = None
    rest: int = 0
    sides: tuple[str, ...] = field(default_factory=tuple)
    weight: tuple[float, str] | None = None  # (value, "kg" or "lb"); None = empty field
    # Where the weight came from (``src=``, #448): one of LOAD_SOURCES, or None when the
    # line does not say. It stays in VibeSynergy; the watch never sees it.
    source: str | None = None
    bodyweight: bool = False  # weight=bw: own body weight, said on purpose (#448)


@dataclass
class Block:
    steps: list[Step]
    sport: str = "strength_training"  # or a class sport (pilates, yoga), or mobility


# Parsing ------------------------------------------------------------------------------------


def block_lines(description: str | None) -> list[str] | None:
    """The block's lines, or None when the description has no ``[garmin]`` marker."""
    lines = (description or "").splitlines()
    for index, line in enumerate(lines):
        if line.strip().lower() == MARKER:
            out: list[str] = []
            for rest in lines[index + 1 :]:
                if not rest.strip():
                    break
                out.append(rest.strip())
            return out
    return None


def intro(description: str | None) -> str:
    """The text Garmin shows: the description's first paragraph, without the block."""
    lines: list[str] = []
    for line in (description or "").splitlines():
        text = line.strip()
        if not text or text.lower() == MARKER or re.match(r"^(\d+\.|-)\s", text):
            break
        lines.append(text)
    return " ".join(lines)[:DESCRIPTION_MAX]


def seconds(value: str) -> int:
    """A duration of the exercise lines (``30s``, ``5m``) in seconds."""
    return _seconds(value, value)


def _seconds(value: str, line: str) -> int:
    match = _DURATION.match(value.strip().lower())
    if not match:
        raise BlockError(f"{line!r}: {value!r} is not a duration such as 30s, 5m or 1h.")
    amount = float(match.group(1))
    unit = match.group(2) or "s"
    seconds = round(amount * {"s": 1, "m": 60, "h": 3600}[unit])
    if seconds <= 0:
        raise BlockError(f"{line!r}: a duration must be more than zero.")
    return seconds


_OPTION = re.compile(r"^\w+$")
_WEIGHT = re.compile(r"^(\d+(?:[.,]\d+)?)(kg|lb)$")
# Garmin's own weight units on a workout step (weightValue is in that unit).
_WEIGHT_UNITS = {
    "kg": {"unitId": 8, "unitKey": "kilogram", "factor": 1000.0},
    "lb": {"unitId": 9, "unitKey": "pound", "factor": 453.59237},
}


def _weight(value: str, line: str) -> tuple[float, str] | None:
    """weight=16kg, 27.5kg, 35lb, or bw (own body weight: the field stays empty)."""
    text = value.strip().lower()
    if text == "bw":
        return None
    match = _WEIGHT.match(text)
    if not match or float(match.group(1).replace(",", ".")) <= 0:
        raise BlockError(f"{line!r}: {value!r} is not a weight such as 16kg, 27.5kg, 35lb or bw.")
    return float(match.group(1).replace(",", ".")), match.group(2)


# Where a strength line's weight came from (``src=``, #448): the steps of the knowledge-base
# article ``strength-load-method`` (recent, older, related), the athlete's baseline or test,
# or the basic level without history.
LOAD_SOURCES = ("recent", "older", "related", "baseline", "test", "max", "estimate", "basic")


def _source(value: str, line: str) -> str:
    text = value.strip().lower()
    if text not in LOAD_SOURCES:
        raise BlockError(f"{line!r}: src is one of {', '.join(LOAD_SOURCES)}.")
    return text


def _count(value: str, key: str, line: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise BlockError(f"{line!r}: {key} must be a whole number of at least 1.")
    return int(value)


def _split(line: str) -> tuple[str, dict[str, str], str]:
    try:
        parts = shlex.split(line)
    except ValueError as exc:
        raise BlockError(f"{line!r}: {exc}.") from exc
    if not parts:
        raise BlockError("An empty block line.")
    head, options, label = parts[0], {}, ""
    for part in parts[1:]:
        key, sep, value = part.partition("=")
        if sep and _OPTION.match(key):  # a text may hold an equals sign of its own
            options[key.lower()] = value.strip()
        elif not label:
            label = part
        else:
            raise BlockError(f"{line!r}: put the text in one pair of quotes.")
    return head, options, label


def _known(options: dict[str, str], allowed: set[str], line: str) -> None:
    unknown = sorted(set(options) - allowed)
    if unknown:
        raise BlockError(
            f"{line!r}: unknown {', '.join(unknown)}; use {', '.join(sorted(allowed))}."
        )


def _exercise(head: str, line: str) -> tuple[str, str]:
    from vibesynergy.query.workouts import _load_catalog

    labels, _ = _load_catalog()
    category, sep, name = head.upper().partition("/")
    if sep:
        if (category, name) not in labels:
            raise BlockError(f"{line!r}: {head} is not in Garmin's exercise library.")
        return category, name
    matches = sorted(cat for cat, ex in labels if ex == category)
    if len(matches) == 1:
        return matches[0], category
    if not matches:
        raise BlockError(f"{line!r}: {head} is not in Garmin's exercise library.")
    choices = ", ".join(f"{cat}/{category}" for cat in matches)
    raise BlockError(f"{line!r}: {head} is in more than one category; write one of {choices}.")


def parse_block(description: str | None) -> Block | None:
    """The block as steps, or None without a marker. Raises BlockError when it is invalid."""
    lines = block_lines(description)
    if lines is None:
        return None
    if not lines:
        raise BlockError("The [garmin] block is empty; put one step per line under it.")
    steps: list[Step] = []
    sport = "strength_training"
    for index, line in enumerate(lines):
        head, options, label = _split(line)
        word = head.lower()
        if word == "sport":
            _known(options, set(), line)
            if index or label.lower() not in SPORTS:
                raise BlockError(
                    f"{line!r}: 'sport {MOBILITY}' or 'sport {CORE}' is the block's first "
                    "line, or not there."
                )
            sport = label.lower()
            continue
        if word == TIMED:
            _known(options, {"sets", "time", "rest", "side"}, line)
            if "time" not in options or not label:
                raise BlockError(
                    f"{line!r}: a timed step has a time, such as time=60s, and a text."
                )
            side = options.get("side", "none").lower()
            if side not in _SIDES:
                raise BlockError(f"{line!r}: side is both or none.")
            steps.append(
                Step(
                    TIMED,
                    label,
                    sets=_count(options.get("sets", "1"), "sets", line),
                    seconds=_seconds(options["time"], line),
                    rest=_seconds(options["rest"], line) if "rest" in options else 0,
                    sides=_SIDES[side],
                )
            )
            continue
        if word in CLASSES:
            _known(options, {"time"}, line)
            if len(lines) != 1:
                raise BlockError(f"{line!r}: a {word} class is the only line in its block.")
            # A group class runs as long as the class does: time= is accepted (older
            # blocks carry it) but the step stays open.
            if "time" in options:
                _seconds(options["time"], line)
            sport = word
            steps.append(Step("class", label or word.capitalize()))
            continue
        if word in ("warmup", "cooldown"):
            _known(options, {"time"}, line)
            if "time" not in options:
                raise BlockError(f"{line!r}: give the {word} a time, such as time=5m.")
            steps.append(Step(word, label, seconds=_seconds(options["time"], line)))
            continue
        _known(options, {"sets", "reps", "time", "rest", "side", "weight", "src"}, line)
        category, name = _exercise(head, line)
        if ("reps" in options) == ("time" in options):
            raise BlockError(f"{line!r}: give either reps=… or time=…, not both or neither.")
        side = options.get("side", "none").lower()
        if side not in _SIDES:
            raise BlockError(f"{line!r}: side is both or none.")
        steps.append(
            Step(
                "exercise",
                label,
                category=category,
                name=name,
                sets=_count(options.get("sets", "1"), "sets", line),
                reps=_count(options["reps"], "reps", line) if "reps" in options else None,
                seconds=_seconds(options["time"], line) if "time" in options else None,
                rest=_seconds(options["rest"], line) if "rest" in options else 0,
                sides=_SIDES[side],
                weight=_weight(options["weight"], line) if "weight" in options else None,
                source=_source(options["src"], line) if "src" in options else None,
                bodyweight=options.get("weight", "").strip().lower() == "bw",
            )
        )
    if any(step.kind == "class" for step in steps):
        return Block(steps, sport)
    if sport == "strength_training" and not any(step.kind == "exercise" for step in steps):
        raise BlockError("The [garmin] block has no exercise; add at least one.")
    if sport in SPORTS and not any(step.kind in ("exercise", TIMED) for step in steps):
        raise BlockError("The [garmin] block has no exercise or timed step; add at least one.")
    return Block(steps, sport)


def _nameless(block: Block) -> list[Step]:
    return [s for s in block.steps if s.kind == TIMED and not s.category]


def name_timed(engine, block: Block) -> list[Step]:
    """Give each ``timed`` step the Garmin exercise the exercise library names for it, and
    return the steps that stay without one. Garmin takes a step without an exercise, but the
    watch then calls it "Go" and the athlete cannot see what to do (#1066)."""
    from vibesynergy.query import exercise_library
    from vibesynergy.query.workouts import _load_catalog

    if not _nameless(block):
        return []
    library = exercise_library.load(engine)
    known, _ = _load_catalog()
    for step in _nameless(block):
        code = exercise_library.watch_code(library, step.label)
        category, _sep, name = (code or "").partition("/")
        if (category, name) in known:
            step.category, step.name = category, name
    return _nameless(block)


# The kit in Garmin's exercise name, and the words that name it in a step text (NL and EN).
_KIT_WORDS = {
    "barbell": ("barbell", "stang"),
    "dumbbell": ("dumbbell", "halter"),
    "kettlebell": ("kettlebell",),
}


def _kit_of_name(name: str) -> str | None:
    return next((kit for kit in _KIT_WORDS if kit.upper() in name), None)


def _kits_in_text(text: str) -> set[str]:
    low = text.lower()
    return {kit for kit, words in _KIT_WORDS.items() if any(w in low for w in words)}


def check_description(description: str | None) -> None:
    """For the plan writes: refuse a description whose block would not reach Garmin, or
    whose step text names other kit than the Garmin exercise (a barbell
    Bulgarian split squat that said "dumbbells" in its text)."""
    block = parse_block(description)
    for step in block.steps if block else []:
        if step.kind != "exercise" or not step.name:
            continue
        kit = _kit_of_name(step.name)
        said = _kits_in_text(step.label or "")
        if kit and said and kit not in said:
            other = " or ".join(sorted(said))
            raise BlockError(
                f"{step.category}/{step.name}: the text says {other} but the exercise is a "
                f"{kit} one. Pick the {other} exercise, or change the text."
            )


# What reaches the watch -----------------------------------------------------------------------

# Sport families whose sessions reach the watch only with a ``[garmin]`` block (VibeSynergy
# delivers them itself), and those that need steps (intervals.icu step lines).
BLOCK_FAMILIES = ("strength", "core", "mobility")
STEP_FAMILIES = ("run", "ride", "swim")
NO_STEPS = "no_steps"  # the delivery ledger's state, and the plan horizon's cause
NO_BLOCK = "no [garmin] exercise block"
NO_STEP_LINES = "no steps"
_WHAT_TO_ADD = {
    NO_BLOCK: "add a [garmin] block with one exercise line per step (or, for a group class, "
    'the one line `pilates "Pilatesles"`)',
    NO_STEP_LINES: "add intervals.icu step lines, each with a length and a target (such as "
    "`- 60m Z2 HR`)",
}


def watch_gap(sport: str | None, description: str | None) -> str | None:
    """Why a session of this sport (intervals.icu's type or a sport family) cannot reach
    the watch as planned, or None when it can: ``NO_BLOCK``, ``NO_STEP_LINES`` or the block's
    error. The one check behind the plan writes' refusal (#445), the delivery that keeps a
    workout instead of withdrawing it, the plan horizon's ``no_steps`` and the plan checks
    (``workout.watch``, ``workout.parses``). Other sports (a walk, "Other") need nothing."""
    from vibesynergy.query import workout_model
    from vibesynergy.query.plan import family

    kind = family(sport)
    if kind in BLOCK_FAMILIES:
        try:
            block = parse_block(description)
        except BlockError as exc:
            return str(exc)
        return NO_BLOCK if block is None else None
    if kind in STEP_FAMILIES and not workout_model.parse_intervals(description).steps:
        return NO_STEP_LINES
    return None


def refuse_off_watch(sport: str | None, description: str | None) -> None:
    """For the plan writes: refuse a session of a delivered sport that would not reach the
    watch (#445), saying what to add and where the writing rules are."""
    gap = watch_gap(sport, description)
    if gap:
        todo = _WHAT_TO_ADD.get(gap, "correct the [garmin] block")
        raise BlockError(
            f"This {sport or 'session'} would not reach the watch ({gap}): {todo}, or pass a "
            "template_id from vibesynergy_workout_library. The writing rules are in the "
            "knowledge base article intervals-icu-workout-authoring (vibesynergy_kb_get)."
        )


# Building -----------------------------------------------------------------------------------


def _step(
    kind: str, description: str, *, seconds: int | None = None, reps: int | None = None
) -> dict:
    type_id, type_key = _STEP_TYPES[kind]
    step: dict[str, Any] = {
        "type": "ExecutableStepDTO",
        "stepType": {"stepTypeId": type_id, "stepTypeKey": type_key},
        "targetType": dict(_NO_TARGET),
    }
    if description:
        step["description"] = description[:DESCRIPTION_MAX]
    if reps is not None:
        step["endCondition"] = dict(_REPS)
        step["endConditionValue"] = float(reps)
    else:
        step["endCondition"] = dict(_TIME)
        step["endConditionValue"] = float(seconds or 0)
    return step


def _rest_text(seconds: int) -> str:
    minutes, rest = divmod(seconds, 60)
    if not minutes:
        return f"{rest}s"
    return f"{minutes} min" if not rest else f"{minutes}:{rest:02d} min"


def _tr(lang: str) -> i18n.Translator:
    """The words VibeSynergy itself puts on the watch, in the athlete's language (#273):
    English when chosen, else Dutch. Exercise and step texts are the workout's own."""
    return i18n.translator("en" if lang == "en" else "nl")


def _exercise_steps(step: Step, *, last_rest: bool = True, lang: str = "nl") -> list[dict]:
    """The sets of one exercise. ``last_rest`` False: the last set has no timed rest, because
    a lap recovery (a new station) or the end of the workout follows."""
    sides = step.sides or ("",)
    work: list[dict] = []
    for side in sides:
        text = f"{step.label}, {side}" if side and step.label else step.label or side
        entry = _step("interval", text, seconds=step.seconds, reps=step.reps)
        if step.category:  # a timed step the library has no Garmin exercise for has none
            entry["category"] = step.category
            entry["exerciseName"] = step.name
        if step.weight:
            entry["weightValue"] = step.weight[0]
            entry["weightUnit"] = dict(_WEIGHT_UNITS[step.weight[1]])
        work.append(entry)
    tr = _tr(lang)
    text = str(tr("Rest {s}s", s=step.rest))
    rest = [_step("rest", text, seconds=step.rest)] if step.rest else []
    skip = bool(rest) and not last_rest
    if step.sets == 1:
        return work if skip else [*work, *rest]
    # Garmin's own "skip last rest": the watch shows 3 of 3 sets and leaves out the last rest.
    return [_repeat(step.sets, [*work, *rest], skip_last_rest=skip)]


def _repeat(times: int, steps: list[dict], *, skip_last_rest: bool = False) -> dict:
    group = {
        "type": "RepeatGroupDTO",
        "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat"},
        "numberOfIterations": times,
        "smartRepeat": False,
        "endCondition": dict(_ITERATIONS),
        "workoutSteps": steps,
    }
    if skip_last_rest:
        group["skipLastRestStep"] = True
    return group


def _number(steps: list[dict], start: int = 1) -> int:
    order = start
    for step in steps:
        step["stepOrder"] = order
        order += 1
        if step["type"] == "RepeatGroupDTO":
            order = _number(step["workoutSteps"], order)
    return order


def _lap_recovery(rest: int = 0, lang: str = "nl") -> dict:
    """Garmin's "Herstel" step that waits for the lap button. After a set that had a timed
    rest, the rest becomes its text: the minimum before pressing lap."""
    tr = _tr(lang)
    text = str(tr("Rest at least {rest}, then Lap", rest=_rest_text(rest))) if rest else ""
    step = _step("rest", text)
    step["endCondition"] = dict(_LAP_BUTTON)
    step.pop("endConditionValue", None)
    return step


def build_workout(
    name: str, description: str | None, block: Block, lang: str = "nl"
) -> dict[str, Any]:
    """Garmin Connect workout JSON for one session."""
    if block.sport in CLASSES or block.sport in SPORTS:
        type_id, type_key = {**CLASSES, **SPORTS}[block.sport]
        sport = {"sportTypeId": type_id, "sportTypeKey": type_key}
    else:
        sport = dict(STRENGTH_SPORT)
    steps: list[dict] = []
    previous: str | None = None
    station: tuple | None = None
    rest_before = 0
    for index, step in enumerate(block.steps):
        if block.sport in SPORTS and step.kind in ("exercise", TIMED):
            # Mobility and core flow from one exercise to the next on the floor: no
            # lap-button pause between stations; each step's own rest, if the method gives one.
            # A mobility session ends on its last exercise, not on a change-over.
            last = block.sport == MOBILITY and index == len(block.steps) - 1
            steps.extend(_exercise_steps(step, last_rest=not last, lang=lang))
        elif step.kind == "exercise":
            # Time to walk to the next station and set up: Garmin's own "Herstel" step that
            # waits for the lap button, after the warm-up and between exercises. A
            # warm-up set and a work set of the same exercise are one station: no pause.
            here = (step.category, step.name)
            if previous == "warmup" or (previous == "exercise" and here != station):
                steps.append(_lap_recovery(rest_before, lang))
            station = here
            # The last set skips its timed rest when a lap recovery or the end comes next:
            # one rest, until lap, with the minimum as its text.
            after = block.steps[index + 1] if index + 1 < len(block.steps) else None
            ends = after is None or (
                after.kind == "exercise" and (after.category, after.name) != here
            )
            steps.extend(_exercise_steps(step, last_rest=not ends, lang=lang))
            rest_before = step.rest if ends else 0
        elif step.kind == "class":
            open_step = _step("interval", step.label)
            open_step["endCondition"] = dict(_LAP_BUTTON)
            open_step.pop("endConditionValue", None)
            steps.append(open_step)
        else:
            steps.append(_step(step.kind, step.label, seconds=step.seconds))
        previous = step.kind
    _number(steps)
    workout: dict[str, Any] = {
        "workoutName": name,
        "sportType": sport,
        "workoutSegments": [{"segmentOrder": 1, "sportType": dict(sport), "workoutSteps": steps}],
    }
    if text := intro(description):
        workout["description"] = text
    return workout


def fingerprint(name: str, day: date, block: Block, description: str | None) -> str:
    return evidence.digest(
        {
            "name": name,
            "date": day.isoformat(),
            "intro": intro(description),
            "sport": block.sport,
            # Without a weight a step hashes as before weight= existed (no redelivery); the
            # weight's source (src=, #448) and weight=bw never reach the watch beyond an empty
            # weight field, so they never redeliver.
            "steps": [
                {
                    k: v
                    for k, v in asdict(step).items()
                    if k not in ("source", "bodyweight") and (k != "weight" or v is not None)
                }
                for step in block.steps
            ],
            # Lap-button recovery between stations (5 Nov 2026): redeliver once.
            # 2: one station, one pause; 3: no timed rest before lap (#57);
            # 4: that rest skipped with Garmin's skipLastRestStep instead of a written-out set;
            # 5: Garmin's "rest" step type between strength sets (#715)
            "transitions": 5,
            # Mobility rests became Garmin's "rest" step, none after the last exercise.
            **(
                {"mobility_rest": 1}
                if block.sport == MOBILITY and any(step.rest for step in block.steps)
                else {}
            ),
            # Classes became one open step (2 Nov 2026): redeliver the timed ones once.
            **({"open": True} if any(step.kind == "class" for step in block.steps) else {}),
        }
    )


# Delivery -----------------------------------------------------------------------------------


def garmin_connected(rt) -> bool:
    try:
        return "garmin" in rt.registry.enabled_ids() and rt.registry.get("garmin").configured()
    except Exception:
        return False


def due(rt) -> bool:
    return garmin_connected(rt)


def _api(rt):
    from vibesynergy.sources.garmin.client import connect

    return connect(SecretStore(rt.settings.secrets_dir, "garmin"))


# Every workout VibeSynergy puts on Garmin starts with a mark (#64), so on the watch and in
# Garmin Connect it stands apart from Garmin Coach and the athlete's own workouts. The athlete
# picks it in Settings: one for everything (portal preference ``garmin_mark``, #66; this one
# when none is chosen) or one per workout type (``garmin_marks``, #68; ``TYPE_MARKS`` fill in).
MARK = "\u26a1"
TYPE_MARKS = {
    "strength_training": "\U0001f3cb\ufe0f",
    "pilates": "\U0001f938",
    "yoga": "\U0001f9d8",
    "mobility": "\U0001f9d8",
    "run": "\U0001f3c3",
    "ride": "\U0001f6b4",
    "swim": "\U0001f3ca",
}
# Every combined workout (a brick, duathlon, triathlon, ...) is multisport (#72): its mark is
# the sports' marks in order (ride then run: the ride's and the run's), unless the athlete set a
# fixed multisport mark (``garmin_marks["multisport"]``).
MULTISPORT = "multisport"
# One mark for everything, a mark per workout type (missing types: ``TYPE_MARKS``), or no
# mark at all (``""``).
Marks = str | dict[str, str] | None


def mark_of(marks: Marks, kind: str | tuple[str, ...]) -> str:
    """The mark for a workout type, or for a combined workout given its sports in order."""
    if isinstance(marks, dict):
        if isinstance(kind, tuple):
            fixed = (marks.get(MULTISPORT) or "").strip()
            return fixed or "".join(mark_of(marks, sport) for sport in kind)
        return (marks.get(kind) or TYPE_MARKS.get(kind) or MARK).strip()
    if marks == "":
        return ""
    return (marks or MARK).strip()


def marked(name: str, marks: Marks = MARK, kind: str | tuple[str, ...] = "") -> str:
    """The Garmin name for a VibeSynergy workout: its mark in front, once (none: the name)."""
    plain = name.strip()
    mark = mark_of(marks, kind)
    if not mark or plain.startswith(mark):
        return plain
    return f"{mark} {plain}"


def marks_from(stored: dict) -> Marks:
    """The marks from the portal preferences: per type, none, or the one mark."""
    mode = stored.get("garmin_mark_mode")
    if mode == "none":
        return ""
    if mode == "per_type":
        return {**TYPE_MARKS, **(stored.get("garmin_marks") or {})}
    return stored.get("garmin_mark") or MARK


def pool_of(data_dir: Any) -> float:
    """The length of the athlete's pool (#256), which the watch counts its lengths with."""
    from vibesynergy.query import plan_builder

    return equipment.pool_m(plan_builder.chosen_settings(data_dir).get("equipment"))


def mark_for(data_dir) -> Marks:
    """The athlete's chosen mark(s)."""
    from vibesynergy.portal import prefs

    return marks_from(prefs.load(data_dir))


def name_key(name: str | None) -> str:
    """A name without leading symbols, for comparing ours with intervals.icu's copies."""
    return " ".join(re.sub(r"^\W+", "", name or "").casefold().split())


def desired(
    engine, today: date, lookahead: int = LOOKAHEAD_DAYS, mark: Marks = MARK, lang: str = "nl"
) -> dict[str, dict[str, Any]]:
    """Upcoming sessions of VibeSynergy's plan with a valid block, by session id (#232).
    The content is the plan's own (#111).

    ``lang``: the language of VibeSynergy's own words in an upload. It is not part of the
    fingerprint: a language choice alone never sends a delivered workout again (#273)."""
    from vibesynergy.query import plan_model

    out: dict[str, dict[str, Any]] = {}
    rows = plan_model.delivery_rows(engine, today, today + timedelta(days=lookahead))
    for row in rows:
        try:
            block = parse_block(row.description)
        except BlockError as exc:
            log.warning("Garmin strength: session %s has an invalid block (%s)", row.id, exc)
            continue
        if block is None:
            continue
        name_timed(engine, block)
        # The mark of Garmin's own type: a core session (#250) is a strength workout there.
        kind = SPORTS[block.sport][1] if block.sport in SPORTS else block.sport
        name = marked((row.name or "").strip() or "Kracht", mark, kind)
        out[str(row.id)] = {
            "session_id": str(row.id),
            "date": row.date,
            "name": name,
            "workout": build_workout(name, row.description, block, lang),
            "fingerprint": fingerprint(name, row.date, block, row.description),
        }
    return out


def off_watch(engine, today: date, lookahead: int = LOOKAHEAD_DAYS) -> dict[str, str]:
    """Upcoming sessions of a delivered sport that cannot reach the watch, by session id,
    with why (``watch_gap``): a strength, mobility or core session without a valid block,
    a run, ride or swim without steps (#445)."""
    out: dict[str, str] = {}
    for row in _window_rows(engine, today, lookahead):
        gap = watch_gap(row.type, row.description)
        if gap:
            out[str(row.id)] = gap
    return out


def _deliveries(engine) -> dict[str, dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(select(garmin_strength_delivery)).mappings().all()
    return {row["session_id"]: dict(row) for row in rows}


def _save(engine, key: str, **values: Any) -> None:
    values["updated_at"] = utc_now()
    with engine.begin() as conn:
        found = conn.execute(
            select(garmin_strength_delivery.c.session_id).where(
                garmin_strength_delivery.c.session_id == key
            )
        ).first()
        if found:
            conn.execute(
                garmin_strength_delivery.update()
                .where(garmin_strength_delivery.c.session_id == key)
                .values(**values)
            )
        else:
            conn.execute(garmin_strength_delivery.insert().values(session_id=key, **values))


def _garmin_day(engine, day: date) -> list[dict[str, Any]]:
    """Garmin's scheduled workouts on a day, as the last calendar sync saw them."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(planned_item.c.source_id, planned_item.c.title, planned_item.c.extra).where(
                planned_item.c.source == "garmin",
                planned_item.c.kind == "workout",
                planned_item.c.date == day,
            )
        ).all()
    out = []
    for row in rows:
        _, _, ident = str(row.source_id).partition(":")
        if ident.isdigit():
            workout_id = (row.extra or {}).get("workoutId")
            out.append(
                {
                    "scheduled_id": int(ident),
                    "title": row.title or "",
                    "workout_id": _as_int(workout_id),
                }
            )
    return out


def _calendar_synced_at(engine):
    with engine.connect() as conn:
        return conn.execute(
            select(dataset_state.c.last_success_at).where(
                dataset_state.c.source == "garmin",
                dataset_state.c.dataset == "scheduled_workouts",
            )
        ).scalar()


def _went_missing(engine, row: dict[str, Any], read) -> bool:
    """A delivered workout that a complete Garmin calendar read no longer lists (#323): the
    read started at least ``SEEN_AFTER`` after the delivery, covered the day it was
    delivered on, finished without an error and was not doubtful. A windowed, failed,
    running or doubtful read never counts."""
    if row.get("state") != "delivered" or not row.get("scheduled_id"):
        return False
    if read is None or not read.complete:
        return False
    updated, day = row.get("updated_at"), row.get("event_date")
    if updated is None or day is None:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=read.started_at.tzinfo)
    if read.started_at < updated + SEEN_AFTER or not read.covers(day):
        return False
    listed = {item["scheduled_id"] for item in _garmin_day(engine, day)}
    return int(row["scheduled_id"]) not in listed


def _confirm_gone(api, rows: dict[str, dict[str, Any]]) -> tuple[set[str], set[str]]:
    """Ask Garmin again before putting anything back (#323): the sessions a fresh read of
    their months confirms gone, and the ones in doubt. A month that cannot be read, or whose
    fresh reply holds no scheduled workout at all while ``DOUBT_MANY`` or more sessions
    would go back, is doubt: nothing of it is put back in this round."""
    from vibesynergy.sources.garmin import calendar_read

    months: dict[tuple[int, int], list[str]] = {}
    for key, row in rows.items():
        day = row["event_date"]
        months.setdefault((day.year, day.month), []).append(key)
    gone: set[str] = set()
    doubted: set[str] = set()
    for (year, month), keys in sorted(months.items()):
        try:
            reply = api.get_scheduled_workouts(year, month)
        except Exception as exc:
            log.warning("Garmin: calendar %d-%02d not read again (%s)", year, month, exc)
            doubted.update(keys)
            continue
        if len(keys) >= DOUBT_MANY and not calendar_read.workout_items(reply):
            # Several sessions and every other scheduled workout gone at once: more likely
            # a reply that left them out than an athlete clearing the month.
            log.warning("Garmin: calendar %d-%02d again without scheduled workouts", year, month)
            doubted.update(keys)
            continue
        listed = calendar_read.listed_ids(reply)
        gone.update(k for k in keys if int(rows[k]["scheduled_id"]) not in listed)
    return gone, doubted


def _gone(exc: Exception) -> bool:
    text = str(exc)
    return "404" in text or "NotFound" in text


def _unschedule(api, scheduled_id: int) -> None:
    try:
        api.unschedule_workout(scheduled_id)
    except Exception as exc:
        if not _gone(exc):
            raise


def _delete(api, workout_id: int) -> None:
    try:
        api.delete_workout(workout_id)
    except Exception as exc:
        if not _gone(exc):
            raise


def _withdraw(api, row: dict[str, Any]) -> None:
    """Take a delivered workout off the calendar and out of the library. ``row`` is a ledger
    row: only the ids VibeSynergy recorded when it created them are touched (#302)."""
    if row.get("scheduled_id"):
        _unschedule(api, int(row["scheduled_id"]))
    if row.get("workout_id"):
        _delete(api, int(row["workout_id"]))


def possible_copies(engine, wanted: dict[str, dict]) -> list[dict[str, Any]]:
    """Garmin workouts that may be a second copy of a session VibeSynergy delivers (#302).

    On a day with a delivered session, a scheduled workout with the same name (marks aside)
    that the delivery ledger does not know as ours could be intervals.icu's earlier push
    (before 7-11-2026), but just as well the athlete's own workout, Garmin Coach's or another
    app's: a name and a day prove nothing. VibeSynergy changes and deletes on Garmin only
    what its ledger says it created, so these are left alone and only named: the plan
    horizon guard shows them as "twice on your Garmin" for the athlete to remove by hand.
    """
    names: dict[date, set[str]] = {}
    for want in wanted.values():
        name = name_key(str(want["workout"].get("workoutName") or ""))
        if name:
            names.setdefault(want["date"], set()).add(name)
    ours_scheduled, ours_workouts = set(), set()
    for row in _deliveries(engine).values():
        if row.get("scheduled_id"):
            ours_scheduled.add(int(row["scheduled_id"]))
        if row.get("workout_id"):
            ours_workouts.add(int(row["workout_id"]))
    found: list[dict[str, Any]] = []
    for day, wanted_names in sorted(names.items()):
        for item in _garmin_day(engine, day):
            if item["scheduled_id"] in ours_scheduled or item["workout_id"] in ours_workouts:
                continue
            if name_key(item["title"]) not in wanted_names:
                continue
            log.info("Garmin: %s (%s) is not VibeSynergy's; left alone", item["title"], day)
            found.append({"date": day.isoformat(), "title": item["title"]})
    return found


def _id(payload: Any, *keys: str) -> int | None:
    if isinstance(payload, dict):
        for key in keys:
            if (value := _as_int(payload.get(key))) is not None:
                return value
    return None


def _as_int(value: Any) -> int | None:
    text = str(value or "")
    return int(text) if text.isdigit() else None


class _Lazy:
    """Logs in to Garmin only when a run has something to write."""

    def __init__(self, factory):
        self._factory = factory
        self._api = None

    def __getattr__(self, name: str):
        if self._api is None:
            self._api = self._factory()
        return getattr(self._api, name)


def _gone_from_garmin(
    engine, api, wanted: dict[str, dict], known: dict[str, dict], stopped: bool, result: dict
) -> set[str]:
    """The unchanged delivered sessions that were really removed from Garmin (#110, #323).

    The stored calendar must judge them missing in a complete read (``_went_missing``), and
    a fresh read of their months must agree. While the mirror is held they wait for the
    athlete (``held``); in doubt they wait for a calendar read that starts later
    (``doubted``)."""
    from vibesynergy.sources.garmin import calendar_read

    read = calendar_read.latest(engine)
    candidates: dict[str, dict[str, Any]] = {}
    for key, want in wanted.items():
        row = known.get(key) or {}
        if row.get("fingerprint") != want["fingerprint"]:
            continue  # VibeSynergy replaces it anyway: its own doing, never a put-back
        if not _went_missing(engine, row, read):
            continue
        if stopped:
            # Another app keeps removing it (#110): wait for the athlete. A change
            # VibeSynergy made to the session itself still goes out.
            result.setdefault("held", []).append(key)
            continue
        candidates[key] = row
    if not candidates:
        return set()
    gone, doubted = _confirm_gone(api, candidates)
    for key in sorted(doubted):
        # Wait for a calendar read that starts after now before judging it again.
        _save(engine, key)
        result.setdefault("doubted", []).append(key)
    still_there = set(candidates) - gone - doubted
    for key in sorted(still_there):
        log.info("Garmin: session %s is still on Garmin; the stored calendar missed it", key)
        _save(engine, key)
    return gone


def _gone_for_retry(
    engine, api, wanted: dict[str, dict], known: dict[str, dict], result: dict
) -> set[str]:
    """A retry of one session (#444): when it is recorded as delivered and unchanged, ask
    Garmin's calendar now whether it is really there. Gone means deliver it again; a
    calendar that cannot be read leaves it as it is, with the reason in the ledger."""
    gone: set[str] = set()
    for key, want in wanted.items():
        row = known.get(key) or {}
        if (
            row.get("state") != "delivered"
            or row.get("fingerprint") != want["fingerprint"]
            or not row.get("scheduled_id")
            or not row.get("event_date")
        ):
            continue
        found = on_garmin(api, row)
        if found is False:
            gone.add(key)
        elif found is None:
            result.setdefault("doubted", []).append(key)
            _save(engine, key, last_error="Garmin's calendar could not be read to check it")
    return gone


def on_garmin(api, row: dict[str, Any]) -> bool | None:
    """Whether Garmin's own calendar lists the workout the ledger row recorded: True or
    False after a fresh read, None when it cannot be read or the row has no schedule."""
    from vibesynergy.sources.garmin import calendar_read

    if not row.get("scheduled_id") or not row.get("event_date"):
        return None
    day = row["event_date"]
    try:
        reply = api.get_scheduled_workouts(day.year, day.month)
    except Exception as exc:
        log.warning("Garmin: calendar %d-%02d not read (%s)", day.year, day.month, exc)
        return None
    return int(row["scheduled_id"]) in calendar_read.listed_ids(reply)


def reconcile(
    engine,
    api_factory,
    today: date,
    sports: tuple[str, ...] = (),
    lookahead: int = LOOKAHEAD_DAYS,
    mark: Marks = MARK,
    rules: Any = None,
    only: str | None = None,
    lang: str = "nl",
    pool_m: float = equipment.POOL_M,
) -> dict[str, Any]:
    """Bring Garmin in step with the plan. ``only`` limits the run to one session (#444):
    the others are neither delivered nor withdrawn, and the session is checked against
    Garmin's calendar first, so a workout that is there is never uploaded a second time."""
    from vibesynergy.query import garmin_endurance, plan_conflict

    api = _Lazy(api_factory)
    wanted = desired(engine, today, lookahead, mark, lang)
    # Endurance sports switched on for direct delivery ride the same machinery.
    wanted.update(garmin_endurance.desired(engine, today, sports, lookahead, mark, pool_m))
    if only is not None:
        wanted = {key: want for key, want in wanted.items() if key == only}
    known = _deliveries(engine)
    result: dict[str, Any] = {"delivered": 0, "withdrawn": 0, "errors": 0}
    stopped = plan_conflict.held(engine, plan_conflict.GARMIN)
    if only is None:
        gone = _gone_from_garmin(engine, api, wanted, known, stopped, result)
    else:
        gone = _gone_for_retry(engine, api, wanted, known, result)
    put_back: list[dict[str, Any]] = []
    for key, want in wanted.items():
        row = known.get(key) or {}
        if key in result.get("held", ()) or key in result.get("doubted", ()):
            continue
        try:
            # Only an unchanged workout that Garmin confirms gone is a put-back. A workout
            # VibeSynergy changed itself (new thresholds, a replan, a moved day) is replaced
            # below and never counts as one (#323).
            missing = key in gone
            if missing:
                log.info("Garmin: session %s is no longer on Garmin, redelivering", key)
                row = {**row, "state": "missing"}
            if row.get("fingerprint") != want["fingerprint"] or row.get("state") != "delivered":
                if row.get("state") in ("delivered", "uploaded", "missing", NO_STEPS):
                    _withdraw(api, row)
                    _save(engine, key, state="withdrawn", scheduled_id=None, workout_id=None)
                created = api.upload_workout(want["workout"])
                workout_id = _id(created, "workoutId", "workout_id", "id")
                if workout_id is None:
                    raise RuntimeError("Garmin did not return a workout id")
                _save(
                    engine,
                    key,
                    event_date=want["date"],
                    fingerprint=want["fingerprint"],
                    workout_id=workout_id,
                    scheduled_id=None,
                    state="uploaded",
                    last_error=None,
                )
                scheduled = api.schedule_workout(workout_id, want["date"].isoformat())
                scheduled_id = _id(scheduled, "workoutScheduleId", "scheduledWorkoutId", "id")
                _save(engine, key, scheduled_id=scheduled_id, state="delivered")
                row = {**row, "workout_id": workout_id, "scheduled_id": scheduled_id}
                result["delivered"] += 1
                if missing:
                    put_back.append({"item": key, "name": want["name"]})
        except Exception as exc:
            log.warning("Garmin: session %s not delivered (%s)", key, exc)
            _save(engine, key, event_date=want["date"], last_error=str(exc)[:500])
            result["errors"] += 1
    if only is not None:
        return result
    if put_back:
        plan_conflict.record(engine, plan_conflict.GARMIN, put_back, rules=rules)
    try:
        # Only named, never removed: VibeSynergy touches only what its ledger holds (#302).
        if copies := possible_copies(engine, wanted):
            result["possible_copies"] = copies
    except Exception as exc:
        log.warning("Garmin strength: possible copies not checked (%s)", exc)
    kept = off_watch(engine, today, lookahead)
    for key, row in known.items():
        if key in wanted or row.get("state") not in ("delivered", "uploaded", NO_STEPS):
            continue
        if row.get("event_date") and row["event_date"] < today:
            continue  # a past session stays as it was
        if key in kept:
            # Still planned, but without its block or steps (#445): the workout on the watch
            # stays until the session has valid content again, and the ledger says why.
            if row.get("state") != NO_STEPS or row.get("last_error") != kept[key]:
                log.warning("Garmin: session %s kept on Garmin, it has %s", key, kept[key])
                _save(engine, key, state=NO_STEPS, last_error=kept[key])
            result["kept"] = result.get("kept", 0) + 1
            continue
        try:
            _withdraw(api, row)
            _save(engine, key, state="withdrawn", scheduled_id=None, workout_id=None)
            result["withdrawn"] += 1
        except Exception as exc:
            log.warning("Garmin: session %s not withdrawn (%s)", key, exc)
            _save(engine, key, last_error=str(exc)[:500])
            result["errors"] += 1
    return result


def send_report(
    engine,
    today: date,
    sports: tuple[str, ...] = (),
    lookahead: int = LOOKAHEAD_DAYS,
    mark: Marks = MARK,
    pool_m: float = equipment.POOL_M,
) -> list[dict[str, Any]]:
    """What "send now" does per session of the window (#445): ``unchanged`` (already on
    Garmin as planned), ``sending`` (new or changed: the delivery queued now sends it) or
    ``not_sent`` with ``reason`` (no block or steps, or Garmin's last refusal)."""
    from vibesynergy.query import garmin_endurance

    wanted = desired(engine, today, lookahead, mark)
    wanted.update(garmin_endurance.desired(engine, today, sports, lookahead, mark, pool_m))
    known = _deliveries(engine)
    out: list[dict[str, Any]] = []
    for key, want in wanted.items():
        row = known.get(key) or {}
        same = row.get("state") == "delivered" and row.get("fingerprint") == want["fingerprint"]
        entry = {"session_id": key, "date": want["date"].isoformat(), "title": want["name"]}
        if same:
            out.append({**entry, "status": "unchanged"})
        else:
            out.append({**entry, "status": "sending", "reason": row.get("last_error")})
    rows = {str(r.id): r for r in _window_rows(engine, today, lookahead)}
    for key, gap in off_watch(engine, today, lookahead).items():
        r = rows.get(key)
        out.append(
            {
                "session_id": key,
                "date": r.date.isoformat() if r else None,
                "title": (r.name if r else None) or key,
                "status": "not_sent",
                "reason": gap,
            }
        )
    return sorted(out, key=lambda e: (e["date"] or "", e["title"] or ""))


def _window_rows(engine, today: date, lookahead: int) -> list[Any]:
    from vibesynergy.query import plan_model

    return plan_model.delivery_rows(engine, today, today + timedelta(days=lookahead))


def run(rt, only: str | None = None) -> dict[str, Any]:
    if not garmin_connected(rt):
        return {"skipped": "not_connected"}
    from vibesynergy.portal import prefs

    today = today_in(rt.settings.timezone)
    sports = tuple(prefs.load(rt.settings.data_dir).get("garmin_delivery") or ())
    # The plan horizon: 9 days by default, 7 to 14 in Settings. Sessions further
    # ahead come onto Garmin as the window moves; ones that fall outside are withdrawn.
    lookahead = prefs.horizon_days(rt.settings.data_dir) - 1
    with SecretStore(rt.settings.secrets_dir, "garmin").lock("calendar-read-write"):
        mark = mark_for(rt.settings.data_dir)
        from vibesynergy.query import plan_changes, plan_conflict

        rules = plan_conflict.limits(rt.settings)
        return reconcile(
            rt.engine,
            lambda: _api(rt),
            today,
            sports,
            lookahead,
            mark,
            rules,
            only=only,
            lang=plan_changes.plan_language(rt.settings.data_dir),
            pool_m=pool_of(rt.settings.data_dir),
        )


# Retry from MCP (#444) ----------------------------------------------------------------------

RETRY_NOTE = (
    "delivered means Garmin has the workout in its calendar; it does not mean the watch has "
    "synced yet"
)
_ACTIVE = ("queued", "running")


def retry_key(session_id: str) -> str:
    return f"{JOB}:{session_id}"


def _delivery_settings(rt) -> tuple[date, tuple[str, ...], int, Marks, float]:
    from vibesynergy.portal import prefs

    stored = prefs.load(rt.settings.data_dir)
    return (
        today_in(rt.settings.timezone),
        tuple(stored.get("garmin_delivery") or ()),
        prefs.horizon_days(rt.settings.data_dir) - 1,
        marks_from(stored),
        pool_of(rt.settings.data_dir),
    )


def _job_row(engine, job_id: int | None = None, dedupe_key: str | None = None):
    from vibesynergy.store.schema import job

    query = select(job.c.id, job.c.kind, job.c.payload, job.c.status, job.c.last_error)
    if job_id is not None:
        query = query.where(job.c.id == job_id)
    else:
        query = query.where(job.c.dedupe_key == dedupe_key, job.c.status.in_(_ACTIVE))
    with engine.connect() as conn:
        return conn.execute(query.order_by(job.c.id.desc())).first()


def _queue(rt, payload: dict[str, Any], key: str) -> int:
    queued = rt.jobs.enqueue(JOB, payload, priority=5, dedupe_key=key)
    if queued is None:  # the same retry is already waiting or running: that is its job
        active = _job_row(rt.engine, dedupe_key=key)
        if active is None:
            raise RuntimeError("the Garmin delivery job could not be queued")
        return int(active.id)
    return int(queued)


def _session_result(rt, session_id: str, today, sports, lookahead, mark, pool_m, job_id) -> dict:
    """Where one session stands, from the ledger and (for a delivered one) Garmin's own
    calendar: ``delivered``, ``failed`` with a reason, ``unverified`` (the ledger says
    delivered but Garmin's calendar could not be read) or ``pending`` (nothing sent yet)."""
    wanted = desired(rt.engine, today, lookahead, mark)
    from vibesynergy.query import garmin_endurance

    wanted.update(garmin_endurance.desired(rt.engine, today, sports, lookahead, mark, pool_m))
    want = wanted.get(session_id)
    if want is None:
        gap = off_watch(rt.engine, today, lookahead).get(session_id)
        reason = gap or (
            "not a planned session that goes to Garmin: it is not in the plan, is past, "
            "lies beyond the delivery window or its sport is not delivered"
        )
        return {"status": "failed", "reason": reason}
    row = (_deliveries(rt.engine).get(session_id)) or {}
    if row.get("state") == "delivered" and row.get("fingerprint") == want["fingerprint"]:
        found = on_garmin(_Lazy(lambda: _api(rt)), row)
        if found:
            return {"status": "delivered", "on_garmin": True}
        if found is None:
            return {
                "status": "unverified",
                "on_garmin": None,
                "reason": row.get("last_error")
                or "Garmin's calendar could not be read to check it",
            }
        return {"status": "pending", "on_garmin": False}
    if row.get("last_error"):
        return {"status": "failed", "reason": row["last_error"]}
    return {"status": "pending", "reason": None}


def retry_session(rt, session_id: str, job_id: int | None = None) -> dict[str, Any]:
    """Retry the delivery of one planned session (#444), or look up how an earlier retry
    went when ``job_id`` is given. Never changes the plan and never creates a second copy:
    the delivery keys on the session, and a workout Garmin lists is left alone."""
    if not garmin_connected(rt):
        return {
            "session_id": session_id,
            "status": "failed",
            "job_id": job_id,
            "reason": "Garmin is not connected",
        }
    today, sports, lookahead, mark, pool_m = _delivery_settings(rt)
    row = None
    if job_id is not None:
        row = _job_row(rt.engine, job_id=job_id)
        if row is None or row.kind != JOB or (row.payload or {}).get("session_id") != session_id:
            raise ValueError(f"job {job_id} is not a Garmin retry of session {session_id}")
        if row.status in _ACTIVE:
            return {"session_id": session_id, "status": "queued", "job_id": job_id}
    state = _session_result(rt, session_id, today, sports, lookahead, mark, pool_m, job_id)
    if row is not None:
        if row.status != "done" and state["status"] in ("pending", "unverified"):
            state = {"status": "failed", "reason": row.last_error or "the delivery job failed"}
        elif state["status"] == "pending":
            state = {"status": "failed", "reason": "Garmin did not list the workout after sending"}
        return {"session_id": session_id, "job_id": job_id, **state, "note": RETRY_NOTE}
    if state["status"] == "failed" and "not a planned session" in (state.get("reason") or ""):
        return {"session_id": session_id, "job_id": None, **state}
    if state["status"] == "delivered":  # already there: a second upload would be a duplicate
        return {"session_id": session_id, "job_id": None, **state, "note": RETRY_NOTE}
    queued = _queue(rt, {"session_id": session_id}, retry_key(session_id))
    return {"session_id": session_id, "status": "queued", "job_id": queued}


def retry_plan(rt, job_id: int | None = None) -> dict[str, Any]:
    """The whole-plan retry (#444): the same job as "Try again" in the portal, queued once,
    with the per-session report of what it does."""
    today, sports, lookahead, mark, pool_m = _delivery_settings(rt)
    report = send_report(rt.engine, today, sports, lookahead, mark, pool_m)
    if job_id is None:
        return {
            "scope": "plan",
            "status": "queued",
            "job_id": _queue(rt, {}, JOB),
            "sessions": report,
        }
    row = _job_row(rt.engine, job_id=job_id)
    if row is None or row.kind != JOB or (row.payload or {}).get("session_id"):
        raise ValueError(f"job {job_id} is not a whole-plan Garmin delivery")
    if row.status in _ACTIVE:
        status, reason = "queued", None
    elif row.status != "done":
        status, reason = "failed", row.last_error or "the delivery job failed"
    elif any(s["status"] != "unchanged" for s in report):
        status, reason = "failed", "some sessions are not on Garmin; see sessions"
    else:
        status, reason = "delivered", None
    out = {"scope": "plan", "status": status, "job_id": job_id, "sessions": report}
    return {**out, **({"reason": reason} if reason else {"note": RETRY_NOTE})}
