"""The plan builder's settings: what a new plan is built for and how.

choose the goal from the races you entered or a new one, the sport (running, triathlon,
cycling or swimming, every distance or a custom one, and its type), the training method (from
the knowledge base, ``plan_methods``, #253) and the options. Until you change
them, the settings follow the current plan. Stored in the portal prefs (``plan_builder``);
nothing is built or written to the plan here.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import partial
from typing import Any

from vibesynergy import i18n
from vibesynergy.i18n import Refusal
from vibesynergy.query import equipment, plan_blocks, plan_texts, plan_week_hours
from vibesynergy.query.plan_preferences import is_endurance

# Per race at most this many block choices are stored (an input limit, #254).
MAX_RACE_CHOICES = 50
# The methods before #253. The methods on offer now come from the knowledge base
# (``plan_methods``): any id of the form below is stored; the builder says whether it is there.
METHODS = ("friel", "polarised", "pyramidal")
METHOD_ID = re.compile(r"^[a-z0-9_]{2,40}$")
SPORTS = {
    "run": {
        "distances": ("5k", "10k", "half", "marathon", "ultra", "custom"),
        "types": ("road", "trail"),
        "default": "marathon",
    },
    "triathlon": {
        "distances": ("super_sprint", "sprint", "olympic", "middle", "full", "custom"),
        "types": ("road", "cross", "offroad"),
        "default": "olympic",
    },
    # Cycling and swimming as a plan's own sport (#253), for a method of that sport (Coggan,
    # CSS) and for races in another sport (#254).
    "ride": {
        "distances": ("time_trial", "road_race", "gran_fondo", "custom"),
        "types": ("road", "gravel", "mtb"),
        "default": "gran_fondo",
    },
    "swim": {
        "distances": ("750m", "1500m", "3800m", "5k", "custom"),
        "types": ("open_water", "pool"),
        "default": "1500m",
    },
}
# 3:1 and 2:1 for every method; "none" and "block" only where the method has them (#253).
RHYTHMS = ("3:1", "2:1", "none", "block")
PRIORITIES = ("A", "B", "C")
# Where a mobility session goes (#126); the default comes from the workout method in the KB.
PLACEMENTS = ("after_easy", "rest_day", "before_run")
MOBILITY_KEYS = ("per_week", "minutes", "placement")
# Where a core and stability session goes (#250); the default comes from the KB too.
CORE_PLACEMENTS = ("after_easy", "rest_day", "with_strength")
CORE_KEYS = MOBILITY_KEYS
# Where strength sessions go (#268): fixed weekdays and/or these placements combined; without
# a choice the method's strength days.
STRENGTH_PLACEMENTS = ("after_easy", "rest_day", "hard_day")
_FULL = re.compile(r"ironman|full|hele afstand|226|140\.6", re.IGNORECASE)
# The names that make a race a triathlon whatever its sport says, and those that suggest one.
_SEVERAL = re.compile(r"triath?lon|ironman|hele afstand", re.IGNORECASE)
_TRI = re.compile(r"\btri\b|triath?l", re.IGNORECASE)
_MIDDLE = re.compile(r"70\.3|half|middle|halve|xxl", re.IGNORECASE)
_HOURS = re.compile(r"~(\d+(?:[.,]\d+)?)u")
# Builder settings seen in memory only (#245): the preview runs the season engine with the
# pending settings as if they were stored; nothing is written. None: the stored ones.
_PENDING: ContextVar[dict[str, Any] | None] = ContextVar("builder_pending", default=None)


@contextmanager
def pending(chosen: dict[str, Any] | None) -> Iterator[None]:
    """Read the builder settings as ``chosen`` (in this context only; None: as stored)."""
    token = _PENDING.set(chosen)
    try:
        yield
    finally:
        _PENDING.reset(token)


def chosen_settings(data_dir: Any) -> dict[str, Any]:
    """The settings the athlete chose (``prefs.plan_builder``), or the pending ones while a
    preview runs."""
    from vibesynergy.portal import prefs

    found = _PENDING.get()
    if found is not None:
        return _migrated(known(dict(found)))
    return _migrated(known(dict(prefs.load(data_dir).get("plan_builder") or {})))


def _templates() -> bool:
    from vibesynergy.query import template_season

    return template_season.enabled()


def known(chosen: dict[str, Any]) -> dict[str, Any]:
    """The stored settings without those of plan templates while these are switched off
    (``template_season.SETTINGS``): the settings do not exist then, so what was stored while
    they were on is not read and not stored again."""
    from vibesynergy.query import template_season

    own = template_season.SETTINGS
    if not template_season.enabled() and any(k in chosen for k in own):
        chosen = {k: v for k, v in chosen.items() if k not in own}
    return chosen


def _migrated(chosen: dict[str, Any]) -> dict[str, Any]:
    """The settings with the day choices of before #290 F19 (the general hard days and
    longest session) moved to the per-sport days (``plan_preferences.migrate``) and the rest
    days of before #339 as training days. Done on every load, so stored settings read the
    new way; the next save stores them so."""
    from vibesynergy.query import plan_preferences

    rest = chosen.get("rest_days")
    if isinstance(rest, list):
        # The rest days of before #339 become the training days (every other day).
        chosen.pop("rest_days")
        if not isinstance(chosen.get("training_days"), list):
            chosen["training_days"] = [d for d in range(7) if d not in rest]
    found = chosen.get("preferences")
    if isinstance(found, dict) and any(k in found for k in plan_preferences.LEGACY):
        sports = plan_preferences.plan_sports(chosen.get("sport"))
        chosen["preferences"] = plan_preferences.migrate(found, sports)
    return chosen


def _km(target: Any) -> float | None:
    """The race's distance from its target, when it is one."""
    if not isinstance(target, dict) or target.get("unitType") != "distance":
        return None
    raw = target.get("value")
    if not isinstance(raw, (int, float, str)):
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value / 1000 if target.get("unit") == "meter" else value


# The standard race distances of the builder's sports in km (vocabulary, the same as the
# ``SPORTS`` distance names; no coaching value): a race within 10 % of one is that distance.
_STANDARD_KM = {
    "run": {"5k": 5.0, "10k": 10.0, "half": 21.1, "marathon": 42.2},
    "swim": {"750m": 0.75, "1500m": 1.5, "3800m": 3.8, "5k": 5.0},
}

# Running distances that are stored as a custom distance and do have a name (#1238): from and
# up to and including how many km a run has it, and its own km. Vocabulary, as above. The week
# calculation reads the kilometres, as of any custom one.
NAMED_KM = {"15k": (14.5, 15.5, 15.0), "10mi": (15.5, 17.0, 16.09344)}


def named_distance(current: dict[str, Any]) -> str | None:
    """The distance of builder settings, with the name a custom one of these kilometres has."""
    distance = current.get("distance")
    km = (current.get("custom") or {}).get("run_km")
    if distance != "custom" or current.get("sport") != "run" or not km:
        return distance
    return next((n for n, (low, high, _) in NAMED_KM.items() if low <= km <= high), distance)


def as_distance(current: dict[str, Any], distance: str) -> dict[str, Any]:
    """``current`` for another distance, which can be one of ``NAMED_KM``."""
    plain = {k: v for k, v in current.items() if k != "custom"}
    if current.get("sport") != "run" or distance not in NAMED_KM:
        return {**plain, "distance": distance}
    return {**plain, "distance": "custom", **race_custom("run", NAMED_KM[distance][2])}


def race_distance(sport: str | None, km: float | None, title: str = "") -> str | None:
    """The builder distance of a race of this builder sport, from its distance in km and, only
    without one, its name (#339, #417). None: the race does not say (no usable distance)."""
    if sport == "triathlon":
        # The kilometres decide, not the title (#740: a "half" or "xxl" in the name of a 180 km
        # race does not make it a middle distance, nor a sprint of the athlete's own choice).
        if km is not None and km >= 100:
            return "full" if km >= 180 else "middle"
        if km is None:
            if _FULL.search(title):
                return "full"
            return "middle" if _MIDDLE.search(title) else None
        if 40 <= km < 100:
            return "olympic"
        if 20 <= km < 40:
            return "sprint"
        return "super_sprint" if km < 20 else "custom"
    if km is None:
        return None
    for name, standard in _STANDARD_KM.get(sport or "", {}).items():
        if abs(km - standard) <= standard * 0.1:
            return name
    if sport == "run":
        return "ultra" if km > 42.2 * 1.1 else "custom"
    return "custom" if sport == "swim" else None


# The words that say what kind of race a ride is; the kilometres alone do not: a criterium can
# be as short as a time trial.
_RIDE_KIND = {
    "time_trial": re.compile(r"tijdrit|time[ -]?trial|chrono|\b(?:itt|ttt|tt)\b", re.IGNORECASE),
    "gran_fondo": re.compile(r"gran ?fondo|cyclosportive|sportive|toertocht", re.IGNORECASE),
    "road_race": re.compile(r"wegwedstrijd|road race|criterium|koers", re.IGNORECASE),
}


def ride_kind(engine: Any, race: dict[str, Any]) -> str:
    """The kind of race to offer first for a ride: what its name says, else the class of its
    kilometres in the knowledge base (``race-formats``, ``[plan_bands.ride]``), and the
    builder's default without any. The athlete chooses; this is never stored by itself."""
    from vibesynergy.query import race_formats

    title = str(race.get("title") or race.get("name") or "")
    for kind, words in _RIDE_KIND.items():
        if words.search(title):
            return kind
    km = race_km(race)
    bands = (race_formats.load(engine).get("plan_bands") or {}).get("ride", {}).get("bands", [])
    if km is not None and bands:
        return str(next((b for b in bands if km <= b["upto_km"]), bands[-1])["distance"])
    return str(SPORTS["ride"]["default"])


def _guess_sport(title: str, target: Any = None) -> dict[str, Any]:
    """The sport and distance of a race, from its title and, when it has one, its distance.
    Beyond 100 km (and not a trail) only a triathlon fits; a name alone often says nothing."""
    low = title.lower()
    km = _km(target)
    long_tri = km is not None and km >= 100 and "trail" not in low and "ultra" not in low
    # With plan templates "tri" counts as a word only: "Austria Marathon" is no triathlon.
    named = _TRI.search(title) if _templates() else "tri" in low
    if named or _FULL.search(title) or long_tri:
        return {
            "sport": "triathlon",
            "distance": race_distance("triathlon", km, title) or "olympic",
            "type": "cross" if "cross" in low else "road",
        }
    trail = "trail" in low
    distance = race_distance("run", km) or ("ultra" if trail else "marathon")
    return {
        "sport": "run",
        "distance": distance,
        "type": "trail" if trail else "road",
        **(race_custom("run", km) if distance == "custom" else {}),
    }


def race_custom(sport: str, km: float | None) -> dict[str, Any]:
    """The kilometres of a race as the custom distance of a one-sport plan; empty when the
    race does not say them (a triathlon has three)."""
    from vibesynergy.query import plan_custom_distance

    if km is None or sport not in ("run", "ride", "swim"):
        return {}
    return {"custom": {plan_custom_distance.FIELDS[sport]: km}}


def race_km(race: dict[str, Any]) -> float | None:
    """The kilometres of a race as it is stored, None when it does not say them."""
    extra = race.get("extra") if isinstance(race.get("extra"), dict) else {}
    km = _km(extra.get("completionTarget")) if extra else None
    if km is None and isinstance(race.get("distance_km"), (int, float)):
        km = float(race["distance_km"])
    return km


def race_settings(race: dict[str, Any]) -> dict[str, Any]:
    """What a goal race decides of the plan's builder settings (#417): the sport its sport
    allows (``RACE_PLAN_SPORTS``, when that is one), the type (``RACE_TYPES``) and the
    distance (``race_distance``) when the race says it. Empty for a race whose sport says
    nothing (duathlon, other)."""
    kind = str(race.get("sport") or "").lower()
    allowed = RACE_PLAN_SPORTS.get(kind) or ()
    if len(allowed) != 1:
        return {}
    sport = allowed[0]
    out: dict[str, Any] = {"sport": sport}
    km = race_km(race)
    distance = race_distance(sport, km, str(race.get("title") or race.get("name") or ""))
    if distance and distance in SPORTS[sport]["distances"]:
        out["distance"] = distance
        if distance == "custom":
            out |= race_custom(sport, km)
    if kind in RACE_TYPES:
        out["type"] = RACE_TYPES[kind]
    return out


def defaults(engine: Any, today: date, overview: dict[str, Any] | None = None) -> dict[str, Any]:
    """The current plan, read as builder settings. ``overview``: the plan overview when the
    caller read it already."""
    from vibesynergy.query import plan_model, training_plan

    if overview is None:
        overview = training_plan.overview(engine, today)
    races = overview["races"]
    goal = next((r for r in races if r.get("priority") == "A"), races[-1] if races else None)
    loading = [
        float(m.group(1).replace(",", "."))
        for w in overview["weeks"]
        if w.get("kind") == "load"
        for m in [_HOURS.search(w.get("hours_label") or "")]
        if m
    ]
    model = plan_model.summary(engine) or {}
    out: dict[str, Any] = {
        "goal": {"race": goal["source_id"] if goal else None},
        "method": model.get("method")
        if isinstance(model.get("method"), str) and METHOD_ID.match(model["method"])
        else "friel",
        "hours_min": min(loading) if loading else 6.0,
        "hours_max": max(loading) if loading else 10.0,
        # What the hours cover: all training, or the endurance sports only.
        "hours_covers": plan_week_hours.COVERS_ALL,
        "rhythm": "3:1",
        "strength": True,
        "tests": True,
        # Mobility (#126): off until chosen; frequency, length and placement then come from
        # the workout method's [mobility] defaults unless the athlete chose them.
        "mobility": {"on": False},
        # Core and stability (#250): the same, from the workout method's [core] defaults.
        "core": {"on": False},
        "taper_weeks": 2,
        # Build on your recent training (#251): on until the athlete turns it off.
        "recent": True,
        "calm_start": False,  # the first weeks no faster than now: the athlete's own choice
        # When you train (#339): the days you train, the others are rest days; part of
        # building a plan, editable while it runs.
        "training_days": list(range(7)),
        "fixed": [],
    }
    guess = {"sport": "triathlon", "distance": "full", "type": "road"}
    if goal:
        guess = _guess_sport(goal["title"], goal.get("target"))
        race = {**goal, "distance_km": _km(goal.get("target"))}
        follows = race_settings(race)
        if follows and not _SEVERAL.search(goal["title"]):
            # The race's own sport goes before what its name or its kilometres look like.
            sport = follows["sport"]
            cross = sport == "triathlon" and "cross" in goal["title"].lower()
            same = guess if guess["sport"] == sport else {"type": "cross" if cross else "road"}
            guess = {**same, "distance": same.get("distance", SPORTS[sport]["default"]), **follows}
            if sport == "ride":
                guess = {"sport": sport, "type": "road", "distance": ride_kind(engine, race)}
    out.update(guess)
    return out


class InputError(Refusal):
    """Input the builder refuses, with a sentence the athlete can read in their language."""


class Stays(InputError):
    """The plan under way was made from a plan template and cannot be made again from one with
    what changed, or there is not enough time for a new plan from one (``template_season``):
    nothing is stored. ``flag`` holds why, as a flag of ``plan_texts``; ``said`` is its
    sentence in a language."""

    code = "template_stays"

    def __init__(self, flag: dict[str, Any]) -> None:
        self.flag = flag
        super().__init__(self.said("en"))

    def said(self, language: str) -> str:
        return plan_texts.build(self.flag, language) or "The current plan stays as it is."

    def say(self, tr: i18n.Translator) -> str:
        return self.said(tr.lang)  # its sentence is put together per language


def too_close() -> InputError:
    """No full week is left before the race."""
    return InputError(
        "The race is too close to build a plan for: the plan starts next Monday and no "
        "full week is left before it."
    )


_TRUE = ("true", "yes", "ja", "on", "1")
_FALSE = ("false", "no", "nee", "off", "0")


def _flag(field: str, value: Any) -> bool:
    """A yes or no: a real boolean, 0 or 1, or the words true/false, yes/no, ja/nee, on/off;
    never the truthiness of text (``bool("false")`` is True)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        word = value.strip().lower()
        if word in _TRUE:
            return True
        if word in _FALSE:
            return False
    raise InputError("{field} must be yes or no (true or false).", field=field)


def _finite(value: Any) -> float | None:
    """A real, finite number (not a boolean), or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def check_hours_order(settings: dict[str, Any]) -> None:
    """The weekly hours the other way round (minimum above maximum) are refused; checked on
    the settings as they would be after a change, so also a partial change over stored ones."""
    low, high = _finite(settings.get("hours_min")), _finite(settings.get("hours_max"))
    if low is not None and high is not None and low > high:
        raise InputError("Weekly hours: the minimum cannot be above the maximum.")


def validate(value: Any, *, removals: bool = False) -> dict[str, Any]:
    """The stored settings, checked; unknown keys or values are refused.

    The rest days of before #339 become the training days (every other day). The choices no
    longer used since #339 (``UNUSED_SETTINGS``, and how often and when for mobility and
    core) still read, so nothing stored is refused; the builder ignores them. In a change
    (``removals``) such a key, or ``builder``, set to None removes the stored value
    (``merge_settings``)."""
    if not isinstance(value, dict):
        raise ValueError("plan_builder: an object")
    out: dict[str, Any] = {}
    for key, raw in value.items():
        item: Any = raw
        if raw is None and key in (*UNUSED_SETTINGS, "rest_days"):
            if removals:
                out[key] = None
            continue
        if raw is None and removals and key in (*CLEARED, "custom") and _templates():
            out[key] = None  # the plan form's: back to what the method takes
            continue
        if key == "goal":
            if not isinstance(item, dict):
                raise ValueError("plan_builder.goal: an object")
            goal: dict[str, Any] = {}
            if item.get("none"):
                # No main race (#339): only a method that works without one.
                if item.get("race") or item.get("new"):
                    raise ValueError("plan_builder.goal: no race, or a race; not both")
                out[key] = {"none": True, **plan_blocks.stored(item)}
                continue
            if item.get("race") and item.get("new"):
                raise InputError("Choose one goal: an existing race or a new one, not both.")
            if item.get("race"):
                goal["race"] = str(item["race"])[:200]
            new = item.get("new")
            if new:
                if not isinstance(new, dict) or not str(new.get("name") or "").strip():
                    raise ValueError("plan_builder.goal.new: a name and a date")
                day = date.fromisoformat(str(new.get("date")))
                priority = new.get("priority") or "A"
                if priority not in PRIORITIES:
                    raise ValueError("plan_builder.goal.new.priority: A, B or C")
                goal["new"] = {
                    "name": str(new["name"]).strip()[:120],
                    "date": day.isoformat(),
                    "priority": priority,
                }
            out["goal"] = goal
        elif key == "sport":
            if item not in SPORTS:
                raise ValueError(f"plan_builder.sport: one of {', '.join(SPORTS)}")
            out[key] = item
        elif key in ("distance", "type"):
            out[key] = str(item)
        elif key == "custom":
            if not isinstance(item, dict):
                raise ValueError("plan_builder.custom: distances in km")
            distances: dict[str, float] = {}
            zero = ""
            for k, v in item.items():
                if k not in ("swim_km", "bike_km", "run_km") or v is None:
                    continue
                km = _finite(v)
                if km is None or km < 0:
                    raise InputError(
                        "{field} must be a positive number of kilometres.", field=f"custom.{k}"
                    )
                if km:  # 0: that leg is not part of the race
                    distances[k] = km
                else:
                    zero = k
            if item and not distances and zero:
                raise InputError(
                    "{field} must be a positive number of kilometres.", field=f"custom.{zero}"
                )
            out[key] = distances
        elif key == "method":
            if not isinstance(item, str) or not METHOD_ID.match(item):
                raise ValueError("plan_builder.method: a method id (method-<id> in the KB)")
            out[key] = item
        elif key == "sport_methods":
            # Per plan sport the method that fills its sessions (#253, #254).
            if not isinstance(item, dict) or any(
                k not in ("run", "ride", "swim") or not isinstance(v, str) or not METHOD_ID.match(v)
                for k, v in item.items()
            ):
                raise ValueError("plan_builder.sport_methods: run, ride or swim -> a method id")
            out[key] = dict(item)
        elif key == "block_sports":
            # Per sport whether a B or C race in it gets a race block (#254; default yes).
            if not isinstance(item, dict) or any(
                k not in ("run", "ride", "swim") or not isinstance(v, bool) for k, v in item.items()
            ):
                raise ValueError("plan_builder.block_sports: run, ride or swim -> true or false")
            out[key] = dict(item)
        elif key == "race_blocks":
            # Per race the athlete's choice when its block does not fit (#254).
            if not isinstance(item, dict) or len(item) > MAX_RACE_CHOICES:
                raise ValueError(
                    f"plan_builder.race_blocks: at most {MAX_RACE_CHOICES} race ids -> a choice"
                )
            if any(v not in ("finish", "accept") for v in item.values()):
                raise ValueError("plan_builder.race_blocks: each choice is finish or accept")
            out[key] = {str(k)[:200]: v for k, v in item.items()}
        elif key in ("hours_min", "hours_max"):
            hours = _finite(item)
            if hours is None:
                raise InputError("{field} must be a number of hours.", field=key)
            if not 1 <= hours <= 40:
                raise ValueError(f"plan_builder.{key}: 1 to 40 hours")
            out[key] = hours
        elif key == "hours_covers":
            if item not in plan_week_hours.COVERS:
                raise ValueError(
                    f"plan_builder.hours_covers: one of {', '.join(plan_week_hours.COVERS)}"
                )
            out[key] = item
        elif key == "rhythm":
            if item not in RHYTHMS:
                raise ValueError(f"plan_builder.rhythm: one of {', '.join(RHYTHMS)}")
            out[key] = item
        elif key in ("doubles", "strength", "tests", "recent", "calm_start"):
            out[key] = _flag(key, item)  # ``doubles``: no longer used (#339)
        elif key == "strength_place":
            out[key] = _strength_place_setting(item)  # no longer used (#339)
        elif key == "training_days":
            days = _weekdays("plan_builder.training_days", item)
            if len(days) < MIN_TRAINING_DAYS:
                raise ValueError(f"plan_builder.training_days: at least {MIN_TRAINING_DAYS} days")
            out[key] = days
        elif key == "rest_days":
            # Before #339: the days you never train. Read as the training days.
            days = _weekdays("plan_builder.rest_days", item)
            if len(days) > 7 - MIN_TRAINING_DAYS:
                raise ValueError(f"plan_builder.rest_days: at most {7 - MIN_TRAINING_DAYS}")
            out[key] = days
        elif key == "fixed":
            out[key] = _fixed(item)
        elif key == "equipment":
            out[key] = equipment.validate(item)  # what you cannot use (#256)
        elif key == "agreements":
            from vibesynergy.query import standing_agreements

            out[key] = standing_agreements.validate(item)
        elif key == "preferences":
            # Day and time preferences (#270): the athlete's own, soft.
            from vibesynergy.query import plan_preferences

            out[key] = plan_preferences.validate(item)
        elif key == "mobility":
            out[key] = _mobility_setting(item)
        elif key == "core":
            out[key] = _light_setting("core", item, CORE_PLACEMENTS)
        elif key == "taper_weeks":
            number = _finite(item)
            if number is None or number != int(number):
                raise InputError("{field} must be a whole number of weeks.", field=key)
            weeks = int(number)
            if not 1 <= weeks <= 4:
                raise ValueError("plan_builder.taper_weeks: 1 to 4")
            out[key] = weeks
        elif key == "builder" and _templates():
            from vibesynergy.query import template_season

            # The plan's own choice of builder; while plan templates are switched off it
            # does not exist, and is an unknown setting like any other. None takes the
            # choice back.
            checked = None if item is None else template_season.setting(item)
            if checked is not None or removals:
                out[key] = checked
        elif key == "starting_point" and _templates():
            from vibesynergy.query import template_season

            # Where the athlete says they are; None takes the answers back.
            answers = None if item is None else template_season.starting_point(item)
            if answers is not None or removals:
                out[key] = answers
        elif key == "short_of_goal" and _templates():
            from vibesynergy.query import template_season

            # The goal the athlete wants a plan for that stays short of it; None takes it back.
            short = None if item is None else template_season.short_of_goal(item)
            if short is not None or removals:
                out[key] = short
        elif key == "leave_out" and _templates():
            from vibesynergy.query import template_season

            # What a plan for this goal goes without; None takes it back.
            left = None if item is None else template_season.leave_out(item)
            if left is not None or removals:
                out[key] = left
        else:
            raise ValueError(f"plan_builder: unknown setting {key!r}")
    if isinstance(out.get("rest_days"), list):
        rest = out.pop("rest_days")
        training = [d for d in range(7) if d not in rest]
        if "training_days" in out and out["training_days"] != training:
            raise ValueError("plan_builder: training_days and rest_days do not agree")
        out["training_days"] = training
    sport = out.get("sport")
    if "preferences" in out:
        # The choices of before #290 F19 go to the per-sport days (unknown sport: all three).
        out = _migrated(out)
    check_hours_order(out)
    if sport and "distance" in out and out["distance"] not in SPORTS[sport]["distances"]:
        raise ValueError("plan_builder.distance does not fit the sport")
    if sport and "type" in out and out["type"] not in SPORTS[sport]["types"]:
        raise ValueError("plan_builder.type does not fit the sport")
    return out


CLEARED = ("training_days", "hours_max", "strength")  # what the plan form can take back
MAX_FIXED = 10
MAX_PLAN_WEEKS = 104  # two years: the longest plan the builder makes
# At least two training days a week (before #339: at most five rest days). An input limit.
MIN_TRAINING_DAYS = 2
# Choices no longer used since #339: two sessions on one day (the method decides) and where
# the strength sessions go (the method places them); for mobility and core how often and
# when (the method's [mobility] and [core]). Still read, ignored, named once, and removed by
# the next save of the builder form.
UNUSED_SETTINGS = ("doubles", "strength_place")
UNUSED_LIGHT = ("per_week", "minutes", "placement", "days")


def rest_days(current: dict[str, Any]) -> list[int]:
    """The weekdays without training: those that are not training days (#339; the rest
    days of before, as stored, when the settings were not read through ``validate``)."""
    days = current.get("training_days")
    if isinstance(days, list) and days:
        return [d for d in range(7) if d not in days]
    found = current.get("rest_days")
    return sorted({d for d in found if isinstance(d, int)}) if isinstance(found, list) else []


def unused(chosen: dict[str, Any] | None) -> list[str]:
    """The stored choices the builder no longer uses (#335, #339): the day preferences (by
    their key), ``doubles`` and ``strength_place``, and ``mobility.<key>`` and
    ``core.<key>`` for how often and when."""
    from vibesynergy.query import plan_preferences

    found = chosen or {}
    prefs = found.get("preferences")
    out = plan_preferences.unused(prefs if isinstance(prefs, dict) else None)
    out += [k for k in UNUSED_SETTINGS if found.get(k) not in (None, {})]
    for light in ("mobility", "core"):
        setting = found.get(light)
        if isinstance(setting, dict):
            out += [f"{light}.{k}" for k in UNUSED_LIGHT if setting.get(k) not in (None, [])]
    return out


def merge_settings(stored: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    """A change over the stored settings (top-level keys, and what ``equipment`` holds); a key
    set to None goes. The kilometres of a custom distance belong to the race they were given
    for: another main race without its own leaves none, so the builder asks for them."""
    out = {**stored, **change}
    was = (stored.get("goal") or {}).get("race")
    goal = change.get("goal") or {}
    if was and "custom" not in change and (goal.get("new") or goal.get("race") not in (None, was)):
        out.pop("custom", None)
    if stored.get("equipment") and change.get("equipment"):
        out["equipment"] = equipment.merge(stored["equipment"], change["equipment"])
    out = {k: v for k, v in out.items() if v is not None}
    check_hours_order(out)
    return out


def _mobility_setting(item: Any) -> dict[str, Any]:
    """Mobility (#126): on or off, and when chosen the sessions per week, the minutes per
    session and the placement. What is not chosen comes from the workout method."""
    return _light_setting("mobility", item, PLACEMENTS)


def _light_setting(name: str, item: Any, placements: tuple[str, ...]) -> dict[str, Any]:
    """Mobility (#126) or core and stability (#250): on or off, and when chosen the sessions
    per week, the minutes per session and the placement: one, or several combined (#268), and
    fixed weekdays (``days``)."""
    if not isinstance(item, dict):
        raise ValueError(f"plan_builder.{name}: an object")
    out: dict[str, Any] = {}
    for key, value in item.items():
        if key == "on":
            out[key] = _flag(f"{name}.on", value)
        elif key in ("per_week", "minutes"):
            low, high = (1, 7) if key == "per_week" else (5, 90)
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"plan_builder.{name}.{key}: {low} to {high}")
            out[key] = value
        elif key == "placement":
            out[key] = _placement_value(f"plan_builder.{name}.placement", value, placements)
        elif key == "days":
            out[key] = _weekdays(f"plan_builder.{name}.days", value)
        else:
            raise ValueError(f"plan_builder.{name}: unknown setting {key!r}")
    return out


def _placement_value(label: str, value: Any, placements: tuple[str, ...]) -> str | list[str]:
    """One placement, or several combined (a list, in order of preference; #268)."""
    if isinstance(value, list):
        if not value or any(v not in placements for v in value) or len(set(value)) < len(value):
            raise ValueError(f"{label}: one or more of {', '.join(placements)}")
        return value[0] if len(value) == 1 else list(value)
    if value not in placements:
        raise ValueError(f"{label}: one of {', '.join(placements)}")
    return value


def _weekdays(label: str, value: Any) -> list[int]:
    if not isinstance(value, list) or any(
        isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in value
    ):
        raise ValueError(f"{label}: weekdays 0 (Monday) to 6 (Sunday)")
    return sorted(set(value))


def _strength_place_setting(item: Any) -> dict[str, Any]:
    """Where the strength sessions go (#268): fixed weekdays (``days``) and/or placements
    (``placement``, one or several combined). Empty: the method's strength days."""
    if not isinstance(item, dict):
        raise ValueError("plan_builder.strength_place: an object")
    out: dict[str, Any] = {}
    for key, value in item.items():
        if key == "days":
            out[key] = _weekdays("plan_builder.strength_place.days", value)
        elif key == "placement":
            out[key] = _placement_value(
                "plan_builder.strength_place.placement", value, STRENGTH_PLACEMENTS
            )
        else:
            raise ValueError(f"plan_builder.strength_place: unknown setting {key!r}")
    return out


def placements(value: Any) -> list[str]:
    """A stored placement as a list (one, or several combined in order of preference)."""
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)] if value else []


def mobility_defaults(method: Any) -> dict[str, Any] | None:
    """The workout method's mobility defaults (per_week, minutes, placement), or None when
    the knowledge base does not have them yet (#126)."""
    from vibesynergy.query import workout_method

    found = method.settings.get(workout_method.MOBILITY)
    return {k: found[k] for k in MOBILITY_KEYS} if found else None


def core_defaults(method: Any) -> dict[str, Any] | None:
    """The workout method's core and stability defaults (per_week, minutes, placement,
    strength_counts), or None when the knowledge base does not have them yet (#250)."""
    from vibesynergy.query import workout_method

    found = method.settings.get(workout_method.CORE)
    return {k: found[k] for k in (*CORE_KEYS, "strength_counts")} if found else None


def switch_core(data_dir: Any, on: bool) -> dict[str, Any]:
    """Core and stability on or off in the stored builder settings (#250), like
    ``switch_mobility``. Returns the stored core setting."""
    from vibesynergy.portal import prefs

    with prefs.LOCK:
        chosen = dict(prefs.load(data_dir).get("plan_builder") or {})
        chosen["core"] = {**(chosen.get("core") or {}), "on": bool(on)}
        prefs.save(data_dir, {"plan_builder": chosen})
    return chosen["core"]


def switch_mobility(data_dir: Any, on: bool) -> dict[str, Any]:
    """Mobility on or off in the stored builder settings (#126), keeping every other choice
    and any mobility values the athlete chose. Values not chosen follow the workout method,
    and every revision names them so the athlete can change them. Returns the stored
    mobility setting. Nothing is built here: the next revision applies it."""
    from vibesynergy.portal import prefs

    with prefs.LOCK:
        chosen = dict(prefs.load(data_dir).get("plan_builder") or {})
        chosen["mobility"] = {**(chosen.get("mobility") or {}), "on": bool(on)}
        prefs.save(data_dir, {"plan_builder": chosen})
    return chosen["mobility"]


# Fixed moments (#249) ---------------------------------------------------------------------
# A fixed moment is something that is always in the week: a group run, a pilates class,
# giving a training. Per moment: weekday, time of day, kind, name, minutes, load, how often,
# whether it counts toward the week's hours and whether it is there in race week. The kinds
# are the plan's sport vocabulary (``sport_types``) plus giving a training (``coaching``),
# a group class, core and stability, and mobility. Per kind: the intervals.icu type, the
# sport family a moment replaces a session of, the Garmin class it is delivered as (one open
# step) and the defaults the form starts from (a choice of the athlete, not a coaching
# value). Which category a class counts as (mobility, core, strength) comes from the
# workout method (``[fixed_kinds]``).

FIXED_KINDS: dict[str, dict[str, Any]] = {
    "run": {"type": "Run", "family": "run", "load": "moderate", "counts": True},
    "trail_run": {"type": "TrailRun", "family": "run", "load": "moderate", "counts": True},
    "coaching": {"type": "Run", "family": "run", "load": "easy", "counts": True},
    "ride": {"type": "Ride", "family": "ride", "load": "moderate", "counts": True},
    "mountain_bike": {
        "type": "MountainBikeRide",
        "family": "ride",
        "load": "moderate",
        "counts": True,
    },
    "virtual_ride": {"type": "VirtualRide", "family": "ride", "load": "moderate", "counts": True},
    "swim": {"type": "Swim", "family": "swim", "load": "moderate", "counts": True},
    "open_water": {"type": "OpenWaterSwim", "family": "swim", "load": "moderate", "counts": True},
    "strength": {
        "type": "WeightTraining",
        "class": "strength_training",
        "load": "moderate",
        "counts": False,
    },
    "pilates": {"type": "Yoga", "class": "pilates", "load": "easy", "counts": False},
    "yoga": {"type": "Yoga", "class": "yoga", "load": "easy", "counts": False},
    "core": {
        "type": "WeightTraining",
        "class": "strength_training",
        "load": "easy",
        "counts": False,
    },
    "group_class": {"type": "Workout", "class": "cardio", "load": "moderate", "counts": False},
    "mobility": {"type": "Yoga", "class": "mobility", "load": "easy", "counts": False},
    "walk": {"type": "Walk", "family": "walk", "load": "easy", "counts": True},
    "hike": {"type": "Hike", "family": "walk", "load": "moderate", "counts": True},
    "workout": {"type": "Workout", "class": "cardio", "load": "moderate", "counts": False},
}
FIXED_TIMES = ("morning", "afternoon", "evening")
FIXED_LOADS = ("easy", "moderate", "hard")
FIXED_FREQUENCIES = ("weekly", "biweekly", "optional")
FIXED_KEYS = (
    "day",
    "kind",
    "name",
    "minutes",
    "time",
    "load",
    "frequency",
    "start",
    "counts_toward_hours",
    "in_race_week",
    # A moment read from an event (#424, ``fixed_events.moments``): the one date it is for,
    # and the event it comes from.
    "from",
    "until",
    "event_id",
)
# The sports of fixed moments before #249, as kinds.
_OLD_SPORTS = {"run": "run", "ride": "ride", "swim": "swim", "strength": "strength"}
# A training you give, by its name in either language (``session_purpose``).
_COACHED = re.compile(r"training geven|^\s*coaching:", re.IGNORECASE)
# The words for a fixed moment's time and load inside its sentence: keys of the shared
# catalogue (#273, #972). The load is a phrase, because "hard" alone has another Dutch word.
TIME_WORD = {"morning": "morning", "afternoon": "afternoon", "evening": "evening"}
LOAD_WORD = {"easy": "easy load", "moderate": "moderate load", "hard": "hard load"}


def _fixed_row(row: Any) -> dict[str, Any]:
    """One fixed moment, checked, with what is not given filled in (a row from before #249,
    ``{day, sport, name, minutes}``, becomes the new shape)."""
    if not isinstance(row, dict):
        raise ValueError("plan_builder.fixed: day, kind, name and minutes")
    row = dict(row)
    if "kind" not in row and "sport" in row:
        sport = row.pop("sport")
        if sport not in _OLD_SPORTS:
            raise ValueError(f"plan_builder.fixed.kind: one of {', '.join(FIXED_KINDS)}")
        kind = _OLD_SPORTS[sport]
        if kind == "run" and _COACHED.search(str(row.get("name") or "")):
            kind = "coaching"
        row["kind"] = kind
    unknown = set(row) - set(FIXED_KEYS)
    if unknown:
        raise ValueError(f"plan_builder.fixed: unknown field {sorted(unknown)[0]!r}")
    day, kind, minutes = row.get("day"), row.get("kind"), row.get("minutes")
    name = " ".join(str(row.get("name") or "").split())[:80]
    if isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6:
        raise ValueError("plan_builder.fixed.day: 0 (Monday) to 6 (Sunday)")
    if kind not in FIXED_KINDS:
        raise ValueError(f"plan_builder.fixed.kind: one of {', '.join(FIXED_KINDS)}")
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not 10 <= minutes <= 300:
        raise ValueError("plan_builder.fixed.minutes: 10 to 300")
    if not name:
        raise ValueError("plan_builder.fixed.name: give it a name")
    spec = FIXED_KINDS[kind]
    time = row.get("time") or "evening"
    if time not in FIXED_TIMES:
        raise ValueError(f"plan_builder.fixed.time: one of {', '.join(FIXED_TIMES)}")
    load = row.get("load") or spec["load"]
    if load not in FIXED_LOADS:
        raise ValueError(f"plan_builder.fixed.load: one of {', '.join(FIXED_LOADS)}")
    frequency = row.get("frequency") or "weekly"
    if frequency not in FIXED_FREQUENCIES:
        raise ValueError(f"plan_builder.fixed.frequency: one of {', '.join(FIXED_FREQUENCIES)}")
    out: dict[str, Any] = {
        "day": day,
        "kind": kind,
        "name": name,
        "minutes": minutes,
        "time": time,
        "load": load,
        "frequency": frequency,
        "counts_toward_hours": bool(row.get("counts_toward_hours", spec["counts"])),
        "in_race_week": bool(row.get("in_race_week", False)),
    }
    if frequency == "biweekly":
        try:
            first = date.fromisoformat(str(row.get("start")))
        except ValueError:
            raise ValueError(
                "plan_builder.fixed.start: every other week needs a start date (yyyy-mm-dd)"
            ) from None
        out["start"] = first.isoformat()
    for key in ("from", "until"):
        if row.get(key) is not None:
            try:
                out[key] = date.fromisoformat(str(row[key])).isoformat()
            except ValueError:
                raise ValueError(f"plan_builder.fixed.{key}: a date (yyyy-mm-dd)") from None
    if row.get("event_id") is not None:
        out["event_id"] = str(row["event_id"])
    return out


fixed_row = _fixed_row


def _fixed(item: Any) -> list[dict[str, Any]]:
    """Fixed moments (#249), each checked (``_fixed_row``)."""
    if not isinstance(item, list) or len(item) > MAX_FIXED:
        raise ValueError(f"plan_builder.fixed: a list of at most {MAX_FIXED}")
    return [_fixed_row(row) for row in item]


def fixed_moments(current: dict[str, Any]) -> list[dict[str, Any]]:
    """The stored fixed moments in the current shape; a row that no longer reads is left out
    (stored settings were checked when they were saved)."""
    out = []
    for row in current.get("fixed") or []:
        try:
            out.append(_fixed_row(row))
        except ValueError:
            continue
    return out


def _active(moment: dict[str, Any], monday: date, week_kind: str) -> bool:
    """Is the moment there in the week of ``monday``? Not in race week unless chosen; every
    other week from the week of its start date; a moment from an event (#424) only in the
    week of its date."""
    if week_kind == "race" and not moment["in_race_week"]:
        return False
    if not in_week(moment, monday):
        return False
    if moment["frequency"] == "biweekly":
        first = _monday(date.fromisoformat(moment["start"]))
        return monday >= first and ((monday - first).days // 7) % 2 == 0
    return True


def in_week(moment: dict[str, Any], monday: date) -> bool:
    """Whether the moment's day in the week of ``monday`` lies within its ``from`` and
    ``until`` (a moment read from an event, #424); always for one without them."""
    day = (monday + timedelta(days=moment["day"])).isoformat()
    return moment.get("from", day) <= day <= moment.get("until", day)


def fixed_categories(method: Any) -> dict[str, str]:
    """Per kind the category it counts as (mobility, core, strength), from the workout
    method's ``[fixed_kinds]``; empty when the knowledge base does not have it."""
    from vibesynergy.query import workout_method

    if method is None:
        return {}
    return dict(method.settings.get(workout_method.FIXED_KINDS) or {})


def _fixed_name(moment: dict[str, Any], lang: str = "nl") -> str:
    """The session name: a training you give says so ("Training geven …"), so the group
    training from RunSynergy can fill it (#235)."""
    name = moment["name"]
    if moment["kind"] == "coaching" and not _COACHED.search(name):
        return str(i18n.translator(lang)("Coaching: {name}", name=name))
    return name


def _moment_text(
    moment: dict[str, Any], method: Any, day: date
) -> tuple[str, int, dict[str, Any] | None]:
    """A complete workout for a fixed moment, its minutes and the stamp of the template that
    built it (None without one): the trainer workout for giving
    a training, one open step until stop for a class, the method's template for a sport
    moment at its load (``[fixed_templates]``) when it can be built at the moment's length,
    else one timed step with its name."""
    from vibesynergy.query import (
        group_training,
        workout_library,
        workout_method,
        workout_rerender,
    )
    from vibesynergy.query.plan_invariants import ROUND_MIN

    kind, minutes = moment["kind"], moment["minutes"]
    spec = FIXED_KINDS[kind]
    lang = method.lang if method else "nl"
    tr = i18n.translator(lang)
    name = moment["name"]
    time, load = tr(TIME_WORD[moment["time"]]), tr(LOAD_WORD[moment["load"]])
    if kind == "coaching":
        return group_training.placeholder(moment["name"], minutes, lang), minutes, None
    cue = group_training.step_cue(moment["name"]) or tr("Fixed moment")
    if "class" in spec:
        label = moment["name"].replace('"', "'")
        text = tr(
            "{name}: fixed moment, {time}, {load}. One open step: stop it when the class is over.",
            name=name,
            time=time,
            load=load,
        )
        return f'{text}\n\n[garmin]\n{spec["class"]} "{label}"\n\n- {cue} {minutes}m', minutes, None
    templates = (method.settings.get(workout_method.FIXED_TEMPLATES) or {}) if method else {}
    template = (templates.get(spec["family"]) or {}).get(moment["load"])
    if template and method.has(template):
        try:
            params = workout_library.sized(template, minutes, method, over=ROUND_MIN)
            done = workout_library.render(template, lang, method, on=day, **params)
        except ValueError:
            done = None
        if done is not None and abs(round(done["seconds"] / 60) - minutes) <= ROUND_MIN:
            head = tr("{name}: fixed moment, {time}.", name=name, time=time)
            built = workout_rerender.stamp(done, method, lang)
            return f"{head}\n{done['text']}", round(done["seconds"] / 60), built
    text = tr("{name}: fixed moment, {time}, {load}.", name=name, time=time, load=load)
    return f"{text}\n\n- {cue} {minutes}m", minutes, None


def _moment_session(moment: dict[str, Any], day: str, method: Any) -> dict[str, Any]:
    name = _fixed_name(moment, method.lang if method else "nl")
    text, minutes, built = _moment_text(moment, method, date.fromisoformat(day))
    return {
        "date": day,
        "sport": FIXED_KINDS[moment["kind"]]["type"],
        "template": "fixed",
        "kind": moment["kind"],
        "name": name,
        "minutes": minutes,
        "description": text,
        "load": moment["load"],
        "time": moment["time"],
        "fixed": True,
        "built": built,
        # Linked to its moment by a stable key, and whether it counts toward the hours (#679).
        "moment": plan_week_hours.moment_key(moment),
        "counts": bool(moment["counts_toward_hours"]),
    }


def _family(session: dict[str, Any]) -> str | None:
    from vibesynergy.query.plan import family

    return family(session["sport"]) or session["sport"]


OTHER_TIME = {"morning": "evening", "afternoon": "morning", "evening": "morning"}


def _displaced(
    session: dict[str, Any],
    eased: dict[str, Any] | None,
    why: str,
    double_at: str | None = None,
) -> dict[str, Any]:
    """A session that cannot stay as it is on its day (#268): its fallback there (the easier
    template, or nothing: ``drop``), with the session itself in ``was`` so ``_relocate`` can
    put it on another day first. With ``double_at`` (a time of day) the fallback is the
    session itself, unchanged, at that time of day: two sessions on one day (#339)."""
    extra = {"double_at": double_at} if double_at else {}
    if eased is None:
        return {**session, "was": session, "eased_for": why, "drop": True, **extra}
    return {**eased, "was": session, "eased_for": why, **extra}


def _place(
    start: date,
    kind: str,
    sessions: list[dict[str, Any]],
    current: dict[str, Any],
    method: Any = None,
    doubles: bool | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The week with its fixed moments (#249), and what they changed: per sport family the
    minutes a counted moment adds beyond the session it replaced (``extra``), the mobility
    sessions they stand for (``mobility``) and their days, which a mobility session leaves
    free (``mobility_days``), the same for core and stability (``core``, ``core_days``, #250),
    the moments that count as strength (``strength``) and the days that stay light
    (``light``).

    A sport moment takes the place of that day's easy session of its family (any session of
    it when the moment is hard); a moment the method counts as strength takes the place of
    that day's strength session; nothing else is replaced. Another session of the moment's
    family that day (#268, #339): next to an easy or a fortnightly moment it stays, at the
    other time of day, when the method allows two sessions on one day (``doubles``; the
    moment counts in the load, it does not take the day); next to a moderate one it goes to
    another day first, and where none has room it stays unchanged as the day's second
    session (``doubles``) or, when the method allows one a day, ``_relocate`` leaves its
    easier template there (or drops it) and says why (``fixed_single``). Without a workout
    method it stays at the other time of day when ``doubles``.
    Strength moves off the day before, of and
    after a hard moment; on the day of a hard moment the other hard sessions must go too.
    What must go is marked (``_displaced``) for ``_relocate``, which tries another day before
    the easier template. An optional moment ("soms") is not planned and holds nothing (#275):
    no light day, no relocated key session, no strength moved; when it does happen, the
    athlete adopts it (``group_training``) or tells the AI coach, and the AI coach adjusts
    that one week. Then sessions on a rest day move to the next free day."""
    rest = set(rest_days(current))
    if doubles is None:
        doubles = True  # the method decides (#339); ``_season`` passes its answer
    categories = fixed_categories(method)
    out = list(sessions)
    effect: dict[str, Any] = {
        "extra": {},
        "extra_days": {},
        "mobility": 0,
        "mobility_days": set(),
        "core": 0,
        "core_days": set(),
        "strength": 0,
        "light": set(),
        "strength_away": set(),
    }
    light: set[str] = set()
    # Weekdays strength moves off: around a hard moment.
    away: set[int] = set()
    for moment in fixed_moments(current):
        # An optional moment holds nothing (#275): the week is planned as if it weren't there.
        if moment["frequency"] == "optional" or not _active(moment, start, kind):
            continue
        day = (start + timedelta(days=moment["day"])).isoformat()
        spec = FIXED_KINDS[moment["kind"]]
        family = spec.get("family")
        category = categories.get(moment["kind"])
        same: list[dict[str, Any]] = []
        if family in ("run", "ride", "swim"):
            same = [
                s
                for s in out
                if s["date"] == day
                and not s.get("fixed")
                and _family(s) == family
                and (moment["load"] == "hard" or s.get("load") == "easy")
            ]
        elif category == "strength":
            same = [
                s
                for s in out
                if s["date"] == day and not s.get("fixed") and s["sport"] == "strength"
            ]
        replaced = same[0] if same else None
        if replaced is not None:
            out.remove(replaced)
        placed = _moment_session(moment, day, method)
        out.append(placed)
        if family in ("run", "ride", "swim") and moment["load"] != "hard":
            # The family's other sessions that day (#268, #339). A hard moment's day is light
            # anyway.
            other = OTHER_TIME[moment["time"]]
            light_moment = moment["load"] == "easy" or moment["frequency"] == "biweekly"
            for i, s in enumerate(out):
                if s["date"] != day or s.get("fixed") or _family(s) != family or s.get("was"):
                    continue
                if doubles and (light_moment or method is None):
                    out[i] = {**s, "time": other}  # it counts in the load, it keeps its day
                elif method is not None:
                    out[i] = _displaced(
                        s,
                        _ease(s, method),
                        "fixed" if doubles else "fixed_single",
                        double_at=other if doubles else None,
                    )
        if moment["counts_toward_hours"] and family:
            gone = replaced["minutes"] if replaced else 0
            effect["extra"][family] = effect["extra"].get(family, 0) + placed["minutes"] - gone
            on_day = effect["extra_days"].setdefault(day, {})
            on_day[family] = on_day.get(family, 0) + placed["minutes"] - gone
        if category in ("mobility", "core"):
            # One fewer session of that kind this week, and none on the moment's day.
            effect[category] += 1
            effect[f"{category}_days"].add(date.fromisoformat(day))
        elif category == "strength":
            effect["strength"] += 1
        if moment["load"] == "hard":
            away |= {moment["day"] + k for k in (-1, 0, 1)}
            light.add(day)
    effect["light"] = {date.fromisoformat(d) for d in light}
    effect["strength_away"] = away
    if away:
        _strength_away(start, out, away, rest)
    if light and method is not None:
        out = [
            _displaced(s, _ease(s, method), "fixed")
            if s["date"] in light
            and not s.get("fixed")
            and not s.get("was")
            and s.get("load") == "hard"
            else s
            for s in out
        ]
    free = [d for d in range(7) if d not in rest]
    for s in out:
        weekday = (date.fromisoformat(s["date"]) - start).days
        if s.get("fixed") or weekday not in rest or not free:
            continue
        later = [d for d in free if d > weekday] or free
        if is_endurance(s):
            # Not onto a day with an endurance session of its sport when another day is
            # free of one (#290 F23).
            fam = _family(s)
            clear = [
                d
                for d in later
                if not any(
                    o is not s
                    and is_endurance(o)
                    and _family(o) == fam
                    and o["date"] == (start + timedelta(days=d)).isoformat()
                    for o in out
                )
            ]
            later = clear or later
        s["date"] = (start + timedelta(days=later[0])).isoformat()
        s["moved"] = True
    return sorted(out, key=lambda s: (s["date"], s["sport"])), effect


def _strength_away(start: date, out: list[dict[str, Any]], blocked: set[int], rest: set[int]):
    """Strength sessions move off the ``blocked`` weekdays (the day before, of and after a
    hard fixed moment) to the nearest day that is none of those,
    not a rest day and has no strength yet."""
    for s in out:
        if s.get("fixed") or s["sport"] != "strength":
            continue
        weekday = (date.fromisoformat(s["date"]) - start).days
        if weekday not in blocked:
            continue
        taken = {
            (date.fromisoformat(o["date"]) - start).days
            for o in out
            if o is not s and o["sport"] == "strength"
        }
        options = [d for d in range(7) if d not in blocked | rest | taken]
        if not options:
            continue
        best = min(options, key=lambda d: (abs(d - weekday), d))
        s["date"] = (start + timedelta(days=best)).isoformat()
        s["moved_for_fixed"] = True


def _when(
    start: date,
    kind: str,
    sessions: list[dict[str, Any]],
    current: dict[str, Any],
    method: Any = None,
) -> list[dict[str, Any]]:
    """The week's sessions with the fixed moments and rest days (``_place``)."""
    return _place(start, kind, sessions, current, method)[0]


# What a main race allows (#339): per race sport the builder sports a plan for it can have,
# and the type a trail race needs. Vocabulary (race sports to builder sports), no coaching
# value; a race sport not listed (duathlon, other, none) allows every sport.
RACE_PLAN_SPORTS: dict[str, tuple[str, ...]] = {
    "run": ("run",),
    "trail": ("run",),
    "triathlon": ("triathlon",),
    "ride": ("ride",),
    "swim": ("swim",),
}
RACE_TYPES = {"trail": "trail"}
# The settings whose combination is checked (#339): main race, sport, distance, type, method.
CHAIN = ("goal", "sport", "distance", "type", "method", "sport_methods")


def choice_problems(
    engine: Any,
    chosen: dict[str, Any],
    races: list[dict[str, Any]],
    defs: dict[str, Any] | None = None,
    formats: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Where the main race, the sport and the method do not fit each other (#339), as the
    builder form shows them: the main race decides the sport (and a trail race the type), the
    sport and distance decide the methods (the KB method's ``sports`` and ``distances``), and
    without a main race only a method that says it works without one (``no_race``). Each
    ``{"kind", "text"}``; empty when they fit. A method the KB does not have is not checked
    here (the builder names it). ``defs``: the KB methods when the caller read them already,
    ``formats``: the race formats likewise.
    The plan form (#417) greys a method by this same judgement."""
    from vibesynergy.query import plan_custom_distance, plan_methods

    out: list[dict[str, Any]] = []
    goal = chosen.get("goal") or {}
    # A custom distance is judged as its band, as the builder builds it.
    if formats is None:
        chosen = plan_custom_distance.shown(engine, chosen)
    else:
        chosen = plan_custom_distance.read(formats, chosen, strict=False)[0]
    block = plan_blocks.asked(chosen)
    sport, distance = chosen.get("sport"), None if block else chosen.get("distance")
    race = next((r for r in races if goal.get("race") and r.get("id") == goal["race"]), None)
    # A main race known only by its name (goal.new) is not checked: a name only suggests a
    # sport (#339; the form says so and may preselect a triathlon).
    if race is not None:
        kind = str(race.get("sport") or "").lower()
        allowed = RACE_PLAN_SPORTS.get(kind)
        if allowed and sport not in allowed:
            out.append(
                {
                    "kind": "sport",
                    "allowed": list(allowed),
                    "text": f"the main race is {kind}: the plan's sport is {' or '.join(allowed)}",
                }
            )
        wanted = RACE_TYPES.get(kind)
        if wanted and chosen.get("type") not in (None, wanted) and sport in (allowed or ()):
            out.append({"kind": "type", "text": f"the main race is {kind}: the type is {wanted}"})
    method = chosen.get("method")
    if defs is None and method:
        defs = plan_methods.definitions(engine)
    defn = defs.get(method) if defs is not None and method else None
    if method and defn is None and defs and method != plan_methods.BUILTIN:
        # An id the knowledge base does not have builds no plan (#801).
        out.append({"kind": "method", "text": f"method {method} is not in the knowledge base"})
    # A distance that is not one of the sport's (a race without a usable distance left an
    # older sport's distance) is not known: the method is judged on the sport (#417).
    known = distance if distance in (SPORTS.get(str(sport), {}).get("distances") or ()) else None
    if defn is not None and defn.method and not defn.fits(sport, known):
        out.append(
            {
                "kind": "method",
                "text": f"method {method} does not fit {sport} {distance or ''}".strip(),
            }
        )
    elif defn is not None and defn.method and defs is not None:
        # The method names a sport the goal has, but not all of them (a swim method for a
        # triathlon), or a sport method that cannot fill its sport (#801).
        found = plan_methods.season_gaps(defn, defs, {**chosen, "distance": known})
        if found["gaps"]:
            out.append(
                {
                    "kind": "method",
                    "gaps": found["gaps"],
                    "text": f"method {method} cannot plan a whole {sport}: no sessions for "
                    + ", ".join(found["gaps"]),
                }
            )
        for plan_sport, other in found["mixes"]:
            out.append(
                {
                    "kind": "sport_methods",
                    "text": f"method {other} cannot fill {plan_sport}: choose another sport method",
                }
            )
    alone = defn is not None and defn.no_race
    if block and method:
        alone = plan_blocks.serves(engine, block, str(method))
    if goal.get("none") and not alone:
        out.append(
            {
                "kind": "no_race",
                "text": "without a main race only a method that works without a race; "
                + (f"{method} needs a race" if method else "choose a method"),
            }
        )
    return out


def own_races_words() -> dict[str, Any]:
    from vibesynergy.query import races as own_races

    return own_races.sport_words()


def goal_races(engine: Any, today: date) -> list[dict[str, Any]]:
    """The races a main race can be (from today), as ``choice_problems`` reads them."""
    from vibesynergy.query import races as own_races

    return [
        {"id": r["source_id"], "sport": r.get("sport")}
        for r in own_races.rows(engine, today, since=today)
    ]


def check_choices(
    engine: Any, chosen: dict[str, Any], races: list[dict[str, Any]], change: dict[str, Any]
) -> None:
    """Refuse a change that leaves the main race, sport and method not fitting (#339),
    server side as the form does; only when the change sets one of them, so a change of
    other settings is never refused for an older set."""
    if not any(k in change for k in CHAIN):
        return
    found = choice_problems(engine, chosen, races)
    if found:
        raise ValueError("plan_builder: " + "; ".join(p["text"] for p in found))


# --- the plan form's option state (#417) -------------------------------------------------------

# Why an option of the plan form does not fit, in English (the portal translates; every text
# has its Dutch entry). Plain words, no coaching values: what fits comes from the knowledge-base
# methods (their sports, distances, ``no_race``, hours and add-ons) and the athlete's own
# races and settings, judged as the builder judges them (``choice_problems``).
NOT_FOR_SPORT = {
    "run": "Not made for running.",
    "triathlon": "Not made for a triathlon.",
    "ride": "Not made for cycling.",
    "swim": "Not made for swimming.",
}
FORM_REASONS = {
    "no_race_period": "Only with a race.",
    "past_race": "Longer than the time up to your race.",
    "incomplete": "Not complete in the knowledge base yet.",
    "needs_power": "Needs a power meter or smart trainer.",
    "needs_pool": "Needs a swimming pool.",
    "needs_race": "Only with a race.",
    "sports": "Does not fit the sports you picked.",
    "distance": "Not made for this race distance.",
    "race_sports": "Not made for the sports of this race.",
    "hours_min": "Asks for at least {n} hours a week.",
    "hours_max": "Made for at most {n} hours a week.",
    "excludes_strength": "Leaves out strength training.",
    "excludes_mobility": "Leaves out mobility.",
    "excludes_core": "Leaves out core and stability.",
}
# Why a choice the athlete had moved when his own later change made it not fit (#417), as
# the end of one plain line next to that field: "Period is now 16 weeks, because no race is
# chosen." ``{choice}``: the choice that moved.
FORM_BECAUSE = {
    "no_race_period": "no race is chosen",
    "needs_race": "no race is chosen",
    "past_race": "your race comes sooner",
    "incomplete": "{choice} is not complete yet",
    "needs_power": "{choice} needs a power meter",
    "needs_pool": "{choice} needs a swimming pool",
    "sports": "{choice} does not fit the sports you picked",
    "distance": "{choice} is not made for this race distance",
    "race_sports": "{choice} is not made for this race",
    "hours_min": "{choice} does not fit the time you have",
    "hours_max": "{choice} does not fit the time you have",
    "excludes_strength": "{choice} leaves out what you added",
    "excludes_mobility": "{choice} leaves out what you added",
    "excludes_core": "{choice} leaves out what you added",
}
# A line under a field, not about one option.
FORM_NOTES = {
    "weigh_race": "Your AI coach weighs which method suits this race.",
    "fixed_day": "{name} is a fixed moment on {day}: it stays in your week, also on a rest day.",
}


def _reason(key: str, **values: Any) -> dict[str, Any]:
    return {"text": FORM_REASONS[key], "because": FORM_BECAUSE[key], **values}


def _weeks_end(today: date, weeks: int) -> date:
    """The last day of a plan of ``weeks`` weeks from next Monday."""
    monday = today + timedelta(days=7 - today.weekday())
    return monday + timedelta(weeks=weeks, days=-1)


def race_sports(race_sport: Any) -> set[str] | None:
    """The sports a race of a sport is made of, from the vocabulary the builder has
    (``RACE_PLAN_SPORTS``, ``race_blocks.MULTI``). None: unknown (other, swimrun, none)."""
    from vibesynergy.query import race_blocks

    kind = str(race_sport or "").lower()
    if kind in race_blocks.MULTI:
        return set(race_blocks.MULTI[kind])
    allowed = RACE_PLAN_SPORTS.get(kind)
    return set(allowed) if allowed else None


@dataclass(frozen=True)
class FormJudge:
    """What the plan form is judged against, read once per call (#417): the builder settings
    as stored over the defaults, the goal races as ``choice_problems`` reads them, the KB
    methods, and how the form's answers become a settings change (the same change applying
    a concept saves, ``chat_results.settings_change``)."""

    current: dict[str, Any]
    races: list[dict[str, Any]]
    defs: dict[str, Any]
    change: Callable[[dict[str, Any]], dict[str, Any]]
    # The race formats (the bands of a custom distance).
    formats: dict[str, Any]

    def problems(self, answers: dict[str, Any]) -> list[dict[str, Any]]:
        """``choice_problems`` on the settings the answers would save, as the builder checks
        them when they are saved; only for a change that sets a part of the chain."""
        change = self.change(answers)
        if not any(k in change for k in CHAIN):
            return []
        merged = {**self.current, **change}
        found = choice_problems(None, merged, self.races, self.defs, self.formats)
        return [{**p, "sport": merged.get("sport")} for p in found]


def _method_reason(
    option: dict[str, Any], answers: dict[str, Any], judge: FormJudge | None
) -> dict[str, Any] | None:
    """Why a method does not fit (the builder's judgement on what would be saved)."""
    if judge is None:
        if answers.get("goal") == "none" and not option.get("no_race"):
            return _reason("needs_race")
        return None
    for problem in judge.problems({**answers, "method": option["value"]}):
        if problem["kind"] == "no_race":
            return _reason("needs_race")
        if problem["kind"] == "method":
            sport = problem.get("sport")
            if sport and sport not in (option.get("sports") or []):
                if answers.get("goal") == "none":
                    return _reason("sports")
                return {
                    "text": NOT_FOR_SPORT.get(str(sport), FORM_REASONS["sports"]),
                    "because": FORM_BECAUSE["race_sports"],
                }
            return _reason("distance")
    return None


def form_reasons(
    field: str,
    options: dict[str, list[dict[str, Any]]],
    answers: dict[str, Any],
    today: date,
    judge: FormJudge | None = None,
) -> dict[str, dict[str, Any]]:
    """Per option of ``field`` that does not fit the ``answers`` given so far, why
    (``{"text", ...values}``); an option not named fits. Generous: an option is left open
    unless it truly does not fit. The plan form (``coach_runner.functions``) asks this per
    field in the form's order with the answers of the fields before it, so a choice never
    greys an earlier one and a later choice that no longer fits is cleared, never kept.
    A method is judged as the builder judges the settings it would save (``judge``)."""
    goal_value = answers.get("goal")
    goal = next(
        (
            o
            for o in options.get("goal", [])
            if goal_value not in (None, "none") and o["value"] == goal_value
        ),
        None,
    )
    out: dict[str, dict[str, Any]] = {}
    if field == "period":
        for option in options.get("period", []):
            if option["value"] == "race":
                if goal is None:
                    out["race"] = _reason("no_race_period")
            elif goal is not None and goal.get("date"):
                race_day = date.fromisoformat(str(goal["date"])[:10])
                if _weeks_end(today, int(option["value"])) > race_day:
                    out[option["value"]] = _reason("past_race")
        return out
    if field != "method":
        return out
    hours = next((o for o in options.get("hours", []) if o["value"] == answers.get("hours")), None)
    extras = answers.get("extras") or []
    race_kind = str(goal.get("sport") or "").lower() if goal is not None else ""
    # A race of several sports the builder has no plan sport for (a duathlon): a method that
    # covers none of them does not fit.
    made_of = race_sports(race_kind) if race_kind not in RACE_PLAN_SPORTS else None
    for option in options.get("method", []):
        if option.get("coach"):
            continue  # "let the AI coach choose" always fits
        value = option["value"]
        if option.get("incomplete"):
            out[value] = _reason("incomplete")
            continue
        if option.get("no_power") or option.get("no_pool"):
            out[value] = _reason("needs_power" if option.get("no_power") else "needs_pool")
            continue
        own = set(option.get("sports") or [])
        if made_of and own and not (own & made_of):
            out[value] = _reason("race_sports")
            continue
        found = _method_reason(option, answers, judge)
        if found is not None:
            out[value] = found
            continue
        span = option.get("hours")
        if hours is not None and isinstance(span, list) and len(span) == 2:
            low, high = hours.get("from") or 0, hours.get("to")
            if high is not None and high < span[0]:
                out[value] = _reason("hours_min", n=span[0])
                continue
            if low >= span[1]:
                out[value] = _reason("hours_max", n=span[1])
                continue
        left_out = set(option.get("excludes") or [])
        for extra in extras:
            if extra in left_out:
                out[value] = _reason(f"excludes_{extra}")
                break
    return out


def form_notes(
    field: str,
    options: dict[str, list[dict[str, Any]]],
    answers: dict[str, Any],
    current: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Lines under a field of the plan form that are about the field, not one option
    (#417): a race whose sports the builder cannot read (the AI coach weighs the method),
    and a saved fixed moment on a day not picked as a training day (it stays in the week,
    as the builder places it, ``_place``)."""
    out: list[dict[str, Any]] = []
    if field == "method":
        goal = next((o for o in options.get("goal", []) if o["value"] == answers.get("goal")), None)
        if (
            goal is not None
            and goal.get("value") != "none"
            and race_sports(goal.get("sport")) is None
        ):
            out.append({"text": FORM_NOTES["weigh_race"]})
    if field == "days" and current is not None and answers.get("days"):
        days = {int(d) for d in answers["days"]}
        seen: set[tuple[str, int]] = set()
        for moment in fixed_moments(current):
            day = moment.get("day")
            name = str(moment.get("name") or moment.get("kind") or "")
            if isinstance(day, int) and day not in days and (name, day) not in seen:
                seen.add((name, day))
                out.append(
                    {
                        "text": FORM_NOTES["fixed_day"],
                        "name": name,
                        "weekday": day,
                    }
                )
    return out


def method_choices(
    engine: Any, current: dict[str, Any], workout: Any, lang: str = "nl"
) -> dict[str, Any]:
    """The methods for the builder (#252, #253): the ids on offer for this sport and distance
    (and the chosen one, also when it is not), per method its card, add-ons, defaults and
    choices, the methods that are there but not on offer with why, and the one-line
    explanations of the builder's choices from the KB."""
    from vibesynergy.query import plan_custom_distance, plan_methods, template_season

    current = plan_custom_distance.shown(engine, current)
    texts = plan_methods.help_texts(engine, lang)
    if template_season.enabled() and "taper_weeks" in texts.get("options", {}):
        more = i18n.translator(lang)(
            "When a plan template builds the plan, the race week is one of these weeks."
        )
        texts["options"]["taper_weeks"] += f" {more}"
    sport, distance = current.get("sport"), current.get("distance")
    found = plan_methods.offered(engine, sport, distance, workout, lang=lang)
    defs = plan_methods.definitions(engine)
    ids = [m["id"] for m in found if m["offered"]]
    if current.get("method") and current["method"] not in ids:
        ids.append(current["method"])
    info: dict[str, Any] = {}
    for row in found:
        defn = defs.get(row["id"])
        base = plan_methods.card_info(defn, sport, distance, lang) if defn else {"id": row["id"]}
        info[row["id"]] = {**base, **row}
    for ident in ids:
        info.setdefault(
            ident, {"id": ident, "name": ident, "offered": False, "missing": ["artikel"]}
        )
    return {
        "methods": ids,
        "method_info": info,
        "unavailable": [
            {"id": m["id"], "name": m["name"], "missing": m["missing"], "fits": m["fits"]}
            for m in found
            if not m["offered"] and m["season"]
        ],
        "help": texts,
    }


# How far ahead the builder reads the events that stand for fixed moments (#424): the longest
# season it builds (``_season``: two years at most), a bound, not a coaching value.
MOMENT_DAYS = 2 * 366


def event_moments(engine: Any, today: date) -> list[dict[str, Any]]:
    """The moments the builder places (#249), read from the events (#424)."""
    from vibesynergy.query import fixed_events

    return fixed_events.moments(engine, today, today + timedelta(days=MOMENT_DAYS), today)


def complete_options(
    current: dict[str, Any], chosen: dict[str, Any], info: dict[str, Any] | None
) -> None:
    """Complete a request (#804): an option the athlete did not choose (``chosen``: stored or
    in the request) takes the method's value (``plan_methods.option_defaults``, also what the
    portal fills in when a method is picked), so a new plan, a request that leaves options
    out (chat, MCP) and the form give the same plan. A deliberate method switch in the form
    takes the new method's values for all six options (``method_info[id].completed``); in a
    partial change the stored choices stay. Edits ``current`` in place."""
    from vibesynergy.query import plan_methods

    if not info:
        return
    for key, value in plan_methods.option_defaults(info).items():
        if key not in chosen:
            current[key] = value


def settings(engine: Any, data_dir: Any, today: date, lang: str = "nl") -> dict[str, Any]:
    """The defaults from the current plan with what the athlete chose on top."""
    from vibesynergy.query import (
        plan_preferences,
        race_formats,
        recent_start,
        training_plan,
        workout_method,
    )

    chosen = chosen_settings(data_dir)
    method = workout_method.load(engine)
    plain = defaults(engine, today)
    if "distance" in chosen or chosen.get("goal", plain["goal"]) != plain["goal"]:
        plain.pop("custom", None)  # the kilometres of the plan's own race, not of this choice
    current = {**plain, **chosen}
    # Fixed moments are events since #424: every event with a workout, per date
    # (``fixed_events.moments``). The fixed moments stored before are only read to convert
    # them (``fixed_events.convert``).
    current["fixed"] = event_moments(engine, today)
    races = [
        {
            "id": r["source_id"],
            "title": r["title"],
            "date": str(r["date"]),
            "priority": r.get("priority"),
            "sport": r.get("sport"),
        }
        for r in training_plan.overview(engine, today)["races"]
    ]
    methods = method_choices(engine, current, method, lang)
    complete_options(current, chosen, methods["method_info"].get(current.get("method")))
    season = season_races(engine, current, today, method)
    return {
        "settings": current,
        "chosen": sorted(chosen),
        "races": races,
        # Every race in the season with its priority or the one VS proposes (#254).
        "season_races": season["races"],
        "choices": {
            **methods,
            # The bands of a custom distance: the form judges the methods by them too.
            "custom_bands": race_formats.load(engine).get("plan_bands") or {},
            # Per sport with a race block: the method VS suggests and the ones on offer.
            "block_sports": season["sports"],
            "sports": {
                k: {n: v if isinstance(v, str) else list(v) for n, v in d.items()}
                for k, d in SPORTS.items()
            },
            "rhythms": list(RHYTHMS),
            # The calmer start is offered while a complaint is open; it is his choice.
            "open_complaint": recent_start.open_complaint(engine),
            "priorities": list(PRIORITIES),
            # What the main race allows (#339): per race sport the plan sports and the type.
            "race_sports": {k: list(v) for k, v in RACE_PLAN_SPORTS.items()},
            "race_types": dict(RACE_TYPES),
            "race_sport_words": own_races_words(),
            "min_training_days": MIN_TRAINING_DAYS,
            # Mobility's placements, and the method's defaults (None: not in the KB yet).
            # Fixed moments (#249): the kinds with the form's defaults, and the choices.
            "fixed": {
                "kinds": {
                    k: {"load": v["load"], "counts_toward_hours": v["counts"]}
                    for k, v in FIXED_KINDS.items()
                },
                "times": list(FIXED_TIMES),
                "loads": list(FIXED_LOADS),
                "frequencies": list(FIXED_FREQUENCIES),
                "max": MAX_FIXED,
            },
            # Mobility and core (#126, #250): only on or off; how often and when come from
            # the method's [mobility] and [core] (#339; None: not in the KB yet).
            # What a swim can need (#256): what you can tick off.
            "equipment": workout_method.swim_kit(method),
            "pool_equipment": workout_method.pool_kit(method),
            # What the strength, and the mobility and core exercises can need, in the same
            # setting.
            "strength_equipment": list(
                (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("equipment") or []
            ),
            "light_equipment": workout_method.light_kit(method),
            "ride_equipment": workout_method.ride_kit(method),
            "run_equipment": workout_method.run_kit(method),
            "mobility": {"defaults": mobility_defaults(method)},
            "core": {"defaults": core_defaults(method)},
            # Day preferences (#270, #335): every day one is several weekdays or none. The
            # stored choices no longer used (#335, #339) are named once, until the next save
            # drops them.
            "preferences": {
                "days": list(plan_preferences.DAY_KEYS),
                "unused": unused(chosen),
            },
        },
    }


def _kb_split(
    current: dict[str, Any], kb: dict[str, Any] | None, plan: Any, sports: set[str]
) -> dict[str, float] | None:
    """The KB's shares of the hours per sport (#285): ``[split.<sport>]`` of the training
    method (its variants included) when it has one that reads, else the season method's;
    ``by_distance.<distance>`` of that table on top. None: no rule that names exactly
    ``sports``."""
    for source in (plan.data if plan is not None else None, kb):
        table = source.get("split") if isinstance(source, dict) else None
        node = table.get(current.get("sport") or "") if isinstance(table, dict) else None
        if not isinstance(node, dict):
            continue
        by_distance = node.get("by_distance")
        extra = (
            by_distance.get(current.get("distance") or "")
            if isinstance(by_distance, dict)
            else None
        )
        shares = {k: v for k, v in node.items() if k != "by_distance"}
        if isinstance(extra, dict):
            shares.update(extra)
        if set(shares) == sports and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
            for v in shares.values()
        ):
            total = sum(shares.values())
            return {name: float(share) / total for name, share in shares.items()}
    return None


def _split(
    current: dict[str, Any], kb: dict[str, Any] | None = None, plan: Any = None
) -> dict[str, float]:
    """The season's own sports and their share of the hours. One sport has them all; several
    sports follow the KB's ``[split]`` (``_kb_split``), or the builder's own without one."""
    sport = current.get("sport") or "run"
    if sport != "triathlon":
        return {sport if sport in ("run", "ride", "swim") else "run": 1.0}
    own = SPLITS["long" if current.get("distance") in ("middle", "full") else "short"]
    return _kb_split(current, kb, plan, set(own)) or own


def season_races(engine: Any, current: dict[str, Any], today: date, workout: Any) -> dict[str, Any]:
    """Building from the calendar (#254): every race from today with its stored priority or
    the one VS proposes (the goal race A; others B or C by the KB's ``[blocks]``), whether
    it is in another sport than the season's (and so gets a race block), and per such sport
    the sport method VS suggests and the ones on offer."""
    from vibesynergy.query import race_blocks, season_method
    from vibesynergy.query import races as own_races

    kb = season_method.load(engine)
    found = own_races.rows(engine, today, since=today)
    listed = [{"id": r["source_id"], "title": r["title"], "date": str(r["date"])} for r in found]
    goal_day = _race_date(current, listed)
    goal = (current.get("goal") or {}).get("race")
    main = set(_split(current))
    out: list[dict[str, Any]] = []
    sports: dict[str, list[str]] = {}
    for r in found:
        is_goal = r["source_id"] == goal
        proposed = "A" if is_goal else race_blocks.propose(kb, r, goal_day)
        priority = r.get("priority") or proposed
        sport = race_blocks.sport_of(r)
        block = sport is not None and sport not in main and priority in ("B", "C") and not is_goal
        if block and sport is not None:
            sports.setdefault(sport, []).append(r["title"])
        km = race_blocks.race_km(r)
        out.append(
            {
                "id": r["source_id"],
                "title": r["title"],
                "date": r["date"].isoformat(),
                "sport": r.get("sport"),
                "distance_km": round(km, 2) if km else None,
                "priority": r.get("priority"),
                "proposed": proposed if not r.get("priority") or is_goal else None,
                "goal": is_goal,
                "block": block,
            }
        )
    return {
        "races": out,
        "sports": [
            {
                "sport": sport,
                "races": titles,
                "on": race_blocks.wanted(current, sport),
                "chosen": (current.get("sport_methods") or {}).get(sport),
                "suggested": race_blocks.suggested_method(engine, current, sport, kb),
                "methods": race_blocks.method_choices(engine, sport, workout),
            }
            for sport, titles in sorted(sports.items())
        ],
    }


# The draft (part 3) ------------------------------------------------------------------
# A first plan from the settings, to look at: nothing is written to the plan. Phases after
# Friel (base, build, peak, taper, race week), the rhythm's recovery weeks, hours rising from
# the minimum to the maximum, a split over the sports by race type, and sessions from the
# workout library on a fixed weekly pattern, then your rest days and fixed moments (``_when``).
# The coach adjusts the draft.

# The builder's own shares of the hours per sport, like its shares below: the season
# method's ``[split.triathlon]`` (or the training method's) wins over them (#285).
SPLITS = {
    "long": {"swim": 0.2, "ride": 0.5, "run": 0.3},  # middle and full distance
    "short": {"swim": 0.25, "ride": 0.4, "run": 0.35},  # super sprint to olympic
}
RECOVERY_SHARE = 0.65
TAPER_SHARES = (0.7, 0.5, 0.5, 0.5)
RACE_SHARE = 0.4
PEAK_SHARE = 0.9
PEAK_WEEKS = 2


def _race_date(current: dict[str, Any], races: list[dict[str, Any]]) -> date | None:
    goal = current.get("goal") or {}
    if goal.get(plan_blocks.UNTIL):  # a block without a race: its last day
        return date.fromisoformat(goal[plan_blocks.UNTIL])
    if goal.get("new"):
        return date.fromisoformat(goal["new"]["date"])
    found = next((r for r in races if r["id"] == goal.get("race")), None)
    return date.fromisoformat(found["date"][:10]) if found else None


def _race_name(current: dict[str, Any], races: list[dict[str, Any]]) -> str:
    """What the main race is called; a first plan is named after it."""
    goal = current.get("goal") or {}
    return (goal.get("new") or {}).get("name") or next(
        (r["title"] for r in races if r["id"] == goal.get("race")), ""
    )


def _phases(
    n: int,
    taper: int,
    rhythm: str,
    peak_weeks: int = PEAK_WEEKS,
    begin: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """(phase, kind) per week: kind is load, recovery, taper or race. ``begin`` (#251): where
    the athlete is: the base and build weeks already done count toward the base's length,
    and the rhythm of the phase he is in goes on from ``position`` (load weeks since his
    last recovery week)."""
    out: list[tuple[str, str]] = []
    taper = min(taper, max(n - 1, 0))
    peak = min(peak_weeks, max(n - 1 - taper, 0))
    rest = max(n - 1 - taper - peak, 0)
    base = round(rest * 0.6)
    offset, going = 0, None
    if begin is not None:
        base_done, build_done = begin["base_done"], begin["build_done"]
        if build_done or begin.get("phase") == "build":
            base = 0
        else:
            base = min(max(round((rest + base_done) * 0.6) - base_done, 0), rest)
        offset, going = begin["position"], begin.get("phase")
    cycle = 4 if rhythm == "3:1" else 3
    position = 0
    for i in range(rest):
        phase = "base" if i < base else "build"
        # The rhythm runs on across the base to build change (#679 P03): only the first
        # week takes the athlete's own position.
        if i == 0:
            position = offset if going is not None else 0
        kind = "recovery" if position >= cycle - 1 else "load"
        position = 0 if kind == "recovery" else position + 1
        out.append((phase, kind))
    out += [("peak", "load")] * peak + [("taper", "taper")] * taper
    if n:
        out.append(("race", "race"))
    return out[-n:] if n else out


def _alloc(phases: list[dict[str, Any]], weeks: int) -> dict[str, int]:
    """``weeks`` over the phases by their shares, rounding the running total (so two phases
    of 0.6 and 0.4 give ``round(weeks * 0.6)`` and the rest, as ``_phases`` does)."""
    total = sum(float(p["share"]) for p in phases)
    out: dict[str, int] = {}
    cum, before = 0.0, 0
    for p in phases:
        cum += float(p["share"])
        upto = round(weeks * cum / total) if total else 0
        out[p["id"]] = upto - before
        before = upto
    return out


def _fit_band(phases: list[dict[str, Any]], counts: dict[str, int]) -> dict[str, int]:
    """The weeks of the phases kept inside the method's own band (``weeks = [low, high]``,
    #811): the share gives the first count; a phase outside its band moves to it, and the
    weeks that frees or takes go to the other phases with room, the biggest share first. When
    the bands cannot hold the season (too short or too long), the counts stay as the shares
    gave them and ``_band_notes`` says so."""
    bands: dict[str, tuple[int, float]] = {}
    for p in phases:
        found = p.get("weeks")
        if isinstance(found, list) and len(found) == 2 and all(isinstance(v, int) for v in found):
            bands[p["id"]] = (found[0], found[1])
        else:
            bands[p["id"]] = (0, float("inf"))
    out = {pid: int(min(max(counts.get(pid, 0), bands[pid][0]), bands[pid][1])) for pid in bands}
    diff = sum(counts.get(pid, 0) for pid in bands) - sum(out.values())
    order = sorted(phases, key=lambda p: -float(p.get("share") or 0))
    while diff:
        step = 1 if diff > 0 else -1
        room = [
            p["id"]
            for p in order
            if (out[p["id"]] < bands[p["id"]][1] if step > 0 else out[p["id"]] > bands[p["id"]][0])
        ]
        if not room:
            return counts
        out[room[0]] += step
        diff -= step
    return out


def _band_notes(frame: list[dict[str, Any]], plan: Any) -> list[dict[str, Any]]:
    """The note that says why a phase is outside its method band: the season is too short or too
    long for the bands together (#811). One note, naming the phases."""
    counts = Counter(w.get("method_phase") for w in frame)
    out_of: list[str] = []
    ids: list[str] = []
    for p in plan.phases:
        found = p.get("weeks")
        if not (isinstance(found, list) and len(found) == 2) or p["maps_to"] in ("taper", "race"):
            continue
        if "share" in p and not found[0] <= counts.get(p["id"], 0) <= found[1]:
            out_of.append(f"{p['id']} {counts.get(p['id'], 0)} ({found[0]}-{found[1]})")
            ids.append(p["id"])
    if not out_of:
        return []
    return [
        plan_texts.with_text(
            {
                "kind": "method",
                "phases": ids,
                "name": plan.name(),
                "weeks": len(frame),
                "bands": out_of,
            }
        )
    ]


def _layout_phases(
    n: int, taper: int, rhythm: str, plan: Any, begin: dict[str, Any] | None = None
) -> list[tuple[str, str, str | None]]:
    """(phase id, kind, cycle week kind) per week from a method's phases (#253): the fixed
    phases (a peak) their weeks, the taper the chosen weeks, the race one week, and the
    weeks left over the phases with a share. The rhythm's recovery weeks fall in the phases
    ``recovery_in`` names; a phase with a ``cycle`` follows it when the rhythm is ``block``.
    ``begin`` (#251) as in ``_phases``: the phases the season starts with (base, or build in a
    method that lays it first) count their weeks already done."""
    from vibesynergy.query import plan_methods

    layout = plan.phases
    taper = min(taper, max(n - 1, 0))
    room = max(n - 1 - taper, 0)
    ends = ("taper", "race")
    flex = [p for p in layout if "share" in p and p["maps_to"] not in ends]
    fixed: dict[str, int] = {}
    for p in layout:
        if "share" in p or p["maps_to"] in ends or "fixed" not in p:
            continue
        fixed[p["id"]] = min(int(p["fixed"]), room)
        room -= fixed[p["id"]]
    rest = room
    if begin is None:
        counts = _alloc(flex, rest)
    else:
        base = [p for p in flex if p["maps_to"] == "base"]
        others = [p for p in flex if p["maps_to"] != "base"]
        total = sum(float(p["share"]) for p in flex) or 1.0
        share = sum(float(p["share"]) for p in base) / total
        base_done, build_done = begin["base_done"], begin["build_done"]
        if not others:
            base_total = rest
        elif not base:
            base_total = 0
        elif flex[0] in others and (build_done or begin.get("phase") == "build"):
            # A method that lays build before base (#1020): in base the build is behind him,
            # in build the weeks of it that are done count. Base weeks from before the season
            # (of another method) count as they did when it was laid out (the last branch).
            if begin.get("phase") == "base":
                base_total = rest
            elif base_done:
                done = base_done + build_done
                base_total = min(max(round((rest + done) * share) - base_done, 0), rest)
            else:
                left = max(round((rest + build_done) * (1 - share)) - build_done, 0)
                base_total = rest - min(left, rest)
        elif build_done or begin.get("phase") == "build":
            base_total = 0
        else:
            base_total = min(max(round((rest + base_done) * share) - base_done, 0), rest)
        counts = {**_alloc(base, base_total), **_alloc(others, rest - base_total)}
    if begin is None:
        counts = _fit_band(flex, counts)
    cycle = plan_methods.CYCLE.get(rhythm)
    recovery_in = set(plan.rhythm.get("recovery_in") or [])
    offset, going = (begin["position"], begin.get("phase")) if begin else (0, None)
    out: list[tuple[str, str, str | None]] = []
    has_taper = has_race = False
    position = 0  # load weeks since the last recovery week; carried over the phases (#679 P03)
    for p in layout:
        pid, std = p["id"], p["maps_to"]
        if p in flex:
            if going is not None and std == going:
                position, going = offset, None
            elif pid not in recovery_in:
                position = 0  # a phase without the rhythm restarts it
            kinds = p.get("cycle") if rhythm == "block" else None
            if kinds:
                position = 0
            for i in range(counts.get(pid, 0)):
                if isinstance(kinds, list) and kinds:
                    week_kind = str(kinds[i % len(kinds)])
                    found = (plan.week_kinds.get(week_kind) or {}).get("kind")
                    out.append((pid, "recovery" if found == "recovery" else "load", week_kind))
                    continue
                kind = "load"
                if cycle and pid in recovery_in and position >= cycle - 1:
                    kind = "recovery"
                position = 0 if kind == "recovery" else position + 1
                out.append((pid, kind, None))
            if pid not in recovery_in:
                position = 0  # its weeks are no part of the next phase's cycle
        elif std == "taper":
            has_taper = True
            out += [(pid, "taper", None)] * taper
        elif std == "race":
            has_race = True
            if n:
                out.append((pid, "race", None))
        else:
            out += [(pid, "load", None)] * fixed.get(pid, 0)
    if not has_taper:
        at = len(out) - 1 if has_race and n else len(out)
        out[at:at] = [("taper", "taper", None)] * taper
    if not has_race and n:
        out.append(("race", "race", None))
    return out[-n:] if n else out


def _round_quarter(hours: float) -> float:
    return round(hours * 4) / 4


def _hours(
    weeks: list[tuple[str, str]],
    low: float,
    high: float,
    values: dict[str, Any] | None = None,
    begin: dict[str, Any] | None = None,
) -> list[float]:
    """Hours per week: rising from ``low`` to ``high`` over the load weeks, then the shares
    of recovery, peak, taper and race week (``_kb_values``; the code's own without one).
    A load week is at most ``max_ramp`` (KB ``[recent]``) above the load week before it, with
    or without ``begin`` (#679 P06). ``begin`` (#251): the load weeks rise from its
    ``first_hours`` instead, each at most ``ramp`` above the load week before
    (``block_ramp`` until the first recovery week). Its ``kept_hours``: load weeks stay
    between now and the first new week; the build goes on from the last of them."""
    values = values or {
        "recovery_share": RECOVERY_SHARE,
        "taper_shares": TAPER_SHARES,
        "race_share": RACE_SHARE,
        "peak_share": PEAK_SHARE,
    }
    loading = sum(1 for p, k in weeks if p in ("base", "build") and k == "load")
    out: list[float] = []
    seen, last = 0, low
    planned = _round_quarter(low)
    taper_i = 0
    shares = values["taper_shares"]
    ramp = values.get("max_ramp")
    if begin is not None:
        low = last = begin["first_hours"]
        planned = _round_quarter(low)
        ramp = begin["block_ramp"] if begin.get("block_ramp") is not None else begin["ramp"]
    previous: float | None = None
    if begin is not None and begin.get("kept_hours"):
        kept = min(float(begin["kept_hours"]), high)
        low = last = kept + (high - kept) / max(loading, 1)
        planned, previous = _round_quarter(kept), kept
    for phase, kind in weeks:
        if phase in ("base", "build") and kind == "load":
            last = low + (high - low) * (seen / max(loading - 1, 1))
            if previous is not None and ramp is not None:
                last = min(last, previous * (1 + ramp))
            previous = last
            seen += 1
            out.append(_round_quarter(last))
            planned = out[-1]
        elif kind == "recovery":
            out.append(_round_quarter(planned * values["recovery_share"]))
            if begin is not None:
                ramp = begin["ramp"]
        elif phase == "peak":
            out.append(_round_quarter(high * values["peak_share"]))
            planned = out[-1]
        elif kind == "taper":
            out.append(_round_quarter(high * shares[min(taper_i, len(shares) - 1)]))
            taper_i += 1
        else:
            out.append(_round_quarter(high * values["race_share"]))
    return out


# (weekday, template, share of the sport's minutes or None for the template's own length)
PATTERN: dict[str, dict[str, list[tuple[int, str, float | None]]]] = {
    "run": {
        "base": [(1, "run_easy", 0.3), (2, "run_easy", 0.25), (6, "run_long", 0.45)],
        "build": [(1, "run_intervals", None), (2, "run_easy", 0.3), (6, "run_long", 0.45)],
        "peak": [(1, "run_intervals", None), (2, "run_easy", 0.3), (6, "run_long", 0.45)],
        "recovery": [(2, "run_easy", 0.5), (6, "run_easy", 0.5)],
        "taper": [(1, "run_easy", 0.5), (5, "run_easy", 0.5)],
        "race": [(2, "run_easy", None)],
    },
    "ride": {
        "base": [(1, "ride_force", None), (5, "ride_endurance", 1.0)],
        "build": [(1, "ride_sweetspot", None), (5, "ride_endurance", 1.0)],
        "peak": [(1, "ride_sweetspot", None), (5, "ride_endurance", 1.0)],
        "recovery": [(5, "ride_endurance", 1.0)],
        "taper": [(1, "ride_endurance", 0.4), (5, "ride_endurance", 0.6)],
        "race": [(1, "ride_endurance", None)],
    },
    "swim": {
        "base": [(0, "swim_technique", 0.35), (2, "swim_long", 0.65)],
        "build": [(0, "swim_technique", 0.25), (1, "swim_long", 0.45), (2, "swim_css", 0.3)],
        "peak": [(0, "swim_technique", 0.25), (1, "swim_long", 0.45), (2, "swim_css", 0.3)],
        "recovery": [(0, "swim_technique", None)],
        "taper": [(0, "swim_technique", 0.4), (2, "swim_steady", 0.6)],
        "race": [(0, "swim_technique", None)],
    },
}
# The long swim before an open-water race is one continuous swim (#738, KB ``[open_water]``).
OPEN_WATER_PATTERN: dict[str, dict[str, list[tuple[int, str, float | None]]]] = {
    "swim": {
        "build": [(0, "swim_technique", 0.25), (1, "swim_continuous", 0.45), (2, "swim_css", 0.3)],
        "peak": [(0, "swim_technique", 0.25), (1, "swim_continuous", 0.45), (2, "swim_css", 0.3)],
    }
}
OPEN_WATER_APPLIES = {"triathlon": ("middle", "full"), "swim": ("3800m", "5k")}
TESTS = {"run": (1, "run_test"), "ride": (5, "ride_ftp_test"), "swim": (2, "swim_css_test")}
TEST_TEMPLATES = frozenset(template for _, template in TESTS.values())


def _strength_rule(kb: dict[str, Any]) -> dict[str, Any] | None:
    """The season method's ``[strength]`` (#737): what a week of strength holds when no
    training method says (the builder of before #253): ``phases`` (the templates of a phase),
    ``per_week`` (how many of them), ``place`` (where the sessions go, ``STRENGTH_PLACEMENTS``,
    several in order of preference), ``days`` (fixed weekdays, when it has no ``place``) and
    ``stop_days_before_A``. None: the article has none, so the builder adds no strength."""
    node = kb.get("strength")
    if not isinstance(node, dict):
        return None
    phases = node.get("phases")
    per_week = node.get("per_week")
    stop = node.get("stop_days_before_A")
    return {
        "phases": {
            k: [t for t in v if isinstance(t, str)]
            for k, v in (phases if isinstance(phases, dict) else {}).items()
            if isinstance(v, list)
        },
        "per_week": {
            k: int(v)
            for k, v in (per_week if isinstance(per_week, dict) else {}).items()
            if isinstance(v, int) and not isinstance(v, bool)
        },
        "place": placements(node.get("place")),
        "days": [d for d in node.get("days") or [] if isinstance(d, int) and 0 <= d <= 6],
        "stop": int(stop)
        if isinstance(stop, (int, float)) and not isinstance(stop, bool)
        else None,
    }


def strength_days(
    count: int,
    specs: list[Any],
    current: dict[str, Any],
    place: list[str],
    days: list[int],
    default: list[str],
    blocked: set[int] | frozenset[int] = frozenset(),
) -> list[int]:
    """The weekdays of a load week's strength sessions (#737; STR-1 and STR-2). Where, first
    that applies: the method's ``place`` (a list of ``STRENGTH_PLACEMENTS`` in order of
    preference), the method's fixed ``days``, the season method's default ``place``. A
    placement picks the
    days of the week's key sessions (``hard_day``: strength after the key session, on its
    day), of easy sessions (``after_easy``) or without an endurance session (``rest_day``);
    two strength days are at least two days apart. What the preferred placements do not
    give is filled from the others in that order. ``blocked``: weekdays strength does not
    go on (around a hard fixed moment, the method's days before an A race)."""
    order = place  # the athlete's strength_place is retired (#339): not read
    training = [d for d in range(7) if d not in rest_days(current) and d not in blocked]
    picked: list[int] = []
    fixed = [] if order else days[:count]
    if not order:
        picked = [d for d in fixed if d in training]
        if fixed and len(picked) == len(fixed):
            return fixed
        # A fixed day he does not train: another one, as far from the day that stays.
        count = len(fixed) or count
        order = default
    by_role: dict[str, list[int]] = {"hard_day": [], "after_easy": [], "rest_day": []}
    busy = set()
    for day, sport, _template, _share, role in specs:
        if sport == "strength":
            continue
        busy.add(day)
        if role in KEY_ROLES:
            by_role["hard_day"].append(day)
        elif role in ("easy", "recovery", "steady"):
            by_role["after_easy"].append(day)
    by_role["rest_day"] = [d for d in training if d not in busy]
    for kind in [*order, *(k for k in STRENGTH_PLACEMENTS if k not in order)]:
        for day in sorted(set(by_role[kind])):
            if day in training and all(abs(day - p) >= 2 for p in picked) and len(picked) < count:
                picked.append(day)
    if fixed and len(picked) < len(fixed):
        return fixed  # no such day: the week's own rules move or name it
    return sorted(picked)


def _strength_specs(
    templates: list[str],
    specs: list[Any],
    current: dict[str, Any],
    place: list[str],
    days: list[int],
    default: list[str],
    stop: Any = frozenset(),
) -> list[Spec]:
    """The week's strength specs: the templates on ``strength_days``, none on a stopped day."""
    where = strength_days(len(templates), specs, current, place, days, default)
    return [
        (day, "strength", template, None, "strength")
        for day, template in zip(where, templates, strict=False)
        if day not in stop
    ]


def _strength_on_key_days(
    start: date,
    sessions: list[dict[str, Any]],
    current: dict[str, Any],
    place: list[str],
    blocked: set[int] | frozenset[int] = frozenset(),
) -> list[dict[str, Any]]:
    """The week with its strength on the key sessions' days as they are now (STR-2, #810).
    ``strength_days`` reads the pattern's days; a day preference, a rest day or a fixed
    moment moves a key session afterwards, and strength follows it. Only for a method that
    places strength on the hard days first, and only a week where fewer strength sessions
    are on a key session's day than can be; ``blocked``: weekdays strength stays off."""
    if place[:1] != ["hard_day"]:
        return sessions

    def weekday(s: dict[str, Any]) -> int:
        return (date.fromisoformat(s["date"]) - start).days

    mine = sorted(
        (s for s in sessions if s["sport"] == "strength" and not s.get("fixed")), key=weekday
    )
    # A fixed strength moment is that day's strength: no second one joins it.
    blocked = set(blocked) | {
        weekday(s) for s in sessions if s["sport"] == "strength" and s.get("fixed")
    }
    open_days = set(range(7)) - set(rest_days(current)) - blocked
    keys = sorted(
        {weekday(s) for s in sessions if s.get("role") in KEY_ROLES and not s.get("fixed")}
        & open_days
    )
    spaced: list[int] = []
    for day in keys:
        if not spaced or day - spaced[-1] >= 2:
            spaced.append(day)
    if not mine or sum(weekday(s) in keys for s in mine) >= min(len(mine), len(spaced)):
        return sessions
    specs = [
        (weekday(s), s["sport"], s.get("template"), None, s.get("role"))
        for s in sessions
        if s["sport"] != "strength" and not s.get("fixed")
    ]
    where = strength_days(len(mine), specs, current, place, [], place, blocked)
    if len(where) < len(mine):
        return sessions  # no room for all of them that way: they stay
    moved = {
        id(s): {**s, "date": (start + timedelta(days=day)).isoformat()}
        for s, day in zip(mine, where, strict=True)
        if day != weekday(s)
    }
    out = [moved.get(id(s), s) for s in sessions]
    return sorted(out, key=lambda s: (s["date"], s["sport"]))


def _legacy_role(template: str, share: float | None, rows: list[Any], method: Any) -> str:
    """The role of a row of the builder's own pattern (#268): a hard template is the key
    session, a ``*_long`` template or the one share of the whole sport the long one, the
    other shared rows easy."""
    from vibesynergy.query import workout_method

    found = (method if method is not None else workout_method.load(None)).values(template)
    if found.get("load") == "hard":
        return "key1"
    if found.get("structure") == "swim_continuous":
        return "long"  # the long swim before an open-water race (#738)
    shared = [r for r in rows if r[2] is not None]
    if template.endswith("_long") or (share == 1.0 and len(shared) == 1):
        return "long"
    return "easy"


Spec = tuple[int, str, str, float | None, str | None]


def _legacy_specs(
    key: str,
    phase: str,
    kind: str,
    minutes: dict[str, float],
    current: dict[str, Any],
    method: Any,
    pattern: dict[str, Any] | None,
    no_tests: set[str] | frozenset[str],
    no_strength: frozenset[int] = frozenset(),
) -> list[Spec]:
    """The week's (day, sport, template, wanted minutes, role) from the builder's own pattern
    and the KB season method (the builder before #253; Friel without its article).
    ``no_strength``: the weekdays in the last days before an A race without strength."""
    from vibesynergy.query import workout_library

    specs: list[Spec] = []
    for sport, total in minutes.items():
        rows = list((pattern or PATTERN)[sport][key])
        ow = (pattern or {}).get("_open_water") or {
            "applies": OPEN_WATER_APPLIES,
            "swim": OPEN_WATER_PATTERN["swim"],
        }
        if sport == "swim" and current.get("distance") in ow["applies"].get(
            current.get("sport"), ()
        ):
            rows = list(ow["swim"].get(key) or rows)
        roles = [_legacy_role(t, share, rows, method) for _, t, share in rows]
        if current.get("tests") and kind == "recovery" and sport in TESTS and sport not in no_tests:
            rows.append(TESTS[sport] + (None,))
            roles.append("test")
        for (day, template, share), role in zip(rows, roles, strict=True):
            wanted = total * share if share is not None else None
            if not workout_library.sizable(template, method):
                wanted = None
            specs.append((day, sport, template, wanted, role))
    if current.get("sport") == "triathlon" and phase in ("build", "peak") and kind == "load":
        specs.append((5, "run", "run_brick", None, "brick"))
    rule = (pattern or {}).get("_strength")
    if current.get("strength") and kind == "load" and rule:
        templates = list(rule["phases"].get(phase, []))
        if phase in rule["per_week"]:
            templates = templates[: rule["per_week"][phase]]
        specs += _strength_specs(
            templates, specs, current, rule["place"], rule["days"], rule["place"], no_strength
        )
    return specs


Limit = Callable[[str, str | None], tuple[float | None, float | None] | None]
Grow = Callable[[str, str | None], float | None]


@dataclass
class TestRules:
    """What decides a week's tests besides their own table (#290 F9, F21): per sport the
    least weeks between two tests (``test_gap``), how many hard tests the week holds
    (``test_room``; None: no limit), the weekdays without strength (the method's
    ``stop_days_before_A``), and, filled in, the sports whose due test had to wait."""

    __test__ = False  # not a pytest class

    gaps: dict[str, int]
    room: int | None = None
    no_strength: frozenset[int] = frozenset()
    waited: tuple[str, ...] = ()
    long_free: int | None = None  # the days before a long ride or run without a test
    strength: dict[str, Any] | None = None  # the season method's [strength] (#737)
    # #735: the most tests of any kind the week holds (``[tests] per_recovery_week`` in a
    # recovery week) and the sports whose retest is due (``[tests] retest_weeks``).
    cap: int | None = None
    retest: frozenset[str] = frozenset()


def _sessions(
    start: date,
    phase: str,
    kind: str,
    minutes: dict[str, float],
    current: dict[str, Any],
    method: Any = None,
    pattern: dict[str, Any] | None = None,
    counted: dict[str, float] | None = None,
    no_tests: set[str] | frozenset[str] = frozenset(),
    specs: list[Any] | None = None,
    limit: Limit | None = None,
    info: dict[str, Any] | None = None,
    grow: Grow | None = None,
    avoid: set[int] | frozenset[int] = frozenset(),
    room: float = 0.0,
    fill: bool = False,
    ladder: tuple[int, dict[str, Any]] = (0, {}),
    no_strength: frozenset[int] = frozenset(),
    long_free: int | None = None,
) -> list[dict[str, Any]]:
    """The week's sessions. Sessions of a fixed length (intervals, tests, strength, the
    brick, a swim without a share) count against the week's hours; the endurance sessions
    share what is left, so the week stays within its hours (#34). When even that does not
    fit, strength and then test sessions are left out. ``method``: the workout method the
    templates read (#142).
    ``counted``: per sport the minutes of fixed moments that count toward the week's hours
    (#249); the endurance sessions of that sport share what is left after them.
    ``no_tests``: sports with a recent test, so no test this week (#251). ``specs``: the
    week's (day, sport, template, share, role) from a training method (``_method_specs``,
    #253). ``limit``: per sport and role the KB's (min, max) minutes of one session (#268):
    a session above its maximum gives the rest to the sport's other shared sessions, and what
    none can take leaves the week below its hours (``info["below"]``, minutes per sport); a
    role without a rule is named in ``info["missing"]``. A test never shares its day with
    another session of its sport (#268). ``grow``: per sport and role the minutes a session
    has at least this week (the KB's ``grow`` of its limits, #285): it takes them from the
    sport's other shared sessions (not below their minimum) and from hours the week has
    left, and a fixed moment that counts toward the hours shortens those others first. Its
    ``most`` (``LongSessions``, #290 F20) is the most such a session may have this week:
    one step more than in the load week before. ``avoid``: weekdays a test does not go on
    (``_test_days``, #290 F10). ``room``: the minutes the week may go above its hours before
    it reaches the athlete's maximum (#810): strength is reserved first and only left out
    when the week's required parts and it do not fit within that maximum (a test goes as
    before), and the shared sessions keep their minimum within it; the week's hours then
    follow its sessions (``_raise_to_minima``). ``fill``: a week without a race, whose
    shared sessions take the hours the pattern's shares or a session at its maximum leave
    over (``_top_up``, #810).
    ``ladder``: the load weeks left in the phase, this one included (0: no progression), and
    the season method's ``[progression]``, for the key sessions (#789). ``no_strength``: as
    in ``_legacy_specs``."""
    counted = counted or {}
    from vibesynergy.query import workout_library

    key = kind if kind in ("recovery", "taper", "race") else phase
    tests = {template for _, template in TESTS.values()}
    if specs is not None:
        tests |= {spec[2] for spec in specs if spec[1].endswith(":test")}
        specs = [
            (
                day,
                sport.split(":")[0],
                template,
                minutes.get(sport.split(":")[0], 0) * share
                if share is not None and workout_library.sizable(template, method)
                else None,
                "test" if sport.endswith(":test") else (rest[0] if rest else None),
            )
            for day, sport, template, share, *rest in specs
        ]
    if specs is None:
        specs = _legacy_specs(
            key, phase, kind, minutes, current, method, pattern, no_tests, no_strength
        )
    if isinstance(grow, _WeekLong):
        specs = [grow.scaled(spec) for spec in specs]
    specs = _test_days(specs, current, avoid, partial(_no_test, start, method), long_free)
    if info is not None:
        info["specs"] = specs

    def render(
        day: int, sport: str, template: str, params: dict[str, Any], role: str | None = None
    ) -> dict[str, Any]:
        weeks_left, rules = ladder
        step = (rules.get(template), weeks_left) if weeks_left and role in KEY_ROLES else None
        return _render(start, day, sport, template, params, method, step)

    def rendered(spec: Spec, params: dict[str, Any]) -> dict[str, Any]:
        return {**render(spec[0], spec[1], spec[2], params, spec[4]), "role": spec[4]}

    budget = sum(minutes.values())

    def sized_own(spec: Spec) -> dict[str, Any]:
        """A brick run grows with the phase (#732): the KB's ``grow`` of ``[limits.run.brick]``
        gives its minutes; a brick without such a rule keeps the template's own length."""
        if spec[4] != "brick" or grow is None or not workout_library.sizable(spec[2], method):
            return {}
        wanted = grow(spec[1], "brick")
        return {"minutes": wanted} if wanted else {}

    covers = plan_week_hours.covers_of(current)

    def takes_hours(row: dict[str, Any]) -> bool:
        return covers == plan_week_hours.COVERS_ALL or plan_week_hours.counts(row, (), covers)

    def spent(rows: list[dict[str, Any]]) -> float:
        """The minutes of these sessions that use up the week's hours: with the hours for the
        endurance sports only, strength and the like are extra and use up none."""
        return sum(r["minutes"] for r in rows if takes_hours(r))

    fixed_rows = [(spec, rendered(spec, sized_own(spec))) for spec in specs if spec[3] is None]
    shared_specs = [spec for spec in specs if spec[3] is not None]
    bounds = [limit(spec[1], spec[4]) if limit else None for spec in shared_specs]
    # A key session keeps its own length (#290 F4): it never takes the minutes other
    # sessions have above their maximum, and without a maximum of its own in the KB it is
    # never longer than the longest session of its sport that week.
    held = {i for i, spec in enumerate(shared_specs) if spec[4] in KEY_ROLES}
    caps = list(bounds)
    top = getattr(limit, "top", None)
    for i in held:
        own = bounds[i]
        if top is not None and (own is None or own[1] is None):
            caps[i] = (own[0] if own is not None else None, top(shared_specs[i][1]))
    # A growing session is at most one step longer than in the load week before (#290 F20).
    most = getattr(grow, "most", None)
    steps = [most(spec[1], spec[4]) if most is not None else None for spec in shared_specs]
    floors = [
        int(b[0]) if b is not None and b[0] is not None else 20 for b in bounds
    ]  # the shortest each endurance session can be, the KB's minimum when it has one
    floor = sum(
        render(spec[0], spec[1], spec[2], {"minutes": low})["minutes"]
        for spec, low in zip(shared_specs, floors, strict=True)
    )

    def strength_row(spec: Spec) -> bool:
        return "strength" in spec[2] or spec[1] == "strength"

    def over(extra: str) -> bool:
        """Whether the week cannot hold its sessions with this extra: strength is reserved up
        to the athlete's maximum (#810); a test goes when the week without its strength
        cannot hold it within its hours, as before."""
        if spent([r for _, r in fixed_rows]) + floor > budget + room:
            return True
        rest = [r for spec, r in fixed_rows if not strength_row(spec)]
        return extra == "test" and spent(rest) + floor > budget

    # Too few hours for every extra: leave out strength, then tests, last first.
    for extra in ("strength", "test"):
        while over(extra):
            drop = [
                i
                for i, (spec, row) in enumerate(fixed_rows)
                # A session outside the hours frees none when it goes, so it stays.
                if (extra == "strength" and strength_row(spec) and takes_hours(row))
                or (extra == "test" and ("test" in spec[2] or spec[2] in tests))
            ]
            if not drop:
                break
            fixed_rows.pop(drop[-1])
            if extra == "strength" and info is not None:
                # Named with its reason (#810): the week holds no more, even at the maximum.
                info["strength_dropped"] = info.get("strength_dropped", 0) + 1
    out = [row for _, row in fixed_rows]
    left = max(budget - spent(out), 0)
    if room:
        # Reserved strength does not squeeze the shared sessions below their minimum, nor a
        # fixed moment that counts out of the week (#810): within the room they keep it.
        least_left = floor + sum(counted.values())
        left = max(left, min(least_left, budget + room - spent(out)))
    wanted = sum(spec[3] or 0 for spec in shared_specs)
    factor = min(1.0, left / wanted) if wanted else 1.0
    least = _grow_targets(shared_specs, floors, minutes, out, counted, grow)
    if any(cap is not None for cap in steps):
        asked = [(w or 0) * factor for *_, w, _ in shared_specs]
        first, _ = _capped(
            shared_specs, _grown(shared_specs, asked, least, floors, left - sum(asked)), caps, held
        )
        caps = _stepped(shared_specs, caps, steps, first, least, counted)
    shared_rows: list[dict[str, Any]] = []
    below: dict[str, float] = {}
    for _ in range(4):  # rendered lengths differ a little from the asked minutes
        asked = [(w or 0) * factor for *_, w, _ in shared_specs]
        target, below = _capped(
            shared_specs,
            _grown(shared_specs, asked, least, floors, left - sum(asked)),
            caps,
            held,
        )
        shared_rows = [
            rendered(spec, {"minutes": max(low, int(round(m / 5) * 5))})
            for spec, m, low in zip(shared_specs, target, floors, strict=True)
        ]
        got = sum(r["minutes"] for r in shared_rows)
        if got <= left + 5 or factor <= 0.05:
            break
        factor *= left / got
    for i in held:
        # The set of the load week before, when only the rounding of the week made it smaller:
        # within the same five minutes above its hours that the week may have anyway.
        spec, row, cap = shared_specs[i], shared_rows[i], caps[i]
        params = None
        if isinstance(grow, _WeekLong):
            params = grow.kept(spec[1], spec[4], spec[2])
        if params is None or params == row["params"]:
            continue
        was = {**_render(start, spec[0], spec[1], spec[2], params, method), "role": spec[4]}
        high = cap[1] if cap is not None else None
        more = was["minutes"] - row["minutes"]
        total = sum(r["minutes"] for r in shared_rows) + more
        if 0 < more <= 5 and total <= left + 5 and (high is None or was["minutes"] <= high):
            shared_rows[i] = was
    if fill:
        # Also when the set sessions scaled the shares down (#810): a session at its maximum
        # or its step leaves minutes over that another shared session can still take.
        over_fixed = {
            sport: minutes.get(sport, 0) - spent([r for r in out if r["sport"] == sport])
            for sport in {spec[1] for spec in shared_specs}
        }
        free = left - sum(r["minutes"] for r in shared_rows)
        for i, extra in _top_up(shared_specs, shared_rows, caps, held, over_fixed, free):
            row = rendered(shared_specs[i], {"minutes": shared_rows[i]["minutes"] + extra})
            shared_rows[i] = row
    if info is not None:
        # What the sessions could not take at all (their own lengths, the KB's maximum, the
        # long session's step): the week's hours follow its sessions down (#810). Minutes a
        # shared session could still take below its maximum do not count.
        free = sum(
            math.inf if cap is None or cap[1] is None else max(cap[1] - row["minutes"], 0.0)
            for i, (row, cap) in enumerate(zip(shared_rows, caps, strict=True))
            if i not in held
        )
        unspent = max(left - sum(r["minutes"] for r in shared_rows) - free, 0.0)
        info["unspent"] = info.get("unspent", 0.0) + unspent
        for sport, m in below.items():
            info.setdefault("below", {})[sport] = info.get("below", {}).get(sport, 0) + m
        if limit is not None:
            for spec, bound in zip(shared_specs, bounds, strict=True):
                if bound is None:
                    info.setdefault("missing", set()).add(f"limits.{spec[1]}.{spec[4]}")
    out += _counted_out(shared_rows, counted, render, [t is not None for t in least])
    return sorted(out, key=lambda s: (s["date"], s["sport"]))


def _top_up(
    specs: list[Spec],
    rows: list[dict[str, Any]],
    caps: list[Any],
    held: set[int],
    over_fixed: dict[str, float],
    free: float,
) -> list[tuple[int, int]]:
    """(row, extra minutes) that take a week up to its hours when the pattern's shares add up
    to less (#810): the shared sessions that are no key, long or brick session, in
    proportion, each up to the KB's maximum, in whole fives. First each sport within what it
    has after its sessions of a set length (``over_fixed``), then what the week's ``free``
    minutes still leave goes to any sport with room."""
    minutes = [r["minutes"] for r in rows]

    def space(i: int) -> float:
        high = caps[i][1] if caps[i] is not None else None
        return math.inf if high is None else high - minutes[i]

    def share(mine: list[int], spare: float) -> float:
        used = 0
        while spare - used >= 5:
            # What a session at its maximum cannot take goes to the ones that still can.
            taking = [i for i in mine if space(i) >= 5 and minutes[i] > 0]
            total = sum(minutes[i] for i in taking)
            left = spare - used
            given = {i: int(min(left * minutes[i] / total, space(i)) // 5) * 5 for i in taking}
            if not sum(given.values()):
                if not taking:
                    break
                # Less than five minutes each: the longest one takes what is left.
                given = {max(taking, key=lambda i: minutes[i]): 5}
            for i, extra in given.items():
                minutes[i] += extra
                used += extra
        return used

    open_rows = [
        i for i, spec in enumerate(specs) if i not in held and spec[4] not in ("long", "brick")
    ]
    for sport in sorted(over_fixed):
        has = sum(m for m, spec in zip(minutes, specs, strict=True) if spec[1] == sport)
        mine = [i for i in open_rows if specs[i][1] == sport]
        free -= share(mine, min(over_fixed[sport] - has, free))
    share(open_rows, free)
    return [
        (i, m - row["minutes"])
        for i, (m, row) in enumerate(zip(minutes, rows, strict=True))
        if m > row["minutes"]
    ]


def _stepped(
    specs: list[Spec],
    caps: list[Any],
    steps: list[float | None],
    target: list[float],
    least: list[float | None],
    counted: dict[str, float],
) -> list[Any]:
    """The caps with the step of the growing sessions (#290 F20): ``steps`` holds per
    session the most minutes it may really get this week. A fixed moment that counts
    (``_counted_out``) shortens a session after the caps, so its cap here is that much
    higher: the step is counted in the minutes the session ends up with."""
    out = list(caps)
    for i, (spec, cap) in enumerate(zip(specs, steps, strict=True)):
        if cap is None:
            continue
        extra = counted.get(spec[1], 0.0)
        if extra and least[i] is None:
            mine = [j for j, other in enumerate(specs) if other[1] == spec[1]]
            free = sum(target[j] for j in mine if least[j] is None)
            keep = max(free - extra, 0.0) / free if free else 0.0
            if keep <= 0.05:
                continue  # the moment takes the session's place
            cap = cap / keep
        low, high = out[i] or (None, None)
        out[i] = (low, cap if high is None else min(high, cap))
    return out


def _grow_targets(
    specs: list[Spec],
    floors: list[int],
    minutes: dict[str, float],
    fixed: list[dict[str, Any]],
    counted: dict[str, float],
    grow: Grow | None,
) -> list[float | None]:
    """Per shared session the minutes it has at least this week (#285), or None: the KB's
    ``grow`` target, within what its sport has this week after its sessions of a set length,
    the fixed moments that count and the minimum of its other shared sessions."""
    out: list[float | None] = []
    for i, spec in enumerate(specs):
        target = grow(spec[1], spec[4]) if grow is not None else None
        if target is None:
            out.append(None)
            continue
        sport = spec[1]
        room = (
            minutes.get(sport, 0)
            - sum(r["minutes"] for r in fixed if r["sport"] == sport)
            - counted.get(sport, 0)
            - sum(floors[j] for j, other in enumerate(specs) if j != i and other[1] == sport)
        )
        out.append(max(min(target, room), 0.0))
    return out


def _grown(
    specs: list[Spec],
    asked: list[float],
    least: list[float | None],
    floors: list[int],
    slack: float,
) -> list[float]:
    """The asked minutes with each growing session at its least (#285): what it lacks comes
    from the sport's other shared sessions in proportion to what they have above their
    minimum, then from the minutes the week has left (``slack``)."""
    out = list(asked)
    slack = max(slack, 0.0)
    for i, low in enumerate(least):
        if low is None or out[i] >= low:
            continue
        need = low - out[i]
        donors = [
            j
            for j, spec in enumerate(specs)
            if j != i and spec[1] == specs[i][1] and least[j] is None
        ]
        spare = {j: max(out[j] - floors[j], 0.0) for j in donors}
        total = sum(spare.values())
        give = min(need, total)
        for j in donors:
            out[j] -= give * spare[j] / total if total else 0.0
        extra = min(need - give, slack)
        slack -= extra
        out[i] += give + extra
    return out


def _capped(
    specs: list[Spec],
    wanted: list[float],
    bounds: list[Any],
    held: set[int] | frozenset[int] = frozenset(),
) -> tuple[list[float], dict[str, float]]:
    """The minutes per shared session with the KB's maximum per session (#268): what a
    session has above its maximum goes to the sport's other shared sessions below theirs (in
    proportion); what none can take is returned per sport (the week stays below its hours).
    ``held``: the sessions that never take minutes from another one (#290 F4: a key session
    keeps its own length)."""
    out = list(wanted)
    below: dict[str, float] = {}
    for sport in sorted({spec[1] for spec in specs}):
        mine = [i for i, spec in enumerate(specs) if spec[1] == sport]
        capped: set[int] = set()
        for _ in range(len(mine) + 1):
            surplus = 0.0
            for i in mine:
                high = bounds[i][1] if bounds[i] is not None else None
                if high is not None and out[i] > high:
                    surplus += out[i] - high
                    out[i] = float(high)
                    capped.add(i)
            if surplus <= 0:
                break
            room = [i for i in mine if i not in capped and i not in held]
            if not room:
                below[sport] = below.get(sport, 0.0) + surplus
                break
            total = sum(out[i] for i in room)
            for i in room:
                out[i] += surplus * (out[i] / total if total else 1 / len(room))
    return out, below


def _no_test(start: date, method: Any, template: str) -> set[int]:
    """The weekdays of the week of ``start`` a test cannot be done (#256): an FTP test for
    want of what measures power, a swim test for want of a pool. With no pool at all, not only
    for a period, the swim tests keep their place among the swims left out, so they are there
    when the pool is."""
    from vibesynergy.query import workout_library, workout_method

    if method is None or (found := workout_library.template(template, method)) is None:
        return set()
    if found.sport == "swim":
        if equipment.lacks_pool(method):
            return set()
        kit = workout_method.pool_kit(method)
    elif workout_library.measures_power(template, method):
        kit = workout_method.ride_kit(method)
    else:
        return set()
    return {
        i for i in range(7) if equipment.missing(kit, method.equipment, start + timedelta(days=i))
    }


def _test_days(
    specs: list[Spec],
    current: dict[str, Any],
    avoid: set[int] | frozenset[int] = frozenset(),
    no_test: Callable[[str], set[int]] = lambda _template: set(),
    long_free: int | None = None,
) -> list[Spec]:
    """A test on a day without another session of its sport (#268), without a long session
    of any sport (#290 F17), after a day without a key session (an easy day, #290 F10) and
    not on ``avoid`` (the easy days around a race, the day before one, a day not available).
    The nearest such day that is not a rest day, later on a tie (a test closes its week);
    when there is none the conditions give way from the last (easy day before, long
    session, ``avoid``); it stays when no day is free of its sport. A test is never moved
    to a day it cannot be done (``no_test`` of its template, #256). ``long_free`` (a load
    week, ``[tests] long_free_days``): first a day that is not right before a long ride or
    run, not hard already and not the week's only light day. When every such day follows a
    hard one, the easy day before the test goes first: the thresholds rest on the test."""
    rest = set(rest_days(current))
    out = list(specs)
    for i, (day, sport, template, share, role) in enumerate(out):
        if role != "test":
            continue
        others = [spec for j, spec in enumerate(out) if j != i]
        taken = {d for d, s, *_r in others if s == sport}
        longs = {d for d, _s, _t, _w, r in others if r in ("long", "brick")}
        hard = {d for d, _s, _t, _w, r in others if r in KEY_ROLES or r == "test"}
        after_hard = {d + 1 for d in hard}
        tiers = [avoid | longs | after_hard, avoid | longs, set(avoid), set()]
        if long_free is not None:
            fresh = avoid | longs | after_hard | hard | _only_light_day(others)
            tiers = [fresh | _near_long(others, long_free), fresh, *tiers]
        for banned in tiers:
            free = [d for d in range(7) if d not in taken | rest | banned | no_test(template)]
            if free:
                if day not in free:
                    best = min(free, key=lambda d: (abs(d - day), -d))
                    out[i] = (best, sport, template, share, role)
                break
    return out


# The builder asks for minutes in steps of five: a session sized by a count (#285) may be
# half a step longer than asked.
_HALF_STEP = 2.5


def _render(
    start: date,
    day: int,
    sport: str,
    template: str,
    params: dict[str, Any],
    method: Any,
    step: tuple[Any, int] | None = None,
) -> dict[str, Any]:
    """One session of the week from a template; ``step``: a key session's progression rule
    and the load weeks left in its phase (``workout_library.progressed``)."""
    from vibesynergy.query import workout_library

    params = dict(params)
    if template == "swim_technique":  # the drill focus of that week (swim_drills)
        params["week"] = (start + timedelta(days=day)).isocalendar()[1]
    sized_by_week = "minutes" in params
    if sized_by_week:
        # A template without minutes is sized by the parameter its method names (#285).
        params = workout_library.sized(
            template, params.pop("minutes"), method, over=_HALF_STEP, **params
        )
    if step is not None:
        rule, weeks_left = step
        params = workout_library.progressed(
            template,
            {**workout_library.defaults(template, method), **params},
            rule,
            weeks_left,
            method,
            sized_by_week=sized_by_week,
        )
    lang = method.lang if method else "nl"
    done = workout_library.render(template, lang, method, on=start + timedelta(days=day), **params)
    return {
        "date": (start + timedelta(days=day)).isoformat(),
        "sport": sport,
        "template": template,
        "name": done["name"],
        "minutes": round(done["seconds"] / 60),
        # The session's text; its notes start with the gear line when it uses gear (#112).
        "description": done["text"],
        # What built it, for the season layer's template stamp (#142, #229).
        "params": done["params"],
        "load": done["load"],
        "easier": done["easier"],
        **({"pool_m": done["pool_m"]} if done.get("pool_m") else {}),  # a swim's pool (#256)
    }


def _test_due(
    test: dict[str, Any],
    week: dict[str, Any],
    last: int | None,
    index: int,
    gap: int = 0,
    retest: bool = False,
) -> bool:
    """Whether a method's test falls in this week (``[tests.<sport>]``, #253): every
    recovery week (``recovery``, ``after_recovery``), the last load week of a phase
    (``phase_end``), or a load week once every ``every_weeks`` weeks (``fixed``); only in
    the phases the test names (``phases``: the method's own phase ids or standard phases,
    #290 F18), and at least ``gap`` weeks after the sport's last test (``test_gap``, #290
    F21; ``last``: its week index, negative for a real test before the season). ``retest``
    (#735): the sport's retest is due, whatever ``when`` says."""
    phases = test.get("phases")
    if (
        isinstance(phases, list)
        and phases
        and not {week.get("method_phase"), week.get("phase")} & {str(p) for p in phases}
    ):
        return False
    if retest:
        # A retest (#735) falls in any load or recovery week of the test's phases.
        return week["kind"] in ("load", "recovery") and (last is None or index - last >= gap)
    when = test.get("when") or "recovery"
    if when in ("recovery", "after_recovery"):
        due = week["kind"] == "recovery"
    elif week["kind"] != "load":
        return False
    elif when == "phase_end":
        due = bool(week.get("phase_end"))
    else:
        every = test.get("every_weeks") or [4]
        gap = max(gap, int(every[0]) if isinstance(every, list) and every else 4)
        due = True
    return due and (last is None or index - last >= gap)


_PERCENT_TARGETS = ("pct_ftp", "pct_lthr", "pct_pace")


def test_rules_kb(kb: dict[str, Any]) -> dict[str, int | None]:
    """The season method's ``[tests]`` (#735): ``race_buffer_days`` (no test this many days
    before or after a race), ``per_recovery_week`` (the most tests in a recovery week),
    ``retest_weeks`` and ``retest_late_weeks`` (a sport whose key sessions are in % of its
    threshold is retested after that many weeks; the audit allows the late ones) and
    ``long_free_days`` (in a load week no test this many days before a long ride or run). A
    rule the KB lacks is None."""
    from vibesynergy.query import season_method

    out: dict[str, int | None] = {}
    for key in (
        "race_buffer_days",
        "per_recovery_week",
        "retest_weeks",
        "retest_late_weeks",
        "long_free_days",
    ):
        value = season_method.number(kb, "tests", key)
        out[key] = int(value) if value is not None else None
    return out


def percent_key_sports(sessions: list[dict[str, Any]]) -> set[str]:
    """The sports whose key sessions in ``sessions`` have steps in % of a threshold (FTP,
    LTHR, threshold pace): what a retest keeps true (#735)."""
    from vibesynergy.query import workout_model

    found: set[str] = set()
    for s in sessions:
        sport = _family(s)
        if sport is None or sport in found or s.get("role") not in KEY_ROLES or s.get("eased_for"):
            continue
        steps = workout_model.parse_intervals(s.get("description") or "").steps
        stack = list(steps)
        while stack:
            step = stack.pop()
            if step.get("kind") == "repeat":
                stack.extend(step.get("steps") or [])
            elif (step.get("target") or {}).get("type") in _PERCENT_TARGETS:
                found.add(sport)
                break
    return found


def test_gap(kb: dict[str, Any], test: dict[str, Any] | None) -> tuple[int, bool]:
    """(weeks, rule missing): the least weeks between two tests of one sport (#290 F21). A
    test gives a new threshold, and the season method's ``[recent] test_fresh_weeks`` says
    how long a new threshold holds before the builder plans the next test; within the
    method's own ``every_weeks`` [min, max] of that test (its min when the method tests more
    often, its max when less). Without ``test_fresh_weeks`` the method's min alone, and the
    rule is missing."""
    from vibesynergy.query import season_method

    every = (test or {}).get("every_weeks")
    bounds = (
        [int(x) for x in every if isinstance(x, (int, float)) and not isinstance(x, bool)]
        if isinstance(every, list)
        else []
    )
    fresh = season_method.number(kb, "recent", "test_fresh_weeks")
    if fresh is None:
        return (bounds[0] if bounds else 0), True
    gap = int(fresh)
    if bounds:
        gap = min(max(gap, bounds[0]), bounds[-1])
    return gap, False


def test_room(plan: Any, week: dict[str, Any], races: int) -> tuple[int | None, bool]:
    """(room, rule missing): how many hard tests the week holds (#290 F9). With the method's
    ``hard_days.race_counts`` a test and a B or C race are hard days within the week's
    ``hard_days.per_week``; ``races``: the races of the week. A recovery week holds at most
    ``hard_days.recovery_tests`` tests when the method has it (its only hard sessions then);
    without it a recovery week that allows no hard day holds no test, and the rule is
    missing. None: no limit (``race_counts`` off, or no hard-day rule)."""
    if plan is None:
        return None, False
    rules = plan.data.get("hard_days") or {}
    if not isinstance(rules, dict) or not rules.get("race_counts"):
        return None, False
    limit = plan.per_week(week["method_phase"], week["phase"], week["kind"], week.get("week_kind"))
    if limit is None:
        return None, False
    missing = False
    if week["kind"] == "recovery":
        extra = rules.get("recovery_tests")
        if isinstance(extra, (int, float)) and not isinstance(extra, bool):
            limit = max(limit, int(extra))
        elif limit <= 0:
            missing = True
    return max(limit - races, 0), missing


def pattern_rows(
    plan: Any, sport: str, week: dict[str, Any]
) -> list[tuple[int, str, float | None]] | None:
    """The method's rows of a week for a sport (its pattern for a race, taper or recovery
    week, the cycle week kind, its own phase, the standard phase; first match). A recovery
    week has no long session when the load weeks of its phase have none (#290: reverse
    periodisation had its long ride only in the recovery weeks of the intensity block): that
    row is an easy session of the same share."""
    phase_id, std, kind = week["method_phase"], week["phase"], week["kind"]
    week_kind = week.get("week_kind")
    keys = [k for k in (kind if kind != "load" else None, week_kind, phase_id, std) if k]
    rows = plan.pattern(sport, keys)
    if rows is None or kind != "recovery" or phase_id == "recovery":
        return rows
    load = plan.pattern(sport, [k for k in (phase_id, std) if k])
    if load is None or any(role == "long" for _, role, _ in load):
        return rows
    return [(day, "easy" if role == "long" else role, share) for day, role, share in rows]


def _continuous_swim(
    open_water: dict[str, Any] | None,
    current: dict[str, Any],
    kind: str,
    phase: str,
    method: Any,
) -> str | None:
    """The continuous-swim template of a load week in build or peak before an open-water
    race (#782): the season method's ``[open_water.pattern.swim]`` row of that phase whose
    template is built as ``swim_continuous``. None when the race has no open-water swim."""
    if not open_water or kind != "load" or phase not in ("build", "peak"):
        return None
    if current.get("distance") not in (open_water["applies"].get(current.get("sport")) or ()):
        return None
    for _day, template, _share in open_water["swim"].get(phase) or ():
        if method.values(template).get("structure") == "swim_continuous":
            return template
    return None


def _swap_continuous(specs: list[Spec], sport: str, template: str, method: Any) -> list[Spec]:
    """The swim's long session becomes the continuous swim (#782): the row of the swim's
    ``long`` role, else its largest row that is not a key session, as the CSS method has
    none. The row keeps its day, share and role, so the KB's long-session limits and growth
    still size it."""
    mine = [(i, row) for i, row in enumerate(specs) if row[1] == sport]
    if any(row[2] == template for _i, row in mine):
        return specs
    longs = [(i, row) for i, row in mine if row[4] == "long"]
    pool = longs or [(i, row) for i, row in mine if row[4] not in KEY_ROLES and row[3]]
    if not pool:
        return specs
    index, row = max(pool, key=lambda item: item[1][3] or 0)
    out = list(specs)
    out[index] = (row[0], row[1], template, row[3], row[4])
    return out


def _near_long(specs: list[Spec], days: int | None) -> set[int]:
    """The weekdays of a long ride or run and the ``days`` before each (``[tests]
    long_free_days``): a test there leaves tired legs for the long session, or takes its
    place. Empty without the rule."""
    if days is None:
        return set()
    longs = [d for d, sport, _t, _share, role in specs if role == "long" and sport != "swim"]
    return {d - k for d in longs for k in range(days + 1)}


def _only_light_day(specs: list[Spec]) -> set[int]:
    """The week's day without a ride or run, a test of them included, when there is just one:
    it gives the week its rest (``[rest] max_streak_days``)."""
    held = {d for d, sport, *_r in specs if sport.split(":")[0] in ("run", "ride")}
    light = set(range(7)) - held
    return light if len(light) == 1 else set()


def _test_day_rank(specs: list[Spec], day: int) -> int:
    """How well a load week's day takes a test, best first: an ordinary day; the week's only
    light day; a day that is hard already."""
    roles = [str(role) for d, _s, _t, _w, role in specs if d == day]
    if any(role == "test" or role.startswith("key") for role in roles):
        return 2
    return 1 if day in _only_light_day(specs) else 0


def _method_specs(
    week: dict[str, Any],
    minutes: dict[str, float],
    current: dict[str, Any],
    plan: Any,
    method: Any,
    fresh: set[str],
    tested: dict[str, int],
    index: int,
    tests: TestRules | None = None,
    open_water: dict[str, Any] | None = None,
) -> tuple[list[Spec], list[str]]:
    """The week's (day, sport, template, share) from the training method (#253): its
    pattern for this week (race, taper or recovery week, cycle week kind, phase), each role
    filled by the sport's method, the method's tests, bricks and strength. A test row's
    sport is ``<sport>:test``; every row has its role (#268). Also the rules it lacks
    (``pattern.ride``, ``template x``). ``tests`` (#290 F9, F21): per sport the weeks between
    two tests, how many hard tests the week holds (the longest waiting sport first; the
    tests that wait are in ``tests.waited``) and the weekdays without strength (the
    method's ``stop_days_before_A``). ``open_water``: the season method's ``[open_water]``
    (``_open_water_rule``); before such a race the swim's long session in build and peak is
    one continuous swim, whatever the training method's long swim is (#782)."""
    from vibesynergy.query import workout_library

    phase_id, std, kind = week["method_phase"], week["phase"], week["kind"]
    week_kind = week.get("week_kind")
    keys = [k for k in (kind if kind != "load" else None, week_kind, phase_id, std) if k]
    continuous = _continuous_swim(open_water, current, kind, std, method)
    specs: list[Spec] = []
    missing: list[str] = []
    due: list[tuple[str, dict[str, Any]]] = []

    def usable(template: str | None) -> bool:
        return (
            bool(template)
            and method.has(template)
            and (workout_library.template(template, method) is not None)
        )

    for sport in minutes:
        rows = pattern_rows(plan, sport, week)
        if rows is None:
            missing.append(f"pattern.{sport}.{keys[0]}")
            continue
        for day, role, share in rows:
            template = plan.template(sport, [week_kind, phase_id], std, role)
            if template is None or not usable(template):
                missing.append(f"template {template or role}")
                continue
            specs.append((day, sport, template, share, role))
        if sport == "swim" and continuous:
            specs[:] = _swap_continuous(specs, sport, continuous, method)
        test = plan.tests(sport)
        gap = tests.gaps.get(sport, 0) if tests is not None else 0
        if (
            current.get("tests")
            and plan.addon_mode("tests") != "excludes"
            and test is not None
            and sport not in fresh
            and _test_due(
                test,
                week,
                tested.get(sport),
                index,
                gap,
                tests is not None and sport in tests.retest,
            )
        ):
            if usable(test["template"]):
                due.append((sport, test))
            else:
                missing.append(f"template {test['template']}")
    # The week's hard days hold so many tests (#290 F9): the sport that waited longest first.
    room = tests.room if tests is not None else None
    cap = tests.cap if tests is not None else None
    order = list(minutes)
    waited: list[str] = []
    placed = 0
    for sport, test in sorted(due, key=lambda d: (tested.get(d[0], -(10**6)), order.index(d[0]))):
        if cap is not None and placed >= cap:
            waited.append(sport)  # one test (``per_recovery_week``) in a recovery week (#735)
            continue
        placed += 1
        hard = _template_load(test["template"], method) == "hard"
        if hard and room is not None:
            if room <= 0:
                waited.append(sport)
                placed -= 1
                continue
            room -= 1
        day = int(test.get("day", TESTS.get(sport, (1, ""))[0]))
        if kind == "load":
            # In a load week the test takes a day without a session of its sport.
            taken = {d for d, s, *_r in specs if s == sport}
            free = [d for d in [*range(day, 7), *range(day)] if d not in taken]
            # Not on the day of a long ride or run nor right before one, when there is another;
            # then rather an ordinary day than the week's only light day or a key day.
            close = _near_long(specs, tests.long_free if tests is not None else None)
            clear = [d for d in free if d not in close] if close else []
            clear.sort(key=lambda d: _test_day_rank(specs, d))
            day = next(iter(clear or free), day)
        specs.append((day, f"{sport}:test", test["template"], None, "test"))
    if tests is not None:
        tests.waited = tuple(waited)
    bricks = plan.bricks(current.get("sport"))
    brick_phases = (bricks or {}).get("phases") or ("build", "peak")
    if bricks is not None and kind == "load" and "run" in minutes and std in brick_phases:
        template = plan.template("run", [week_kind, phase_id], std, "brick")
        if usable(template):
            specs.append((int(bricks.get("day", 5)), "run", str(template), None, "brick"))
    if current.get("strength") and plan.addon_mode("strength") != "excludes" and kind == "load":
        stop = tests.no_strength if tests is not None else frozenset()
        rule = (tests.strength if tests is not None else None) or {}
        templates, days = plan.strength(phase_id, std, rule)
        # No strength in the method's last days before an A race (#290 F9); STR-1, STR-2:
        # the method's, the athlete's or the season method's placement (#737).
        specs += _strength_specs(
            [t for t in templates if usable(t)],
            specs,
            current,
            plan.strength_placement(),
            days,
            rule.get("place") or [],
            stop,
        )
    return specs, missing


def _sim_rule(kb: dict[str, Any]) -> dict[str, Any] | None:
    """The season method's ``[race_sim]``: ``long_share`` (the share of its length a long
    session keeps shortly after a race simulation) and ``within_days`` (how many days after
    it), or None (#290 F26)."""
    from vibesynergy.query import season_method

    share = season_method.number(kb, "race_sim", "long_share")
    within = season_method.number(kb, "race_sim", "within_days")
    if share is None or within is None:
        return None
    return {"long_share": float(share), "within_days": int(within)}


def _sim_test_days(kb: dict[str, Any], key: str = "test_free_days") -> int | None:
    """The season method's ``[race_sim] test_free_days``: how many days after a race
    simulation hold no test (#784), or None. ``key``: ``test_free_before`` for the days
    before one."""
    from vibesynergy.query import season_method

    days = season_method.number(kb, "race_sim", key)
    return None if days is None else int(days)


def _sim_calm(engine: Any, kb: dict[str, Any], start: date) -> set[date]:
    """The days without a test around the race simulations the plan already holds from
    ``start`` (``[race_sim] test_free_before`` and ``test_free_days``), the simulation's own
    day included. The builder knows them before it places a test, so the test goes to another
    day or a later week and is not lost."""
    from sqlalchemy import select

    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session

    before = _sim_test_days(kb, "test_free_before")
    after = _sim_test_days(kb)
    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None or (before is None and after is None):
        return set()
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.date, plan_session.c.slot, plan_session.c.status).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == "planned",
                plan_session.c.date >= start - timedelta(days=after or 0),
            )
        ).mappings()
        sims = _simulation_days([dict(r) for r in rows])
    return {d + timedelta(days=k) for d in sims for k in range(-(before or 0), (after or 0) + 1)}


def strength_stop(plan: Any, rule: dict[str, Any] | None) -> int | None:
    """The days before an A race without strength (STR-1): the method's
    (``[addons.strength] stop_days_before_A``, #290 F9), else the season method's (``rule``,
    ``_strength_rule``), or None."""
    addon = ((plan.data.get("addons") or {}).get("strength") or {}) if plan is not None else {}
    found = addon.get("stop_days_before_A") if isinstance(addon, dict) else None
    if isinstance(found, (int, float)) and not isinstance(found, bool):
        return int(found)
    return (rule or {}).get("stop")


def _template_load(template: str, method: Any) -> str | None:
    """The load (easy, moderate, hard) of a template as the workout method gives it."""
    from vibesynergy.query import workout_library

    return workout_library.render(template, "nl", method)["load"]


# Sessions that do not make a hard day of their own (#253): strength (unless the method
# counts it), mobility, core, tests and fixed moments.
_NOT_HARD = ("strength", "mobility", "core")


def _day_hard(s: dict[str, Any]) -> bool:
    """Whether a session makes its day a hard one (#761): a key or test session or a hard
    one, not light work (strength, mobility, core), not the athlete's own fixed moment and
    not one already eased or waiting for another day. The plan check ``day.one_hard`` reads
    the same."""
    return (
        s["sport"] not in _NOT_HARD
        and not s.get("fixed")
        and not s.get("eased_for")
        and not s.get("was")
        and (s.get("role") in (*KEY_ROLES, "test") or s.get("load") == "hard")
    )


def _fixed_hard(s: dict[str, Any]) -> bool:
    """The athlete's own fixed moment that is hard (a group session with intensity, #784): it
    makes its day a hard one, and stays where it is."""
    return bool(
        s.get("fixed")
        and s.get("load") == "hard"
        and s["sport"] not in _NOT_HARD
        and not s.get("was")
    )


def _slot_times(
    sessions: list[dict[str, Any]], week: dict[str, Any], plan: Any, monday: date
) -> list[dict[str, Any]]:
    """The time of day the method's pattern gives a session (``slot = "am"``, #805) as its
    ``time``; with ``[addons.doubles] mode = "includes"`` two sessions of one sport on one day
    that both have one are the method's double day (``double``): one hard day, not two."""
    phase_id, std, kind = week["method_phase"], week["phase"], week["kind"]
    wanted = (kind if kind != "load" else None, week.get("week_kind"), phase_id, std)
    keys = [k for k in wanted if k]
    found: dict[str, dict[tuple[int, str], str]] = {}
    out = []
    for s in sessions:
        if s.get("fixed") or s.get("block") or s.get("was") or not s.get("role"):
            out.append(s)
            continue
        times = found.get(s["sport"])
        if times is None:
            times = found[s["sport"]] = plan.times(s["sport"], keys)
        day = (date.fromisoformat(s["date"]) - monday).days
        when = times.get((day, s["role"]))
        out.append({**s, "time": when} if when else s)
    if not plan.double_core():
        return out
    pairs = Counter((s["date"], s["sport"]) for s in out if s.get("time") and not s.get("fixed"))
    return [
        {**s, "double": True}
        if s.get("time") and not s.get("fixed") and pairs[(s["date"], s["sport"])] > 1
        else s
        for s in out
    ]


def _same_double(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two sessions are the pair of one double day (#805)."""
    return bool(
        a.get("double") and b.get("double") and a["date"] == b["date"] and a["sport"] == b["sport"]
    )


def _one_hard_a_day(
    sessions: list[dict[str, Any]], method: Any, *, across: bool = True
) -> list[dict[str, Any]]:
    """One hard day's session a day (#761): the method counts hard days, so two hard sessions
    of any sport on one day (a hard swim next to a hard run) would be two days' load on one.
    Where a day holds more, the athlete's own hard moment stays, else the test, then a hard
    before a moderate session, then the key sessions in their order; each other one becomes
    its easier template or goes, with itself in ``was`` so ``_relocate`` tries another day
    first. Without ``across_sports`` the method counts per sport, so only a sport's own second
    one is moved."""
    by_day: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for s in sessions:
        if _day_hard(s) or _fixed_hard(s):
            by_day.setdefault((s["date"], "all" if across else s["sport"]), []).append(s)
    move: set[int] = set()
    for same in by_day.values():
        if len(same) < 2:
            continue
        if any(_fixed_hard(s) for s in same):
            # The athlete's own hard moment keeps its day: every other hard session goes.
            move |= {id(s) for s in same if not s.get("fixed") and not s.get("block_accept")}
            continue
        same.sort(
            key=lambda s: (
                bool(s.get("block")),
                s.get("role") != "test",
                s.get("load") != "hard",
                _ROLE_ORDER.get(s.get("role") or "", 9),
            )
        )
        # The method's own double day (#805) stays whole: its pair is one hard day.
        mates = [s for s in same[1:] if s.get("double") and _same_double(s, same[0])]
        move |= {
            id(s)
            for s in same[1:]
            # A race block whose risk the athlete accepted keeps its session (#254).
            if not s.get("block_accept") and not any(s is m for m in mates)
        }
    out = []
    for s in sessions:
        if id(s) in move:
            eased = _ease(s, method)
            if s.get("block"):
                if eased is None:
                    continue
                s = {**eased, "eased_for": "hard_days"}
            else:
                s = _displaced(s, eased, "hard_days")
        out.append(s)
    return out


def _hard_days(
    sessions: list[dict[str, Any]],
    week: dict[str, Any],
    plan: Any,
    method: Any,
    tests: set[str],
    races: set[date] | frozenset[date] = frozenset(),
) -> list[dict[str, Any]]:
    """At most the method's hard days this week, at least ``min_gap_h`` apart (#253): a hard
    session on a day beyond that becomes its ``easier`` template, or goes. With the method's
    ``race_counts`` a B or C race (``races``: their days this week) takes its hard day
    first (#290 F9); a hard test and the athlete's own hard moment always do (#784); a hard
    session never stays on the day before a test (#290 F10)."""
    limit = plan.per_week(week["method_phase"], week["phase"], week["kind"], week.get("week_kind"))
    if limit is None:
        return sessions
    rules = plan.data.get("hard_days") or {}
    strength = bool(rules.get("strength_counts"))
    gap = 0 if week.get("week_kind") and limit > 2 else plan.min_gap_days
    reserved, before = _test_hard_days(sessions, races, bool(rules.get("race_counts")))
    # The athlete's own hard moments (a group session with intensity) take their hard day
    # first (#784).
    reserved |= {date.fromisoformat(s["date"]) for s in sessions if _fixed_hard(s)}

    def hard(s: dict[str, Any]) -> bool:
        return (
            s.get("load") == "hard"
            and not s.get("fixed")
            and (s["sport"] not in _NOT_HARD or (strength and s["sport"] == "strength"))
            and not _is_test(s, tests)
            and not s.get("was")  # already off its day (#268)
            # A race block whose risk the athlete accepted keeps its hard session (#254).
            and not s.get("block_accept")
        )

    # The season's own hard sessions first, then a race block's (#254): a block never
    # takes a hard day from the main sport's key sessions; its hard session is eased.
    groups: dict[str, list[tuple[bool, date]]] = {}
    for s in sessions:
        if hard(s):
            key = "all" if rules.get("across_sports", True) else s["sport"]
            groups.setdefault(key, []).append((bool(s.get("block")), date.fromisoformat(s["date"])))
    keep: set[tuple[str, date]] = set()
    for key, days in groups.items():
        kept: list[date] = sorted(reserved)
        for _, day in sorted(set(days)):
            if day in kept:
                keep.add((key, day))  # on a test or race day: no extra hard day
                continue
            if day in before:
                continue
            if len(kept) < limit and all(abs((day - k).days) >= gap for k in kept):
                kept.append(day)
        keep |= {(key, d) for d in kept}
    out = []
    for s in sessions:
        key = "all" if rules.get("across_sports", True) else s["sport"]
        if hard(s) and (key, date.fromisoformat(s["date"])) not in keep:
            eased = _ease(s, method)
            if not s.get("block"):
                # The season's own session: ``_relocate`` tries another day first (#268).
                out.append(_displaced(s, eased, "hard_days"))
                continue
            if eased is None:
                continue
            s = {**eased, "eased_for": "hard_days"}
        out.append(s)
    return out


def _test_hard_days(
    sessions: list[dict[str, Any]], races: set[date] | frozenset[date], counts: bool
) -> tuple[set[date], set[date]]:
    """(hard days the tests and races take, days before a test): a hard test is a hard day,
    with the method's gap to the others (#784), and with ``race_counts`` so is a B or C race
    (#290 F9); the day before any test stays free of hard sessions (#290 F10)."""
    tests = [s for s in sessions if s.get("role") == "test" and not s.get("was")]
    reserved = {date.fromisoformat(s["date"]) for s in tests if s.get("load") == "hard"}
    if counts:
        reserved |= set(races)
    before = {date.fromisoformat(s["date"]) - timedelta(days=1) for s in tests}
    return reserved, before - reserved


def _counted_out(
    rows: list[dict[str, Any]],
    counted: dict[str, float],
    render: Any,
    growing: list[bool] | None = None,
) -> list[dict[str, Any]]:
    """The endurance sessions of a sport made shorter by the minutes of the fixed moments
    that count toward its hours (#249); a session that no longer makes a whole workout is
    left out (the moment takes its place). ``growing``: per row whether the KB lets it grow
    this week (#285): the sport's other sessions give their minutes first."""
    from vibesynergy.query import workout_model

    growing = growing or [False] * len(rows)
    out = [r for r in rows if r["sport"] not in counted]
    for sport, extra in counted.items():
        mine = [(r, g) for r, g in zip(rows, growing, strict=True) if r["sport"] == sport]
        total = sum(r["minutes"] for r, _ in mine)
        if not mine or total <= 0:
            continue
        # Without a growing session every one gives its share; with one the others first.
        free = sum(r["minutes"] for r, g in mine if not g)
        held = total - free
        from_free = min(extra, free) if held else extra
        keep_by = {
            False: max(free - from_free, 0) / free if free else 0.0,
            True: max(held - (extra - from_free), 0) / held if held else 0.0,
        }
        for row, grows in mine:
            keep = keep_by[grows]
            wanted = int(round(row["minutes"] * keep / 5) * 5)
            if wanted < 20:
                continue
            day = (date.fromisoformat(row["date"]) - _monday(date.fromisoformat(row["date"]))).days
            done = render(day, sport, row["template"], {"minutes": wanted})
            if workout_model.parse_intervals(done["description"]).unparsed:
                continue
            out.append({**done, "role": row.get("role")})
        left = int(round((total - extra) / 5) * 5)
        if left < 20 or any(r["sport"] == sport for r in out):
            continue
        # Each share is too short for a workout: one session takes what is left, so the
        # week's hours do not lose it (#810).
        row = mine[0][0]
        day = (date.fromisoformat(row["date"]) - _monday(date.fromisoformat(row["date"]))).days
        done = render(day, sport, row["template"], {"minutes": left})
        fits = done["minutes"] <= left + plan_week_hours.ROUND_MIN
        if fits and not workout_model.parse_intervals(done["description"]).unparsed:
            out.append({**done, "role": row.get("role")})
    return out


def _current_weeks(engine: Any, start: date, end: date) -> dict[str, dict[str, Any]]:
    """The current plan's weeks by Monday: phase, kind and hours from the week targets."""
    from vibesynergy.query import plan_model

    try:
        found = plan_model.view(engine, start, end)
    except Exception:
        return {}
    out = {}
    for w in found.get("weeks") or []:
        seconds = sum(t.get("time_s") or 0 for t in w.get("targets") or [])
        out[w["monday"]] = {
            "phase": w.get("phase"),
            "kind": w.get("kind"),
            "hours": round(seconds / 3600, 2) if seconds else None,
        }
    return out


# The season (#229, phase 2) ---------------------------------------------------------
# One engine for building and revising: ``_season`` computes the whole season up to the A
# race (and up to the last race when that is later), with the B and C races and events in
# it; ``draft`` shows it, ``apply`` stores it as the season layer through a plan revision.
# The builder settings the athlete chose are hard input and never change here. Coaching
# values that are not settings come from the KB season method (``season_method``).
# TODO(#155): the weekly pattern (PATTERN, TESTS, STRENGTH, STRENGTH_DAYS) and the shares
# (SPLITS, RECOVERY_SHARE, TAPER_SHARES, RACE_SHARE, PEAK_SHARE, PEAK_WEEKS) are still in code.
# They move to the KB season method (``[builder]`` and ``[pattern]``), a KB change the athlete
# approves; until then a value the article has wins over the one here (``_kb_values``).
# Since #253 a training method from the KB (``plan_methods``, article ``method-<id>``) drives
# the season when it is complete: its phases (``_layout_phases``), shares (``_method_values``),
# races (``method_kb``), pattern in roles, tests, bricks and strength (``_method_specs``) and
# hard days (``_hard_days``). The code values above are only the builder of before: Friel
# without its article.


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _kb_values(kb: dict[str, Any]) -> dict[str, Any]:
    """The builder's shares and pattern, with what the KB season method has on top."""
    from vibesynergy.query import season_method

    out: dict[str, Any] = {
        "recovery_share": RECOVERY_SHARE,
        "taper_shares": TAPER_SHARES,
        "race_share": RACE_SHARE,
        "peak_share": PEAK_SHARE,
        "peak_weeks": PEAK_WEEKS,
        "pattern": PATTERN,
    }
    ramp = season_method.number(kb, "recent", "max_ramp")
    if ramp is not None:
        out["max_ramp"] = float(ramp)
    for key in ("recovery_share", "race_share", "peak_share", "peak_weeks"):
        found = season_method.number(kb, "builder", key)
        if found is not None:
            out[key] = int(found) if key == "peak_weeks" else found
    builder = kb.get("builder")
    shares = builder.get("taper_shares") if isinstance(builder, dict) else None
    if isinstance(shares, list) and shares and all(isinstance(x, (int, float)) for x in shares):
        out["taper_shares"] = tuple(float(x) for x in shares)
    pattern = kb.get("pattern")
    if isinstance(pattern, dict):
        merged = {sport: dict(rows) for sport, rows in PATTERN.items()}
        for sport, keys in pattern.items():
            if sport not in merged or not isinstance(keys, dict):
                continue
            for key, rows in keys.items():
                parsed = _pattern_rows(rows)
                if parsed is not None:
                    merged[sport][key] = parsed
        out["pattern"] = merged
    out["strength"] = _strength_rule(kb)
    out["pattern"] = {
        **out["pattern"],
        "_strength": out["strength"],  # the legacy week's rule
        "_open_water": _open_water_rule(kb),
    }
    return out


def _open_water_rule(kb: dict[str, Any]) -> dict[str, Any]:
    """The KB's ``[open_water]`` (#738): the race distances it applies to and the swim rows
    of the weeks before such a race; the builder's own rule without the article's."""
    found = kb.get("open_water")
    applies = dict(OPEN_WATER_APPLIES)
    rows = {key: list(value) for key, value in OPEN_WATER_PATTERN["swim"].items()}
    if isinstance(found, dict):
        given = found.get("applies")
        if isinstance(given, dict):
            applies = {
                str(sport): tuple(str(d) for d in distances)
                for sport, distances in given.items()
                if isinstance(distances, list)
            }
        swim = (found.get("pattern") or {}).get("swim")
        if isinstance(swim, dict):
            rows = {}
            for key, value in swim.items():
                parsed = _pattern_rows(value)
                if parsed is not None:
                    rows[key] = parsed
    return {"applies": applies, "swim": rows}


def _method_values(kb: dict[str, Any], plan: Any) -> dict[str, Any]:
    """The builder's shares with the season method's on top (#253): the recovery week's
    share from its rhythm, the taper, race-week and peak shares from its ``[races.A]``, and
    the peak's length from its fixed peak phase. The pattern is the method's (``_method_specs``)."""
    out = _kb_values(kb)
    share = plan.rhythm.get("recovery_share")
    if isinstance(share, (int, float)) and not isinstance(share, bool):
        out["recovery_share"] = float(share)
    race = plan.races().get("A") or {}
    shares = race.get("taper_shares")
    if isinstance(shares, list) and shares and all(isinstance(x, (int, float)) for x in shares):
        out["taper_shares"] = tuple(float(x) for x in shares)
    for key in ("race_share", "peak_share"):
        if isinstance(race.get(key), (int, float)) and not isinstance(race.get(key), bool):
            out[key] = float(race[key])
    peak = next((p for p in plan.phases if p["maps_to"] == "peak" and "fixed" in p), None)
    out["peak_weeks"] = int(peak["fixed"]) if peak else 0
    return out


def method_kb(kb: dict[str, Any], plan: Any) -> dict[str, Any]:
    """The season method's tables with the training method's ``[races.*]`` on top (#253):
    taper, recovery, the hours of a B or C race's week and the easy days around it."""
    races = dict(kb.get("races") or {}) if isinstance(kb.get("races"), dict) else {}
    for priority, rule in plan.races().items():
        if isinstance(rule, dict):
            found = races.get(priority)
            base: dict[str, Any] = found if isinstance(found, dict) else {}
            merged = {**base, **rule}
            if isinstance(merged.get("taper_weeks"), dict):  # A: {min, max, default}
                merged["taper_weeks"] = merged["taper_weeks"].get("default")
            races[priority] = merged
    return {**kb, "races": races}


def _pattern_rows(rows: Any) -> list[tuple[int, str, float | None]] | None:
    """``[[1, "run_easy", 0.3], [6, "run_long"]]`` from the KB: weekday, template, share."""
    from vibesynergy.query import workout_library, workout_method

    if not isinstance(rows, list):
        return None
    known = workout_method.load(None)
    out: list[tuple[int, str, float | None]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) not in (2, 3):
            return None
        day, template = row[0], row[1]
        share = row[2] if len(row) == 3 else None
        if isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6:
            return None
        if template not in workout_library.BY_ID and not known.values(template):
            return None  # neither a library template nor one the workout method defines
        if share is not None and (isinstance(share, bool) or not isinstance(share, (int, float))):
            return None
        out.append((day, template, float(share) if share is not None else None))
    return out


_SPORT_TYPE = {
    "run": "Run",
    "ride": "Ride",
    "swim": "Swim",
    "strength": "WeightTraining",
    "mobility": "Yoga",  # intervals.icu has no mobility type (#126)
    "core": "WeightTraining",  # core and stability (#250)
}


def _race_days(found: list[dict[str, Any]]) -> set[date]:
    return {r["date"] for r in found}


def _segments(
    goal: date,
    goal_name: str,
    upcoming: list[dict[str, Any]],
    start: date,
    current: dict,
    kb,
    begin: dict[str, Any] | None = None,
    plan: Any = None,
):
    """The season's weeks as (monday, phase, kind, hours) plus what the entry must name.

    A segment ends at an anchor: the goal race, each later A race and the last race. An A
    race's taper is the chosen ``taper_weeks``; a later B or C race that ends the season
    takes ``taper_weeks`` of its priority from the KB, and the weeks after an A race start
    with the KB's ``recovery_weeks``. A missing KB value is named, never filled in.
    ``begin`` (#251): where the athlete is, for the first segment (``recent_start``)."""
    from vibesynergy.query import season_method

    values = _kb_values(kb) if plan is None else _method_values(kb, plan)
    rhythm = current.get("rhythm") or "3:1"
    low = float(current.get("hours_min") or 6)
    high = float(current.get("hours_max") or 10)
    chosen_taper = int(current.get("taper_weeks") or 2)
    if plan is not None:
        # The method's rhythm and taper (#253): the athlete's choice when the method has it.
        rhythm = plan.rhythm_for(rhythm)
        limits = (plan.races().get("A") or {}).get("taper_weeks")
        if isinstance(limits, dict) and {"min", "max"} <= set(limits):
            chosen_taper = min(max(chosen_taper, int(limits["min"])), int(limits["max"]))
    last = max([goal] + [r["date"] for r in upcoming])
    anchors: dict[date, tuple[str, str]] = {goal: ("A", goal_name)}
    for r in upcoming:
        if r["date"] > goal and (r.get("priority") == "A" or r["date"] == last):
            anchors.setdefault(r["date"], (r.get("priority") or "C", r["title"]))
    weeks: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    seg_start = start
    previous: str | None = None
    for day in sorted(anchors):
        priority, name = anchors[day]
        n = (_monday(day) - seg_start).days // 7 + 1
        if n <= 0:
            continue
        recovery = 0
        first = begin if seg_start == start else None
        if first is not None:
            recovery = min(int(first["recovery_weeks"]), max(n - 1, 0))
        if previous == "A":
            found = season_method.number(kb, "races", "A", "recovery_weeks")
            if found is None:
                notes.append({"kind": "kb_rule_missing", "rule": "races.A.recovery_weeks"})
            recovery = min(int(found or 0), max(n - 1, 0))
        if priority == "A":
            taper = chosen_taper
        else:
            found = season_method.number(kb, "races", priority, "taper_weeks")
            if found is None:
                notes.append({"kind": "kb_rule_missing", "rule": f"races.{priority}.taper_weeks"})
            taper = int(found or 0)
        room = max(n - recovery - 1, 0)
        if priority == "A" and taper > room:
            # The chosen taper does not fit: the closest fit, the other settings kept.
            notes.append(
                {
                    "kind": "setting",
                    "setting": "taper_weeks",
                    "chosen": taper,
                    "used": room,
                    "race": name,
                    "date": day.isoformat(),
                }
            )
        if plan is None:
            phases = [("recovery", "recovery")] * recovery + _phases(
                n - recovery, taper, rhythm, values["peak_weeks"], first
            )
            own: list[tuple[str | None, str | None]] = [(None, None)] * len(phases)
        else:
            laid = _layout_phases(n - recovery, taper, rhythm, plan, first)
            phases = [("recovery", "recovery")] * recovery + [
                (plan.maps_to(pid), kind) for pid, kind, _ in laid
            ]
            own = [("recovery", None)] * recovery
            own += [(pid, wk) for pid, _, wk in laid]
        hours = [_round_quarter(low * values["recovery_share"])] * recovery + _hours(
            phases[recovery:], low, high, values, first
        )
        for i, ((phase, kind), total) in enumerate(zip(phases, hours, strict=True)):
            week = {
                "monday": seg_start + timedelta(days=7 * i),
                "phase": phase,
                "kind": kind,
                "hours": total,
                "line_hours": total,
                "race": (priority, name, day) if i == n - 1 else None,
            }
            if i == 0 and first is not None and first.get("after_race"):
                week["after_race"] = first["after_race"]  # a long race just before (#793)
            if plan is not None:
                pid, week_kind = own[i]
                share = (plan.week_kinds.get(week_kind or "") or {}).get("hours_share")
                if isinstance(share, (int, float)) and not isinstance(share, bool):
                    week["hours"] = _round_quarter(total * share)
                week["method_phase"], week["week_kind"] = pid or phase, week_kind
            weeks.append(week)
        seg_start = _monday(day) + timedelta(days=7)
        previous = priority
    notes += _after_race(weeks, upcoming, kb, values, plan, rhythm)
    return weeks, notes, values


def _restart_rhythm(
    weeks: list[dict[str, Any]],
    first: int,
    hours: float,
    values: dict[str, Any],
    plan: Any,
    rhythm: str,
) -> None:
    """The rhythm counts from the recovery week before ``weeks[first]`` (#730, #679 P03): the
    load and recovery weeks after it, in the phases the method's rhythm covers, are laid
    again with a recovery week after each ``cycle - 1`` load weeks, a load week at the hours
    of the last load week and a recovery week at ``recovery_share`` of them. A method with
    week kinds of its own per cycle (``block``) keeps its weeks. Without a method (the
    builder's own rhythm) only a recovery week right after it goes back to a load week."""
    from vibesynergy.query import plan_methods

    cycle = plan_methods.CYCLE.get(rhythm)
    if plan is not None and rhythm == "block":
        return
    if plan is None or not cycle:
        nxt = weeks[first] if first < len(weeks) else None
        if nxt is not None and nxt["kind"] == "recovery" and nxt["phase"] != "recovery":
            nxt["kind"] = "load"
            nxt["hours"] = nxt["line_hours"] = hours
        return
    within = set(plan.rhythm.get("recovery_in") or [])
    position = 0
    for w in weeks[first:]:
        if w["kind"] not in ("load", "recovery") or w.get("method_phase") not in within:
            break
        if w.get("week_kind") or w["phase"] == "recovery":
            break
        if position >= cycle - 1:
            w["kind"] = "recovery"
            w["hours"] = w["line_hours"] = _round_quarter(hours * values["recovery_share"])
            position = 0
        else:
            w["kind"] = "load"
            w["hours"] = w["line_hours"] = hours
            position += 1


def _after_race(
    weeks: list[dict[str, Any]],
    upcoming: list[dict[str, Any]],
    kb: dict[str, Any],
    values: dict[str, Any],
    plan: Any,
    rhythm: str,
) -> list[dict[str, Any]]:
    """The week after a long B or C race is a recovery week in the rhythm (#730, #783). The
    season method's ``[races.<P>] recovery_week_over_minutes``: a race of that priority that
    takes longer (``race_minutes``) turns the load week after its week into a recovery week,
    at ``[builder] recovery_share`` of the load week before it; a week that is a recovery,
    taper or race week already stays (a recovery week is marked, for the cap on its long
    session). The rhythm restarts there (``_restart_rhythm``). The week is marked
    ``after_race`` with the priority. Where the KB lacks the rule for a priority that has a
    race, or a race's length, the week stays and the rule is named."""
    from vibesynergy.query import season_method

    notes: list[dict[str, Any]] = []
    turned: list[str] = []
    unknown = False
    # Chronological, so the load week a recovery week is sized from is the one before it.
    for r in sorted((r for r in upcoming if r.get("priority") in ("B", "C")), key=_on):
        priority = r["priority"]
        over = season_method.number(kb, "races", priority, "recovery_week_over_minutes")
        if over is None:
            note = race_rule_note(f"races.{priority}.recovery_week_over_minutes")
            if note not in notes:
                notes.append(note)
            continue
        minutes = race_minutes(r, kb)
        if minutes is None:
            unknown = True
            continue
        monday = _monday(r["date"])
        i = next((k for k, w in enumerate(weeks) if w["monday"] == monday), None)
        if minutes <= over or i is None or i + 1 >= len(weeks):
            continue
        week = weeks[i + 1]
        if week["kind"] == "recovery":
            # A recovery week already: only its long session is capped.
            week["after_race"] = week.get("after_race") or priority
            continue
        line = next((w["hours"] for w in reversed(weeks[: i + 1]) if w["kind"] == "load"), None)
        if week["kind"] != "load" or line is None:
            continue
        week["kind"] = "recovery"
        week["hours"] = week["line_hours"] = _round_quarter(line * values["recovery_share"])
        week["after_race"] = priority
        if plan is not None:
            week["week_kind"] = None
        turned.append(week["monday"].isoformat())
        _restart_rhythm(weeks, i + 2, line, values, plan, rhythm)
    if unknown:
        notes.append({"kind": "kb_rule_missing", "rule": "race_length.minutes_per_km"})
    if turned:
        notes.append(plan_texts.with_text({"kind": "race_rhythm", "weeks": sorted(turned)}))
    return notes


def _on(race: dict[str, Any]) -> date:
    return race["date"]


def _easy_window(kb: dict[str, Any], priority: str) -> tuple[int, int]:
    """Days before and after a B or C race with only easy sessions (KB season method)."""
    from vibesynergy.query import season_method

    before = season_method.number(kb, "races", priority, "easy_days_before")
    after = season_method.number(kb, "races", priority, "easy_days_after")
    return int(before or 0), int(after or 0)


def _ease(session: dict[str, Any], method: Any) -> dict[str, Any] | None:
    """A session that must be easy: as it is, its ``easier`` template, or left out."""
    from vibesynergy.query import workout_library

    if session.get("fixed") or session.get("load") in (None, "easy"):
        return session
    easier = session.get("easier")
    if (
        not easier
        or workout_library.template(easier, method) is None
        or not (method is None or method.has(easier))
    ):
        return None
    params: dict[str, Any] = {}
    if "minutes" in workout_library.defaults(easier, method) and session.get("minutes"):
        params["minutes"] = max(20, int(round(session["minutes"] / 5) * 5))
    done = workout_library.render(easier, method.lang if method else "nl", method, **params)
    return {
        **session,
        "template": easier,
        "name": done["name"],
        "minutes": round(done["seconds"] / 60),
        "description": done["text"],
        "params": done["params"],
        "load": done["load"],
        "easier": done["easier"],
    }


# Complete weeks (#268) ---------------------------------------------------------------------------
# Every week has the method's roles (key sessions, long sessions, bricks, tests, strength) within
# the KB's session limits. A session that cannot stay on its pattern day (a fixed moment, a
# light day, the hard-day spacing) goes to the best other free day (``_relocate``); only when
# no day fits does it become its easier template, named in the entry. ``_check_week`` then
# names what still is not there.

# The roles a complete week must have (when its specs have them).
REQUIRED_ROLES = ("key1", "key2", "key3", "long", "brick", "test", "strength")
# A role without its own limits follows these; the others need their own rule. The key
# sessions share ``[limits.<sport>.key]`` (#290 F4).
KEY_ROLES = ("key1", "key2", "key3")
FILLER_ROLES = ("easy", "recovery", "steady")
LIMIT_FALLBACK = {"recovery": "easy", "steady": "easy", **dict.fromkeys(KEY_ROLES, "key")}
_ROLE_ORDER = {"key1": 0, "key2": 1, "key3": 2, "brick": 3, "long": 4, "test": 5}


def limits_table(kb: dict[str, Any], plan: Any) -> dict[str, Any] | None:
    """The KB's session limits (#268): ``[limits]`` of the season method with the training
    method's ``[limits]`` on top (its variants per distance included). None: no rule."""
    from vibesynergy.query import plan_methods

    own = kb.get("limits") if isinstance(kb.get("limits"), dict) else None
    theirs = (plan.data.get("limits") if plan is not None else None) or None
    if own is None and not isinstance(theirs, dict):
        return None
    out = dict(own or {})
    if isinstance(theirs, dict):
        out = plan_methods.deep_merge(out, theirs)
    return out


def session_limit(
    table: dict[str, Any] | None,
    sport: str,
    role: str | None,
    keys: list[str],
    distance: str | None,
) -> tuple[float | None, float | None] | None:
    """(min, max) minutes of one session of this sport and role this week (#268), from
    ``[limits.<sport>.<role>]``: ``min`` and ``max`` a number or per week key (week kind,
    recovery/taper/race, method phase, standard phase, ``default``), and ``by_distance``
    per builder distance on top. A role without its own table follows the role fallback
    (``recovery`` and ``steady`` → ``easy``). None: no rule."""
    node = _limit_node(table, sport, role, distance)
    if node is None:
        return None
    return _limit_value(node.get("min"), keys), _limit_value(node.get("max"), keys)


def sport_top(
    table: dict[str, Any] | None, sport: str, keys: list[str], distance: str | None
) -> float | None:
    """The most minutes any role of the sport may have this week (the largest ``max`` of its
    limits), or None without one. A role without a rule of its own is never longer."""
    sport_table = (table or {}).get(sport)
    if not isinstance(sport_table, dict):
        return None
    tops = [
        bound[1]
        for role in sport_table
        if (bound := session_limit(table, sport, role, keys, distance)) and bound[1] is not None
    ]
    return max(tops) if tops else None


@dataclass(frozen=True)
class WeekLimits:
    """The KB's limits of one session in one week (#268): called with a sport and a role it
    gives (min, max) or None; ``top`` is the most any role of the sport may have."""

    table: dict[str, Any]
    keys: list[str]
    distance: str | None

    def __call__(self, sport: str, role: str | None) -> tuple[float | None, float | None] | None:
        return session_limit(self.table, sport, role, self.keys, self.distance)

    def top(self, sport: str) -> float | None:
        return sport_top(self.table, sport, self.keys, self.distance)


def _limit_node(
    table: dict[str, Any] | None, sport: str, role: str | None, distance: str | None
) -> dict[str, Any] | None:
    """``[limits.<sport>.<role>]`` with the builder distance's values on top, or None."""
    if not table or not role:
        return None
    sport_table = table.get(sport)
    if not isinstance(sport_table, dict):
        return None
    node = sport_table.get(role)
    if not isinstance(node, dict) and role in LIMIT_FALLBACK:
        node = sport_table.get(LIMIT_FALLBACK[role])
    if not isinstance(node, dict):
        return None
    extra = (node.get("by_distance") or {}).get(distance or "")
    if isinstance(extra, dict):
        merged = {**node, **extra}
        # ``grow`` of the role and of the distance together: the step of the role holds
        # for every distance (#290 F20).
        if isinstance(node.get("grow"), dict) and isinstance(extra.get("grow"), dict):
            merged["grow"] = {**node["grow"], **extra["grow"]}
        node = merged
    return node


def week_keys(week: dict[str, Any], plan: Any) -> list[str]:
    """A week's keys for a KB value per week (the session limits, #268), first match wins:
    the cycle week kind, recovery/taper/race, the method's own phase, the standard phase
    whose limits that phase follows (``limits_as``, #290) and the standard phase."""
    kind = week["kind"]
    phase_id = week.get("method_phase")
    follows = plan.limits_as(phase_id) if plan is not None and kind == "load" else None
    found = (week.get("week_kind"), kind if kind != "load" else None, phase_id, follows)
    return [k for k in (*found, week["phase"]) if k]


def grow_step(node: dict[str, Any] | None) -> float | None:
    """The most minutes a growing session gains from one load week to the next (``step`` of
    ``grow`` in its limits, #290 F20), or None: the KB names none."""
    rule = node.get("grow") if node else None
    step = rule.get("step") if isinstance(rule, dict) else None
    if isinstance(step, bool) or not isinstance(step, (int, float)) or step <= 0:
        return None
    return float(step)


def _limit_value(value: Any, keys: list[str]) -> float | None:
    """A limit that is a number, or a table per week key (the first of ``keys`` it has,
    then ``default``)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, dict):
        for key in [*keys, "default"]:
            found = value.get(key)
            if isinstance(found, (int, float)) and not isinstance(found, bool):
                return float(found)
    return None


def _floor_rule(kb: dict[str, Any]) -> tuple[float, int] | None:
    """(share, weeks) of the season method's ``[recent]`` ``sport_floor`` and
    ``sport_floor_weeks`` (#732); None when the KB has no such rule."""
    from vibesynergy.query import season_method

    share = season_method.number(kb, "recent", "sport_floor")
    weeks = season_method.number(kb, "recent", "sport_floor_weeks")
    if share is None or weeks is None or not share or not weeks:
        return None
    return share, int(weeks)


def _sport_floor(
    minutes: dict[str, float], recent: dict[str, float], share: float
) -> tuple[dict[str, float], set[str]]:
    """The week's minutes per sport with each sport at least ``share`` of its recent weekly
    minutes, the rest taken from the sports above their own floor in proportion to what they
    have over it (the week's total stays). Returns the minutes and the sports whose floor
    the hours do not reach."""
    floors = {s: recent.get(s, 0.0) * share for s in minutes}
    need = {s: floors[s] - m for s, m in minutes.items() if floors[s] > m}
    spare = {s: m - floors[s] for s, m in minutes.items() if m > floors[s]}
    if not need:
        return minutes, set()
    asked, free = sum(need.values()), sum(spare.values())
    given = min(asked, free)
    out = dict(minutes)
    for s, n in need.items():
        out[s] += n * given / asked
    for s, extra in spare.items():
        out[s] -= extra * given / free if free else 0.0
    return out, set(need) if asked > free + 1e-6 else set()


def grow_target(
    table: dict[str, Any] | None,
    sport: str,
    role: str | None,
    keys: list[str],
    distance: str | None,
    frame: list[dict[str, Any]],
    index: int,
    scale: float = 1.0,
) -> float | None:
    """The minutes a session of this sport and role has at least in week ``index`` (#285),
    from ``grow`` in its limits: ``{ weeks = 8, from = 0.8, to = 1.0 }``. In the last
    ``weeks`` load weeks before the taper of the segment's race the session grows from
    ``from`` to ``to`` as a share of that week's ``max``, evenly over those weeks.
    ``phases = ["build", "peak"]`` (standard phases or the method's own) counts only the
    load weeks of those phases; one of the two must be there. Recovery, taper and race weeks
    follow their own limits. None: no rule, or not such a week."""
    node = _limit_node(table, sport, role, distance)
    rule = node.get("grow") if node else None
    if node is None or not isinstance(rule, dict):
        return None
    phases, last, low, high = (
        rule.get("phases"),
        rule.get("weeks"),
        rule.get("from"),
        rule.get("to"),
    )
    reach = node.get("reach")
    if (
        isinstance(reach, (int, float))
        and not isinstance(reach, bool)
        and isinstance(high, (int, float))
    ):
        high = max(high, reach)  # the norm of the audit (#732): the build-up ends at least there
    if (
        isinstance(low, bool)
        or isinstance(high, bool)
        or not isinstance(low, (int, float))
        or not isinstance(high, (int, float))
        or not (0 <= low <= 1 and 0 <= high <= 1)
    ):
        return None
    if not isinstance(phases, list):
        phases = None
    if isinstance(last, bool) or not isinstance(last, int) or last < 1:
        last = None
    if phases is None and last is None:
        return None

    def grows(week: dict[str, Any]) -> bool:
        return week["kind"] == "load" and (
            phases is None or week["phase"] in phases or week.get("method_phase") in phases
        )

    week = frame[index]
    top = _limit_value(node.get("max"), keys)
    mine = [i for i, w in enumerate(frame) if w.get("segment") == week.get("segment") and grows(w)]
    if last is not None:
        mine = mine[-last:]
    if top is None or index not in mine:
        return None
    done = mine.index(index) / (len(mine) - 1) if len(mine) > 1 else 1.0
    return min(top, top * (low + (high - low) * done) * scale)


class LongSessions:
    """The growing sessions of a season, week by week (#285, #290 F20 and F6).

    A long session starts from what the athlete does now (``now``: per sport the minutes of
    his recent long session, ``recent_start``) and is never planned below it in a load week
    of the first segment. It is at most the KB's step (``grow.step`` of its limits) longer
    than the longest one before it in the segment, also across a phase boundary, and it
    starts growing early enough to reach the KB's ``grow`` targets in such steps. Recovery,
    taper and race weeks follow their own limits. What does not fit (the hours, the step, a
    maximum below what the athlete does now, a KB without a step) is named in the entry
    (``notes``)."""

    def __init__(
        self,
        table: dict[str, Any] | None,
        distance: str | None,
        frame: list[dict[str, Any]],
        plan: Any,
        now: dict[str, float] | None = None,
        scale: dict[str, float] | None = None,
    ) -> None:
        self.table, self.distance, self.frame, self.plan = table, distance, frame, plan
        self.scale = scale or {}  # per sport: a custom distance against its band (#802)
        self.now = {k: float(v) for k, v in (now or {}).items() if v}
        self.prev: dict[tuple[str, str], float] = {}
        self._targets: dict[tuple[str, str], list[float | None]] = {}
        self._asked: dict[tuple[str, str], dict[str, Any]] = {}
        self._started: set[str] = set()
        # Per phase, sport, role and template the parameters of the last key session.
        self.keys: dict[tuple[Any, ...], dict[str, Any]] = {}
        self.no_step: set[str] = set()
        self.start: dict[str, dict[str, Any]] = {}
        self.short: dict[str, list[dict[str, Any]]] = {}

    def targets(self, sport: str, role: str) -> list[float | None]:
        """The KB's ``grow`` target of every week of the season (``grow_target``)."""
        key = (sport, role)
        if key not in self._targets:
            self._targets[key] = [
                grow_target(
                    self.table,
                    sport,
                    role,
                    week_keys(w, self.plan),
                    self.distance,
                    self.frame,
                    i,
                    self.scale.get(sport, 1.0) if role == "long" else 1.0,
                )
                for i, w in enumerate(self.frame)
            ]
        return self._targets[key]

    def raise_target(self, sport: str, role: str, index: int, minutes: float) -> None:
        """The week's target is at least ``minutes`` (a brick pair's ride, #829): the weeks
        before it then build up to it in the KB's steps."""
        found = self.targets(sport, role)
        found[index] = max(found[index] or 0.0, minutes)

    def bounds(self, sport: str, role: str | None, index: int) -> tuple[float | None, float | None]:
        """(least, most) minutes of a session of this sport and role in week ``index``."""
        if not role:
            return None, None
        week = self.frame[index]
        node = _limit_node(self.table, sport, role, self.distance)
        base = self.targets(sport, role)[index] if node is not None else None
        if week["kind"] != "load":
            return base, None
        step = grow_step(node)
        first = week.get("segment") == self.frame[0].get("segment")
        now = self.now.get(sport) if role == "long" and first else None
        least = base
        if step is not None:
            # Early enough to reach what the weeks ahead ask in steps of at most ``step``.
            ahead = 0
            targets = self.targets(sport, role)
            for j in range(index + 1, len(self.frame)):
                later = self.frame[j]
                if later.get("segment") != week.get("segment"):
                    break
                if later["kind"] != "load":
                    continue
                ahead += 1
                wanted = targets[j]
                if wanted is not None:
                    least = max(least or 0.0, wanted - step * ahead)
        if now is not None:
            least = max(least or 0.0, now)
        top = _limit_value(node.get("max"), week_keys(week, self.plan)) if node else None
        if least is not None and top is not None:
            least = min(least, top)
        # The step counts from the longest one so far (or what the athlete does now): a
        # week that was short for another reason does not hold the next ones down.
        anchor = self.prev.get((sport, role), now)
        most = anchor + step if step is not None and anchor is not None else None
        low = _limit_value(node.get("min"), week_keys(week, self.plan)) if node else None
        if role == "long" and top is not None and self._by_scale(sport):
            # A shorter custom distance also asks a shorter longest one (#802); a longer one
            # stays within the KB's maximum.
            short = top * min(self.scale.get(sport, 1.0), 1.0)
            if short < top:
                most = short if most is None else min(most, short)
        if most is not None and low is not None:
            most = max(most, low)
        if least is not None and most is not None:
            least = min(least, most)
        if least is not None and least <= 0:
            least = None
        self._asked[(sport, role)] = {
            "base": base,
            "most": most,
            "now": now,
            "top": top,
            "step": step,
            "rule": node is not None,
        }
        return least, most

    def _by_scale(self, sport: str) -> bool:
        """Whether the long session itself follows the custom distance's scale: without a
        ``grow`` target, which has the scale already."""
        return not any(self.targets(sport, "long"))

    def scaled(self, spec: Spec) -> Spec:
        """The long session's share at the scale of a custom distance (#802), for a distance
        without a ``grow`` target of its own (``grow_target`` scales the target)."""
        day, sport, template, wanted, role = spec
        scale = self.scale.get(sport, 1.0)
        if role != "long" or wanted is None or scale == 1.0 or not self._by_scale(sport):
            return spec
        return (day, sport, template, wanted * scale, role)

    def week(self, index: int) -> _WeekLong:
        """The week's ``grow`` for ``_sessions``."""
        # The longest one so far carries across a race week (#732): after a B race the long
        # session builds on from the last load week, it does not restart at the base.
        self._asked = {}
        return _WeekLong(self, index)

    @staticmethod
    def _phase(week: dict[str, Any]) -> tuple[Any, str]:
        return week.get("segment"), week.get("method_phase") or week["phase"]

    def kept(
        self, index: int, sport: str, role: str | None, template: str
    ) -> dict[str, Any] | None:
        """The parameters of this key session in the load week before in the same phase."""
        week = self.frame[index]
        if week["kind"] != "load":
            return None
        return self.keys.get((*self._phase(week), sport, role, template))

    def done(self, index: int, sessions: list[dict[str, Any]]) -> None:
        """Take in the week as it was built: where each growing session stands, and what
        it lacks of the KB's target or of what the athlete does now."""
        week = self.frame[index]
        if week["kind"] != "load":
            return
        start = week["monday"].isoformat()
        for s in sessions:
            if s.get("role") in KEY_ROLES and not s.get("eased_for") and s.get("params"):
                self.keys[(*self._phase(week), s["sport"], s["role"], s["template"])] = s["params"]
        for (sport, role), asked in sorted(self._asked.items()):
            mine = [
                s["minutes"]
                for s in sessions
                if not s.get("fixed")
                and not s.get("eased_for")
                and s.get("role") == role
                and _family(s) == sport
            ]
            if not mine:
                continue
            minutes = max(mine)
            self.prev[(sport, role)] = max(float(minutes), self.prev.get((sport, role), 0.0))
            if role == "long" and asked["rule"] and asked["step"] is None:
                self.no_step.add(sport)
            base, most, now, top = asked["base"], asked["most"], asked["now"], asked["top"]
            if role != "long":
                continue  # a brick's length follows its rule; the lines are about long sessions
            if base is not None and minutes < base - 5:
                why = "step" if most is not None and most < base - 5 else "hours"
                self.short.setdefault(sport, []).append(
                    {"week": start, "minutes": minutes, "target": base, "why": why}
                )
            if now is not None and sport not in self._started:
                self._started.add(sport)
                if minutes < now - 5:
                    limited = top is not None and top < now - 5
                    self.start[sport] = {
                        "week": start,
                        "minutes": minutes,
                        "now": now,
                        "limit": top if limited else None,
                        "hours": minutes < (min(now, top) if top is not None else now) - 5,
                    }

    def notes(self) -> list[dict[str, Any]]:
        """The entry's lines about the long sessions."""
        notes: list[dict[str, Any]] = []
        for sport in sorted(self.no_step):
            rule = f"limits.{sport}.long.grow.step"
            notes.append(plan_texts.with_text({"kind": "kb_rule_missing", "rule": rule}))
        for sport, found in sorted(self.start.items()):
            notes.append(
                plan_texts.with_text(
                    {
                        "kind": "long_start",
                        "sport": sport,
                        "weeks": [found["week"]],
                        "now": round(found["now"]),
                        "planned": found["minutes"],
                        "limit": found["limit"],
                        "hours": found["hours"],
                    }
                )
            )
        for sport, rows in sorted(self.short.items()):
            worst = max(rows, key=lambda r: r["target"] - r["minutes"])
            notes.append(
                plan_texts.with_text(
                    {
                        "kind": "grow",
                        "sport": sport,
                        "weeks": [r["week"] for r in rows],
                        "minutes": worst["minutes"],
                        "target": worst["target"],
                        "why": "step" if all(r["why"] == "step" for r in rows) else "hours",
                    }
                )
            )
        return notes


@dataclass(frozen=True)
class _WeekLong:
    """One week of ``LongSessions`` as ``_sessions`` reads it: called with a sport and a
    role it gives the least minutes, ``most`` the most."""

    owner: LongSessions
    index: int

    def __call__(self, sport: str, role: str | None) -> float | None:
        return self.owner.bounds(sport, role, self.index)[0]

    def most(self, sport: str, role: str | None) -> float | None:
        return self.owner.bounds(sport, role, self.index)[1]

    def kept(self, sport: str, role: str | None, template: str) -> dict[str, Any] | None:
        return self.owner.kept(self.index, sport, role, template)

    def scaled(self, spec: Spec) -> Spec:
        return self.owner.scaled(spec)


def _hard_rule(plan: Any) -> tuple[bool, bool]:
    """(across sports, strength counts) of the method's hard days."""
    rules = (plan.data.get("hard_days") or {}) if plan is not None else {}
    return bool(rules.get("across_sports", True)), bool(rules.get("strength_counts"))


def _counts_hard(s: dict[str, Any], strength: bool, tests: set[str]) -> bool:
    return (
        s.get("load") == "hard"
        and not s.get("fixed")
        and not s.get("was")
        and (s["sport"] not in _NOT_HARD or (strength and s["sport"] == "strength"))
        and not _is_test(s, tests)
    )


def _is_test(s: dict[str, Any], tests: set[str] | frozenset[str]) -> bool:
    """A test session: its role, or (a session without a role) its template. A key session
    may use a test's template (Lydiard's time trial) and stays a key session (#290 F9)."""
    role = s.get("role")
    return role == "test" or (role is None and s["template"] in tests)


def _relocate(
    monday: date,
    sessions: list[dict[str, Any]],
    week: dict[str, Any],
    plan: Any,
    current: dict[str, Any],
    blocked: set[date],
    doubles: bool,
    tests: set[str],
    races: set[date] | frozenset[date] = frozenset(),
    calm: set[date] | frozenset[date] = frozenset(),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every session that could not stay on its day (``_displaced``) on the best other free
    day of the week (#268): not a rest day, a blocked day (light, unavailable, a race or the
    easy days around one) or a day with another session of its sport (with doubles allowed:
    an easy one, at the other time of day; never a second endurance session, #290 F23); a
    hard session only on a day that keeps the method's hard days and their spacing (a hard
    test and, with ``race_counts``, a race of ``races`` take theirs first, #290 F9), never
    the day before a test; a test only after a day without a hard session and not on the
    day of a long session (#290 F10, F17). The method's alternative days for the role first
    (``[pattern.<sport>.alternatives]``), then the nearest day, the later one on a tie. An
    endurance session that fits nowhere else joins the day of another endurance session of
    its sport as one session: the longer one stays (the long session before an easy one)
    and the other goes, named (``merged``). When no day fits, the easier template stays on
    its day (or the session goes) and is returned as a problem for the entry. Key sessions
    first, then bricks, long sessions and the rest. A session marked ``stay`` is not moved."""

    rest = set(rest_days(current))
    rules = (plan.data.get("hard_days") or {}) if plan is not None else {}
    counts = bool(rules.get("race_counts")) if isinstance(rules, dict) else False
    limit = (
        plan.per_week(week["method_phase"], week["phase"], week["kind"], week.get("week_kind"))
        if plan is not None
        else None
    )
    gap = 0 if plan is None or (week.get("week_kind") and (limit or 0) > 2) else plan.min_gap_days
    across, strength = _hard_rule(plan)
    out = [s for s in sessions if not s.get("was")]
    waiting = sorted(
        (s for s in sessions if s.get("was")),
        key=lambda s: (_ROLE_ORDER.get(s["was"].get("role") or "", 9), s["was"]["date"]),
    )
    problems: list[dict[str, Any]] = []
    for s in waiting:
        was = s["was"]
        home = (date.fromisoformat(was["date"]) - monday).days
        fam = _family(was)
        is_hard = _counts_hard(was, strength, tests)
        reserved, before = _test_hard_days(out, races, counts)
        reserved |= {date.fromisoformat(o["date"]) for o in out if _fixed_hard(o)}  # (#784)
        hard_days = {
            date.fromisoformat(o["date"])
            for o in out
            if _counts_hard(o, strength, tests) and (across or o["sport"] == was["sport"])
        } | reserved
        hard_any = {date.fromisoformat(o["date"]) for o in out if o.get("load") == "hard"}
        # A hard day's session never joins the day of another one (#761).
        busy = (
            {
                date.fromisoformat(o["date"])
                for o in out
                if (_day_hard(o) or _fixed_hard(o)) and (across or o["sport"] == was["sport"])
            }
            if _day_hard({**was, "eased_for": None})
            else set()
        )
        long_days = {date.fromisoformat(o["date"]) for o in out if o.get("role") == "long"}
        # (weekday, shares its day with its sport, joins an endurance session there)
        options: list[tuple[int, bool, bool]] = []
        for d in range(7):
            day = monday + timedelta(days=d)
            if s.get("stay") or d == home or d in rest or day in blocked:
                continue
            same = [o for o in out if o["date"] == day.isoformat() and _family(o) == fam]
            joins = False
            if same and was.get("role") == "test":
                continue  # a test has its day to itself
            if same and is_endurance(was) and all(is_endurance(o) for o in same):
                joins = True  # one endurance session of a sport a day (#290 F23)
            elif same and not doubles:
                continue  # without doubles one a day
            elif same and (
                not all(
                    o.get("load") in ("easy", None) and o.get("role") not in ("long", "test")
                    for o in same
                )
                or (is_endurance(was) and any(is_endurance(o) for o in same))
            ):
                continue
            if was.get("role") == "test" and (
                day in long_days or day - timedelta(days=1) in hard_any | reserved
            ):
                continue
            if day in busy:
                continue
            if is_hard and day in before:
                continue
            if day in calm and (
                is_hard or was.get("load") == "hard" or was.get("role") in (*KEY_ROLES, "test")
            ):
                continue  # the recovery after a race (#290 F32)
            if is_hard and day not in hard_days:
                if limit is not None and len(hard_days) >= limit:
                    continue
                if any(abs((day - h).days) < gap for h in hard_days):
                    continue
            options.append((d, bool(same), joins))
        # It may stay on its own day as the second session (#339) when that day keeps the
        # same rules as any other: not blocked, no hard session the day before a test or in
        # the calm after a race, and within the method's hard days and their spacing.
        own = monday + timedelta(days=home)
        stays_home = (
            bool(s.get("double_at"))
            and doubles
            and not (
                own in blocked
                or home in rest
                or own in busy
                or (is_hard and own in before)
                or (
                    own in calm
                    and (
                        is_hard
                        or was.get("load") == "hard"
                        or was.get("role") in (*KEY_ROLES, "test")
                    )
                )
                or (
                    is_hard
                    and own not in hard_days
                    and (
                        (limit is not None and len(hard_days) >= limit)
                        or any(abs((own - h).days) < gap for h in hard_days)
                    )
                )
            )
        )
        if stays_home:
            # Better than a double on another day: only a day without its sport counts.
            options = [o for o in options if not o[1] and not o[2]]
        if options:
            alts = plan.alternatives(was["sport"], was.get("role")) if plan is not None else []
            # The athlete's preferred days for it (#270), set by ``plan_preferences.arrange``.
            liked = (was.get("pref") or {}).get("days") or []
            # A day without another session of its sport first; a double only when needed;
            # joining an endurance session last.
            best, _, joins = min(
                options,
                key=lambda o: (
                    o[2],
                    o[1],
                    bool(liked) and o[0] not in liked,
                    alts.index(o[0]) if o[0] in alts else len(alts),
                    abs(o[0] - home),
                    -o[0],
                ),
            )
            day = monday + timedelta(days=best)
            moved = {**was, "date": day.isoformat(), "moved_from": was["date"]}
            moved["moved_for"] = s["eased_for"]
            if joins:
                stays, gone = _merge(
                    moved,
                    [o for o in out if o["date"] == day.isoformat() and _family(o) == fam],
                )
                out = [o for o in out if not any(o is g for g in gone)]
                problems += [
                    {
                        "kind": "merged",
                        "sport": fam,
                        "role": g.get("role"),
                        "date": g["date"],
                        "why": s["eased_for"],
                        "name": g["name"],
                    }
                    for g in gone
                ]
                if stays is not moved:
                    continue
            fixed = next(
                (
                    o
                    for o in out
                    if o["date"] == day.isoformat() and _family(o) == fam and o.get("fixed")
                ),
                None,
            )
            if fixed is not None:
                moved["time"] = OTHER_TIME.get(fixed.get("time") or "", "morning")
            out.append(moved)
            continue
        problem = {
            "sport": _family(was),
            "role": was.get("role"),
            "date": was["date"],
            "why": s["eased_for"],
            "name": was["name"],
        }
        if stays_home:
            # No other day has room: it stays on its day, unchanged, as the day's second
            # session (#339).
            out.append({**was, "time": s["double_at"]})
            continue
        # In a B race's week (#290 F30) it did not try another day: the week gets lighter.
        race_week = "race_" if s.get("race_week") else ""
        if s.get("drop"):
            problems.append({**problem, "kind": f"{race_week}dropped"})
            continue
        if s["template"] != was["template"]:
            problems.append({**problem, "kind": f"{race_week}eased", "easier": s["name"]})
        out.append({k: v for k, v in s.items() if k not in ("was", "drop", "race_week", "stay")})
    return sorted(out, key=lambda s: (s["date"], s["sport"])), problems


def _one_endurance(
    monday: date, sessions: list[dict[str, Any]], limit: Limit | None, method: Any
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the week, problems) with one endurance session of a sport a day (#290 F23): where
    a day still has two (a session moved off a rest day, say), they become one: the long
    one (else the longer one) takes the other's minutes up to the KB's maximum for its
    role, and the other goes, named (``merged``)."""
    out = list(sessions)
    problems: list[dict[str, Any]] = []
    for d in range(7):
        day = (monday + timedelta(days=d)).isoformat()
        for fam in ("run", "ride", "swim"):
            here = [o for o in out if o["date"] == day and is_endurance(o) and _family(o) == fam]
            if len(here) < 2:
                continue
            stays, gone = _merge(here[0], here[1:])
            bound = limit(fam, stays.get("role")) if limit is not None else None
            high = bound[1] if bound is not None else None
            total = stays["minutes"] + sum(g["minutes"] for g in gone)
            wanted = int(round((min(total, high) if high is not None else total) / 5) * 5)
            if wanted > stays["minutes"] and "template" in stays:
                done = _render(
                    monday, d, stays["sport"], stays["template"], {"minutes": wanted}, method
                )
                merged = {**stays, **done}
            else:
                merged = stays
            out = [merged if o is stays else o for o in out if not any(o is g for g in gone)]
            problems += [
                {
                    "kind": "merged",
                    "sport": fam,
                    "role": g.get("role"),
                    "date": day,
                    "why": "rest",
                    "name": g["name"],
                }
                for g in gone
            ]
    return sorted(out, key=lambda s: (s["date"], s["sport"])), problems


STREAK_REASON = (
    "Optional: this is day {n} in a row with endurance training; you may skip it to recover."
)
STREAK_ROLES = ("easy", "steady", "recovery")


def _brick_pair_week(
    monday: date,
    sessions: list[dict[str, Any]],
    rule: dict[str, Any],
    planner: Any,
    method: Any,
    reach: float | None,
) -> list[dict[str, Any]]:
    """The week's long ride and brick run as one BRICK-2 pair (#829) when the planner wants one
    this week: the long ride becomes the rule's ride template (race-pace blocks, no cool-down
    spin) of ``ride_min`` to ``ride_max`` minutes, and the run of ``run_min`` to ``run_max``
    minutes follows it the same day. The week stays as it is when the day does not fit: no
    long ride of the builder's own, a fixed or hard session of another sport on that day, a day
    outside the rule's window, or a long ride that cannot reach the pair's ride in the KB's step
    (``reach``: the longest long ride so far plus the step; the next candidate week then takes
    the turn)."""
    from vibesynergy.query import workout_library

    ride = next(
        (
            s
            for s in sessions
            if s["sport"] == "ride"
            and s.get("role") == "long"
            and not (s.get("fixed") or s.get("eased_for") or s.get("optional") or s.get("was"))
        ),
        None,
    )
    template = rule["ride_templates"][0]
    if ride is None or not workout_library.sizable(template, method):
        return sessions
    day = date.fromisoformat(ride["date"])
    if not planner.in_window(day):
        return sessions
    if ride["minutes"] < rule["ride_min"] and (reach is None or reach < rule["ride_min"]):
        # The long ride cannot grow to the pair's ride in the KB's weekly step from the longest
        # one so far: a jump is not planned, the entry names it (``planner.short``).
        planner.short.append(monday.isoformat())
        return sessions
    others = [s for s in sessions if s["date"] == ride["date"] and s is not ride]
    run = next((s for s in others if s["sport"] == "run" and s.get("role") == "brick"), None)
    if any(s.get("fixed") or _day_hard(s) for s in others):
        return sessions
    index = (day - monday).days
    minutes = min(max(ride["minutes"], rule["ride_min"]), rule["ride_max"])
    done = _render(monday, index, "ride", template, {"minutes": minutes}, method)
    keep = ("template", "name", "minutes", "description", "params", "load", "easier")
    new_ride = {**ride, **{k: done[k] for k in keep}}
    run_template = run["template"] if run else "run_brick"
    if run is None and not workout_library.sizable(run_template, method):
        return sessions
    run_minutes = min(
        max(run["minutes"] if run else rule["run_min"], rule["run_min"]), rule["run_max"]
    )
    made = _render(monday, index, "run", run_template, {"minutes": run_minutes}, method)
    new_run = {**(run or {}), **made, "role": "brick"}
    out = []
    for s in sessions:
        out.append(new_ride if s is ride else new_run if s is run else s)
        if s is ride and run is None:
            out.append(new_run)
    planner.made()
    return out


def _optional_streak(
    monday: date,
    sessions: list[dict[str, Any]],
    carry: int,
    limit: float | None,
    busy: set[date],
    lang: str = "nl",
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    """(the week, the run of days with endurance training that ends the week, problems): at
    most the KB's ``[rest] max_streak_days`` days in a row with endurance training (#785).
    Where a run gets longer, the day of the run with the least training that holds only easy,
    steady or recovery sessions of the builder's own is the day off: its sessions are marked
    optional, with the reason in their notes, and stay in the plan. ``carry``: the run that
    ended the week before; ``busy``: days with a race, which count as training. A run with no
    such day is left, named."""
    if limit is None:
        return sessions, 0, []
    out = list(sessions)
    problems: list[dict[str, Any]] = []
    days = [monday + timedelta(days=i) for i in range(7)]

    def here(day: date) -> list[dict[str, Any]]:
        return [
            o for o in out if o["date"] == day.isoformat() and o["sport"] in ("run", "ride", "swim")
        ]

    run, off = carry, set()
    for i, day in enumerate(days):
        if day not in off and not here(day) and day not in busy:
            run = 0
            continue
        run += 1
        if run <= limit:
            continue
        choices = []
        for j in range(max(0, i - run + 1), i + 1):
            mine = here(days[j])
            if (
                mine
                and days[j] not in busy
                and days[j] not in off
                and all(
                    not o.get("fixed") and not o.get("optional") and o.get("role") in STREAK_ROLES
                    for o in mine
                )
            ):
                choices.append((sum(o["minutes"] for o in mine), -j, j))
        if not choices:
            problems.append(
                {"kind": "streak", "sport": None, "role": None, "date": day.isoformat()}
            )
            continue
        j = min(choices)[2]
        problems.append({"kind": "optional", "sport": None, "role": None, "date": day.isoformat()})
        note = str(i18n.translator(lang)(STREAK_REASON, n=int(limit) + 1))
        for o in here(days[j]):
            marked = {**o, "optional": note, "description": f"{note}\n\n{o['description']}"}
            out = [marked if x is o else x for x in out]
        off.add(days[j])
        run = i - j
    return out, run, problems


def _merge(
    moved: dict[str, Any], there: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(the session that stays, the ones that go) when an endurance session joins a day
    with another endurance session of its sport (#290 F23): one session a day of that
    sport, the long session before an easy one, else the longer one."""
    group = [moved, *[o for o in there if is_endurance(o)]]
    stays = max(group, key=lambda o: (o.get("role") == "long", o.get("minutes") or 0))
    return stays, [o for o in group if o is not stays]


def _missing_filler(
    sessions: list[dict[str, Any]], specs: list[Any], named: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The easy, recovery and steady sessions of the week's specs that are not there and not
    named yet (#810): no session of the pattern goes without a word. A fixed moment of the
    sport stands for one of them."""
    wanted = Counter(
        (spec[1].split(":")[0], spec[4])
        for spec in specs
        if len(spec) > 4 and spec[4] in FILLER_ROLES
    )
    have = Counter((_family(s), s.get("role")) for s in sessions if not s.get("fixed"))
    fixed = Counter(_family(s) for s in sessions if s.get("fixed"))
    out: list[dict[str, Any]] = []
    for (sport, role), n in sorted(wanted.items()):
        got = have[(sport, role)]
        spare = min(fixed[sport], max(n - got, 0))
        fixed[sport] -= spare
        short = n - got - spare
        if short <= 0 or any(c["sport"] == sport and c.get("role") == role for c in named):
            continue
        problem = {"sport": sport, "role": role, "count": short}
        if any(_family(s) == sport for s in sessions if s.get("fixed")):
            out.append({**problem, "kind": "dropped", "why": "counted"})
        else:
            out.append({**problem, "kind": "missing"})
    return out


def _check_week(
    sessions: list[dict[str, Any]],
    specs: list[Any],
    limit: Limit | None,
) -> list[dict[str, Any]]:
    """What the week misses of a complete week (#268): a role its specs have (key, long,
    brick, test, strength) that is not there as itself (eased on purpose around a race
    counts), a session outside the KB's limits, a test day with another session of its sport."""

    wanted = Counter(
        (spec[1].split(":")[0], spec[4] if len(spec) > 4 else None)
        for spec in specs
        if (spec[4] if len(spec) > 4 else None) in REQUIRED_ROLES
    )
    have = Counter(
        (_family(s) if s["sport"] != "strength" else "strength", s.get("role"))
        for s in sessions
        if s.get("role") in REQUIRED_ROLES and s.get("eased_for") in (None, "race", "race_sim")
    )
    # A hard fixed moment in place of a session of its family stands for its key session.
    for s in sessions:
        if s.get("fixed") and s.get("load") == "hard":
            fam = _family(s)
            for role in ("key1", "key2", "key3"):
                if have[(fam, role)] < wanted[(fam, role)]:
                    have[(fam, role)] += 1
                    break
    out: list[dict[str, Any]] = [
        {"kind": "missing", "sport": sport, "role": role, "count": n - have[(sport, role)]}
        for (sport, role), n in sorted(wanted.items(), key=str)
        if have[(sport, role)] < n
    ]
    for s in sessions:
        bound = limit(_family(s) or s["sport"], s.get("role")) if limit else None
        if bound is None or s.get("fixed"):
            continue
        low, high = bound
        if high is not None and s["minutes"] > high + 5:
            out.append(
                {
                    "kind": "too_long",
                    "sport": _family(s),
                    "role": s.get("role"),
                    "date": s["date"],
                    "minutes": s["minutes"],
                    "max": high,
                }
            )
        if low is not None and s["minutes"] < low - 5 and not s.get("eased_for"):
            out.append(
                {
                    "kind": "too_short",
                    "sport": _family(s),
                    "role": s.get("role"),
                    "date": s["date"],
                    "minutes": s["minutes"],
                    "min": low,
                }
            )
    for s in sessions:
        if s.get("role") != "test":
            continue
        if any(
            o is not s
            and o["date"] == s["date"]
            and _family(o) == _family(s)
            and not o.get("fixed")
            for o in sessions
        ):
            out.append({"kind": "test_day", "sport": _family(s), "date": s["date"]})
    return out


def race_rule_note(rule: str) -> dict[str, Any]:
    """The plan note for a race rule the KB lacks (#290 F30-F32)."""
    return plan_texts.with_text({"kind": "kb_rule_missing", "rule": rule})


def completeness_notes(
    weeks: list[dict[str, Any]], relocated: int, below: dict[str, list[tuple[str, float]]]
) -> list[dict[str, Any]]:
    """The entry's lines about complete weeks (#268): what moved to another day, what had to
    be eased or could not be placed (with why), sessions outside the KB limits, weeks below
    their hours because of those limits. One line per kind of problem, with its weeks."""
    notes: list[dict[str, Any]] = []
    if relocated:
        notes.append(plan_texts.with_text({"kind": "relocated", "count": relocated}))
    grouped: dict[tuple[Any, ...], list[str]] = {}
    for w in weeks:
        for p in w.get("checks") or []:
            key = (p["kind"], p.get("sport"), p.get("role"), p.get("why"))
            grouped.setdefault(key, []).append(w["start"])
    for (kind, sport, role, why), starts in grouped.items():
        notes.append(
            plan_texts.with_text(
                {
                    "kind": "incomplete",
                    "problem": kind,
                    "sport": sport,
                    "role": role,
                    "why": why,
                    "weeks": starts,
                }
            )
        )
    if below:
        notes.append(limits_note(below))
    return notes


def _above_target(detail: dict[str, Any], sessions: list[dict[str, Any]]) -> bool:
    """Whether a week's counted minutes are above its target by more than the rounding of
    its sessions (``week_hours``' slack)."""
    if detail["target_min"] is None:
        return False
    slack = plan_week_hours.ROUND_MIN * max(len(sessions), 1)
    return detail["counted_min"] > detail["target_min"] + slack


def _short_of_target(
    detail: dict[str, Any], sessions: list[dict[str, Any]], unspent: float
) -> bool:
    """Whether a week's counted minutes are below its target by more than the rounding of its
    sessions because its sessions could not take them (``unspent``: their own lengths, the
    KB's maximum, the long session's step), not because a session went (#810)."""
    if detail["target_min"] is None:
        return False
    slack = plan_week_hours.ROUND_MIN * max(len(sessions), 1)
    gap = detail["target_min"] - detail["counted_min"]
    return gap > slack and unspent >= gap - slack


def _below_target(detail: dict[str, Any], sessions: list[dict[str, Any]]) -> bool:
    """Whether a week's counted minutes are below its target by more than the rounding of
    its sessions."""
    if detail["target_min"] is None:
        return False
    slack = plan_week_hours.ROUND_MIN * max(len(sessions), 1)
    return detail["target_min"] - detail["counted_min"] > slack


def _lower_hours(week: dict[str, Any], counted_min: float) -> None:
    """The week's hours down to ``counted_min``; the sports' targets in proportion."""
    new = round(counted_min / 60, 2)
    total = sum(week["sports"].values())
    if total > 0:
        cut = week["hours"] - new
        week["sports"] = {
            sport: round(max(0.0, hours - cut * hours / total), 2)
            for sport, hours in week["sports"].items()
        }
    week["hours"] = new


def _raise_to_minima(week: dict[str, Any], high: float) -> float:
    """Raise a built week's hours to what its counted sessions hold (#810) when their
    minimum is above the target; the sports' targets grow in proportion, so they still add up
    to the week's hours. Never above the athlete's maximum ``high`` while the sessions are
    within its rounding; above it, the hours follow the sessions and ``hours_cap_built``
    names the week. Returns the hours added."""
    detail = week["hours_detail"]
    new = round(detail["counted_min"] / 60, 2)
    slack = plan_week_hours.ROUND_MIN * max(len(week["sessions"]), 1) / 60
    if high < new <= high + slack:
        new = max(high, week["hours"])
    added = round(new - week["hours"], 2)
    total = sum(week["sports"].values())
    if total > 0:
        week["sports"] = {
            sport: round(hours + added * hours / total, 2)
            for sport, hours in week["sports"].items()
        }
    week["hours"] = new
    return added


def minima_note(above: list[tuple[str, float]]) -> dict[str, Any]:
    """One line for the weeks whose required sessions, each at the knowledge base's minimum,
    hold more than the week's hours (#810): those weeks' hours follow their sessions up. The
    most hours added and the weeks let the portal say it in English."""
    weeks = [d for d, _ in above]
    most = round(max(h for _, h in above), 1)
    return plan_texts.with_text({"kind": "minima", "weeks": weeks, "added": most})


def limits_note(below: dict[str, list[tuple[str, float]]]) -> dict[str, Any]:
    """One calm line for the weeks whose hours the sessions cannot hold (#290 F34): the
    sessions are at the KB's maximum (per session, or the long session's step per week), so
    the hours target is higher than they can hold. Per sport the most hours under target;
    nothing needs to be done. ``sports`` and ``weeks`` let the portal say it in English."""
    sports = {sport: round(max(m for _, m in rows) / 60, 1) for sport, rows in below.items()}
    weeks = sorted({d for rows in below.values() for d, _ in rows})
    return plan_texts.with_text({"kind": "limits", "sports": sports, "weeks": weeks})


# Mobility (#126) ------------------------------------------------------------------------------
# A setting like strength: on or off, sessions per week, minutes and placement. What the
# athlete did not choose comes from the workout method's [mobility] table, and so do the
# sessions (``mobility_*``). Mobility is light load: it is placed after the week's other
# sessions, never takes their place, never lands on a hard day (a session of load hard, or
# one of unknown load such as a fixed moment), a race day or a day off, and does not count
# against the week's hours.


def _light_used(choice: dict[str, Any], found: dict[str, Any], keys: tuple[str, ...]):
    """The values to use and the ones that come from the method. Fixed days without a
    chosen number: that many sessions (#268), unless a placement adds more."""
    used = {key: choice.get(key, found[key]) for key in keys}
    defaulted = [key for key in keys if key not in choice]
    days = choice.get("days") or []
    if days:
        used["days"] = list(days)
        if "per_week" not in choice:
            used["per_week"] = (
                max(len(days), int(found["per_week"])) if "placement" in choice else len(days)
            )
            defaulted = [k for k in defaulted if k != "per_week"]
        if "placement" not in choice and used["per_week"] <= len(days):
            defaulted = [k for k in defaulted if k != "placement"]
    return used, defaulted


def _mobility_plan(current: dict[str, Any], method: Any) -> tuple[dict | None, list[dict]]:
    """The mobility to place (values and templates in turn), and what the entry must say."""
    from vibesynergy.query import workout_method

    choice = current.get("mobility") or {}
    if not choice.get("on"):
        return None, []
    found = method.settings.get(workout_method.MOBILITY)
    sport = current.get("sport") or "run"
    missing = {"kind": "kb_rule_missing", "article": workout_method.SLUG}
    if not found:
        rule = "mobility"
        return None, [plan_texts.with_text({**missing, "rule": rule})]
    templates = [t for t in (found["rotation"].get(sport) or []) if method.has(t)]
    if not templates:
        rule = f"mobility.rotation.{sport}"
        return None, [plan_texts.with_text({**missing, "rule": rule})]
    # How often and when come from the method (#339): only on or off is chosen.
    used, defaulted = _light_used({}, found, MOBILITY_KEYS)
    notes = []
    if defaulted:
        notes.append(plan_texts.with_text({"kind": "mobility", **used, "from_method": defaulted}))
    return {**used, "templates": templates}, notes


def _mobility_days(
    monday: date, sessions: list[dict[str, Any]], current: dict[str, Any], mob: dict, blocked
) -> list[date]:
    """The days of the week for the mobility sessions, at most ``per_week``: the fixed days
    first (#268), then the days the placements allow (several combined: in their order),
    spread over the week. Never a race day or a day off; by placement never a hard day."""
    from vibesynergy.query.plan import family

    rest = set(rest_days(current))
    places = placements(mob["placement"])
    picked = _fixed_days(monday, mob, blocked)
    buckets: list[list[date]] = [[] for _ in places]
    others: list[date] = []
    for i in range(7):
        day = monday + timedelta(days=i)
        if day in blocked or day in picked:
            continue
        todays = [s for s in sessions if s["date"] == day.isoformat()]
        loads = {s.get("load") for s in todays}
        if "hard" in loads or (todays and None in loads):
            continue  # a hard day, or one whose load is unknown (a fixed moment)
        runs = any((family(s["sport"]) or s["sport"]) == "run" for s in todays)
        fits = {"after_easy": "easy" in loads, "before_run": runs}
        for k, placement in enumerate(places):
            if fits.get(placement):
                buckets[k].append(day)
                break
            if placement == "rest_day" and not todays:
                (buckets[k] if not rest or i in rest else others).append(day)
                break
    return sorted(picked + _fill(mob["per_week"] - len(picked), [*buckets, others]))


def _fixed_days(monday: date, setting: dict[str, Any], blocked) -> list[date]:
    """The chosen fixed weekdays of mobility or core (#268), at most ``per_week``; a race
    day or a day off is left out."""
    days = [monday + timedelta(days=d) for d in setting.get("days") or []]
    return [d for d in days if d not in blocked][: int(setting["per_week"])]


def _fill(n: int, pools: list[list[date]]) -> list[date]:
    """``n`` days from the pools in turn, each pool spread evenly."""
    out: list[date] = []
    for pool in pools:
        if n - len(out) <= 0:
            break
        out += _spread(pool, min(n - len(out), len(pool)))
    return out


def _spread(days: list[date], n: int) -> list[date]:
    """``n`` of the days, spread evenly over them."""
    return [days[round(k * len(days) / n)] for k in range(n)] if n else []


def light_short(kind: str, light: dict[str, Any], placed: list[int]) -> dict[str, Any]:
    """The method's frequency of mobility or core (``kind``; #339: not a choice) did not fit
    every week: the closest fit, named (#229). ``placed``: how many fitted in those weeks."""
    return plan_texts.with_text(
        {
            "kind": "setting",
            "setting": f"{kind}.per_week",
            "from_method": light["per_week"],
            "placement": light.get("placement"),
            "days": light.get("days"),
            "used": min(placed),
            "weeks": len(placed),
        }
    )


def _template_turn(monday: date, light: dict[str, Any], k: int) -> int:
    """Which template the week's ``k``-th light session takes: counted from the week itself,
    not from the sessions before it, so a change in one week (an absence, a race) leaves the
    templates of every other week as they were (#679 P05)."""
    per_week = int(light.get("per_week") or 1)
    turn = (monday.toordinal() // 7) * per_week + k
    count = len(light.get("templates") or ()) or 1
    # When the week's number and the rotation share a divisor, the week's first session would
    # always meet the same templates: each time round, the turns inside a group shift by one,
    # so a week with room for one session still gets every template over time.
    group = math.gcd(per_week, count)
    around = turn // math.lcm(per_week, count)
    return turn // group * group + (turn % group + around) % group


def _mobility_week(
    monday: date,
    sessions: list[dict[str, Any]],
    current: dict[str, Any],
    mob: dict[str, Any],
    blocked: set[date],
    method: Any,
    turn: int,
) -> tuple[list[dict[str, Any]], int]:
    """The week's mobility sessions from the method's templates in turn, and the next turn."""
    from vibesynergy.query import workout_library

    out = []
    for k, day in enumerate(_mobility_days(monday, sessions, current, mob, blocked)):
        template = mob["templates"][_template_turn(monday, mob, k) % len(mob["templates"])]
        turn += 1
        done = workout_library.render(template, method.lang, method, on=day, minutes=mob["minutes"])
        out.append(
            {
                "date": day.isoformat(),
                "sport": "mobility",
                "template": template,
                "name": done["name"],
                "minutes": round(done["seconds"] / 60),
                "description": done["text"],
                "params": done["params"],
                "load": done["load"],
                "easier": done["easier"],
                "placement": mob["placement"],
                "fixed_day": day.weekday() in (mob.get("days") or []),
            }
        )
    return out, turn


# Core and stability (#250) ----------------------------------------------------------------------
# A setting like mobility: on or off, sessions per week, minutes and placement, with what the
# athlete did not choose from the workout method's [core] table, and the sessions from its
# ``core_*`` templates. Core is light to moderate load: placed after the week's other sessions
# (and after mobility), never in place of one, never on a hard day (a strength session's day
# only with the placement ``with_strength``), a race day, a day off or the day of a fixed
# moment the method counts as core, and outside the week's hours. Each fixed core moment, and
# when the method says so (``strength_counts``) each strength session, stands for one of the
# week's core sessions.


def _core_plan(current: dict[str, Any], method: Any) -> tuple[dict | None, list[dict]]:
    """The core sessions to place (values, templates in turn and whether strength counts),
    and what the entry must say."""
    from vibesynergy.query import workout_method

    choice = current.get("core") or {}
    if not choice.get("on"):
        return None, []
    found = method.settings.get(workout_method.CORE)
    sport = current.get("sport") or "run"
    missing = {"kind": "kb_rule_missing", "article": workout_method.SLUG}
    if not found:
        rule = "core"
        return None, [plan_texts.with_text({**missing, "rule": rule})]
    templates = [
        t for t in (found["rotation"].get(sport) or []) if t.startswith("core_") and method.has(t)
    ]
    if not templates:
        rule = f"core.rotation.{sport}"
        return None, [plan_texts.with_text({**missing, "rule": rule})]
    # How often and when come from the method (#339): only on or off is chosen.
    used, defaulted = _light_used({}, found, CORE_KEYS)
    notes = []
    if defaulted:
        notes.append(plan_texts.with_text({"kind": "core", **used, "from_method": defaulted}))
    plan = {**used, "templates": templates, "strength_counts": found["strength_counts"]}
    return plan, notes


def _is_strength(session: dict[str, Any]) -> bool:
    """A strength session of the plan, or a fixed moment of a strength kind."""
    return session["sport"] == "strength" or _family(session) == "strength"


def _core_days(
    monday: date, sessions: list[dict[str, Any]], current: dict[str, Any], core: dict, blocked
) -> list[date]:
    """The days of the week for the core sessions, at most ``per_week``: the fixed days first
    (#268), then the days the placements allow (several combined: in their order), spread
    over the week. Never a hard day (a strength session's day only for ``with_strength``), a
    race day or a day off; a day that already has mobility only when no other day fits."""
    rest = set(rest_days(current))
    places = placements(core["placement"])
    picked = _fixed_days(monday, core, blocked)
    buckets: list[list[date]] = [[] for _ in places]
    others: list[date] = []
    later: list[date] = []  # fits, but the day has mobility already
    for i in range(7):
        day = monday + timedelta(days=i)
        if day in blocked or day in picked:
            continue
        here = [s for s in sessions if s["date"] == day.isoformat()]
        todays = [s for s in here if s["sport"] != "mobility"]
        strength = [s for s in todays if _is_strength(s)]
        hard = [
            s
            for s in todays
            if s.get("load") in ("hard", None) and not ("with_strength" in places and s in strength)
        ]
        if hard:
            continue  # a hard day, or one whose load is unknown
        fits = {
            "after_easy": "easy" in {s.get("load") for s in todays if s not in strength},
            "with_strength": bool(strength),
        }
        bucket = None
        for k, placement in enumerate(places):
            if fits.get(placement):
                bucket = buckets[k]
            elif placement == "rest_day" and not todays:
                bucket = buckets[k] if not rest or i in rest else others
            if bucket is not None:
                break
        if bucket is None:
            continue
        if len(here) > len(todays):
            bucket = later
        bucket.append(day)
    return sorted(picked + _fill(core["per_week"] - len(picked), [*buckets, others, later]))


def _core_week(
    monday: date,
    sessions: list[dict[str, Any]],
    current: dict[str, Any],
    core: dict[str, Any],
    blocked: set[date],
    method: Any,
    turn: int,
) -> tuple[list[dict[str, Any]], int]:
    """The week's core sessions from the method's templates in turn, and the next turn."""
    from vibesynergy.query import workout_library

    out = []
    for k, day in enumerate(_core_days(monday, sessions, current, core, blocked)):
        template = core["templates"][_template_turn(monday, core, k) % len(core["templates"])]
        turn += 1
        done = workout_library.render(
            template, method.lang, method, on=day, minutes=core["minutes"]
        )
        out.append(
            {
                "date": day.isoformat(),
                "sport": "core",
                "template": template,
                "name": done["name"],
                "minutes": round(done["seconds"] / 60),
                "description": done["text"],
                "params": done["params"],
                "load": done["load"],
                "easier": done["easier"],
                "placement": core["placement"],
                "fixed_day": day.weekday() in (core.get("days") or []),
            }
        )
    return out, turn


# Race blocks (#254) ----------------------------------------------------------------------------
# A B or C race in another sport gets a block of that sport (``race_blocks``): its sessions
# come from the sport method's roles (or the KB's templates without a method), take at most
# the KB's share of the week's hours from the main sport's easy volume, and keep the hard-day
# spacing with the main sport's key sessions.

_BLOCK_STD = {"maintain": "base", "sharpen": "build", "taper": "taper", "race": "taper"}


def _block_template(
    kb: dict[str, Any], sport: str, kind: str, std: str, plan: Any, method: Any, lacking: set[str]
) -> str | None:
    """The template for one of a block's sessions: the role the KB names for it, filled by
    the sport's method (or by ``[blocks.<sport>] templates`` without one)."""
    from vibesynergy.query import race_blocks, workout_library

    role = race_blocks.role_of(kb, sport, kind)
    if role is None:
        lacking.add(f"blocks.{sport}.roles.{kind}")
        return None

    def usable(template: str | None) -> bool:
        return (
            bool(template)
            and method.has(template)
            and workout_library.template(str(template), method) is not None
        )

    if plan is not None:
        found = plan.template(sport, [std], std, role)
        if usable(found):
            return found
    found = race_blocks.own_template(kb, sport, role)
    if usable(found):
        return found
    lacking.add(f"blocks.{sport}.templates.{role}")
    return None


def _block_week(
    monday: date,
    items: dict[str, dict[str, Any]],
    total: float,
    kb: dict[str, Any],
    plan: Any,
    method: Any,
    lacking: set[str],
    scale: float = 1.0,
    check: bool = True,
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, float], dict[str, float]]:
    """The block sessions of a week, rendered without a day yet, as (kind, session); the
    minutes per block sport; and per race the share of the cap it wanted (above 1: it did not
    fit). A block that does not fit the KB's share of the week's hours keeps its set-length
    sessions and shortens the others, then leaves out its easy ones, last first; an accepted
    risk builds the whole dose. ``scale``: in the season's recovery weeks the block's
    sessions shorten by the same share as the week (and ``check`` is off: the fit is judged
    on the load weeks)."""
    from vibesynergy.query import race_blocks, workout_library

    share = race_blocks.borrow_cap(kb)
    cap = share * total * 60 if share is not None else None
    if share is None and items:
        lacking.add("blocks.max_borrow_share")
    out: list[tuple[str, dict[str, Any]]] = []
    minutes: dict[str, float] = {}
    ratios: dict[str, float] = {}
    for sport, item in items.items():
        std = _BLOCK_STD[item["stage"]]
        rows: list[tuple[str, str, float | None]] = []
        for kind, wanted in item["sessions"]:
            template = _block_template(kb, sport, kind, std, plan, method, lacking)
            if template is None:
                continue
            takes = "minutes" in workout_library.defaults(template, method)
            rows.append((kind, template, wanted * scale if takes and wanted is not None else None))

        def build(
            rows: list[tuple[str, str, float | None]], factor: float, sport: str = sport
        ) -> list[Any]:
            return [
                (
                    kind,
                    _render(
                        monday,
                        0,
                        sport,
                        template,
                        {"minutes": max(20, int(round(w * factor / 5) * 5))} if w else {},
                        method,
                    ),
                )
                for kind, template, w in rows
            ]

        done = build(rows, 1.0)
        got = sum(s["minutes"] for _, s in done)
        mine = cap / max(len(items), 1) if cap is not None else None
        if check and mine is not None and got > mine and item["stage"] in ("maintain", "sharpen"):
            key = item["key"]
            ratios[key] = max(ratios.get(key, 1.0), got / mine if mine else math.inf)
        if mine is not None and got > mine and not item["accept"]:
            # Shorten the sessions that take minutes; then leave out easy ones, last first.
            fixed = sum(s["minutes"] for (k, s), r in zip(done, rows, strict=True) if r[2] is None)
            for _ in range(len(rows) + 1):
                flexible = [r for r in rows if r[2] is not None]
                left = mine - fixed
                if not flexible or left >= 20 * len(flexible):
                    break
                easy = [i for i, r in enumerate(rows) if r[0] == "maintenance"]
                if not easy:
                    break
                rows.pop(easy[-1])
            flexible = [r for r in rows if r[2] is not None]
            wanted_sum = sum(r[2] or 0 for r in flexible)
            factor = min(1.0, max(mine - fixed, 0) / wanted_sum) if wanted_sum else 1.0
            done = build(rows, factor)
            while done and sum(s["minutes"] for _, s in done) > mine + 5:
                drop = [i for i, (k, _) in enumerate(done) if k != "long"] or [len(done) - 1]
                done.pop(drop[-1])
        for _, session in done:
            session["block"] = item["key"]
            session["block_stage"] = item["stage"]
            if item["accept"]:
                session["block_accept"] = True
        out += done
        minutes[sport] = float(sum(s["minutes"] for _, s in done))
    return out, minutes, ratios


def _block_days(
    monday: date,
    block: list[tuple[str, dict[str, Any]]],
    found: list[dict[str, Any]],
    current: dict[str, Any],
    gap: int,
    last: dict[str, int],
    method: Any,
) -> list[dict[str, Any]]:
    """The block's sessions on days of the week: the hard one first, at least ``gap`` days
    from every hard session of the main sport (else it is eased); the long one on the day with
    the fewest sessions, late in the week; the easy ones spread over the quietest days. One
    block session a day, never on a rest day, and in race week only before the race."""
    rest = set(rest_days(current))
    count = [0] * 7
    hard: set[int] = set()
    for s in found:
        day = (date.fromisoformat(s["date"]) - monday).days
        if 0 <= day < 7:  # a hard day of the week before or after counts for the gap only
            count[day] += 1
        if s.get("load") == "hard" and not s.get("fixed") and s["sport"] not in _NOT_HARD:
            hard.add(day)
    used: dict[int, dict[str, Any]] = {}
    order = sorted(block, key=lambda b: {"specific": 0, "long": 1}.get(b[0], 2))
    for kind, session in order:
        limit = last.get(session["sport"], 6)
        days = [d for d in range(limit + 1) if d not in rest and d not in used]
        if not days:
            continue
        if session.get("load") == "hard":
            ok = [d for d in days if all(abs(d - h) >= max(gap, 1) for h in hard)]
            if ok or session.get("block_accept"):
                day = min(
                    ok or [d for d in days if d not in hard] or days, key=lambda d: (count[d], d)
                )
                hard.add(day)
            else:
                eased = _ease(session, method)
                if eased is None:
                    continue
                session = {**eased, "eased_for": "hard_days"}
                day = min(days, key=lambda d: (count[d], d))
        elif kind == "long":
            day = min(days, key=lambda d: (count[d], -d))
        else:
            day = min(
                days,
                key=lambda d: (count[d], -min([abs(d - u) for u in used] or [7]), d),
            )
        used[day] = {**session, "date": (monday + timedelta(days=day)).isoformat()}
    return [used[d] for d in sorted(used)]


def event_days(events: list[dict[str, Any]]) -> tuple[set[date], set[date]]:
    """The days an event makes calm (no key or hard session, no test) and the days it makes
    rest (no session), from each event's ``effect`` (``race_events.effect``: the KB article
    ``event-kinds``): its own days when its kind is a hard day (``hard_day``), and the day
    after its last day when ``day_after`` is ``easy`` (calm) or ``rest``. An event that
    blocks its days has no sessions there anyway (its day after still counts); a value the
    KB lacks does nothing."""
    calm: set[date] = set()
    rest: set[date] = set()
    for event in events:
        effect = event.get("effect") or {}
        first = event["date"]
        end = (event.get("extra") or {}).get("end")
        last = date.fromisoformat(end) - timedelta(days=1) if end else first
        if effect.get("hard_day") is True and not effect.get("blocks_day"):
            calm |= {first + timedelta(days=i) for i in range((last - first).days + 1)}
        after = last + timedelta(days=1)
        if effect.get("day_after") == "easy":
            calm.add(after)
        elif effect.get("day_after") == "rest":
            rest.add(after)
    return calm, rest


def _race_window(
    sessions: list[dict[str, Any]],
    days: set[date],
    method: Any,
    why: str = "race",
    stay: bool = False,
    roles: tuple[str, ...] = (*KEY_ROLES, "long", "brick", "test"),
) -> list[dict[str, Any]]:
    """The week with no long, key or brick session, no test and no hard session on ``days``
    (a race day and the easy days around a B or C race, ``[races.<P>] easy_days_before`` and
    ``easy_days_after``; #290 F22): each such session is marked for ``_relocate``, which puts
    it on another free day of the week; where none fits a key or hard session stays as its
    easier template, and a long session, a brick or a test goes. A brick is not moved apart
    from its ride: it goes. ``why``: ``race``, ``recovery`` (the days after a race, #290
    F32), ``off`` for a day that is not available or ``event`` (``event_days``, #424).
    ``stay`` (the week of a B race, #290 F30): nothing moves to another day, so the week
    loses volume instead of crowding its other days. ``roles``: the roles that may not be
    on ``days`` (besides hard sessions)."""
    out = []
    for s in sessions:
        if s.get("double_at") and date.fromisoformat(s["date"]) in days:
            # Kept as a second session next to a fixed moment (#339) only where its own day
            # allows it: on these days the race rules decide, as for any other session.
            s = s["was"]
        role = s.get("role")
        if (
            s.get("fixed")
            or s.get("was")
            or date.fromisoformat(s["date"]) not in days
            or not (role in roles or s.get("load") == "hard")
        ):
            out.append(s)
            continue
        eased = None if role in ("long", "brick", "test") else _ease(s, method)
        moved = _displaced(s, eased, why)
        if role == "brick" or stay:
            moved["stay"] = True
        if stay:
            moved["race_week"] = True
        out.append(moved)
    return out


def recovery_strength_off(kb: dict[str, Any], priority: Any) -> bool:
    """Whether the season method's ``[races.<P>] recovery_strength = false``: no strength
    training in the recovery days after a B or C race (#783)."""
    from vibesynergy.query import season_method

    rule = season_method.race_rule(kb, str(priority or "")) or {}
    return rule.get("recovery_strength") is False


def _recovery_strength(
    sessions: list[dict[str, Any]], days: set[date]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The week without strength on ``days`` (the recovery days after a race, #783), and
    what went: the session is not moved, the week gets lighter."""
    if not days:
        return sessions, []
    kept: list[dict[str, Any]] = []
    gone: list[dict[str, Any]] = []
    for s in sessions:
        if s["sport"] != "strength" or s.get("fixed") or date.fromisoformat(s["date"]) not in days:
            kept.append(s)
        elif s.get("was"):
            # Already looking for another day: it does not stay here as its easier template.
            kept.append({**s, "drop": True, "eased_for": "recovery"})
        else:
            gone.append(_problem(s, "dropped", "recovery"))
    return kept, gone


def _test_window(
    sessions: list[dict[str, Any]], days: set[date], why: str = "test_race"
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The week without a test on ``days`` (within ``[tests] race_buffer_days`` of a race,
    #735; ``why`` names another reason), and what went: the test waits for a later week."""
    kept: list[dict[str, Any]] = []
    gone: list[dict[str, Any]] = []
    for s in sessions:
        if s.get("role") == "test" and not s.get("fixed") and date.fromisoformat(s["date"]) in days:
            gone.append(_problem(s, "dropped", why))
        else:
            kept.append(s)
    return kept, gone


_GOAL_TIME = re.compile(r"^(\d+):(\d{2})(?::(\d{2}))?$")


def race_minutes(race: dict[str, Any], kb: dict[str, Any]) -> float | None:
    """How long a race takes, in minutes (#290 F31, F32): the athlete's goal time when he
    gave one, else its distance at the season method's ``[race_length] minutes_per_km`` for
    its sport. None when neither says it."""
    from vibesynergy.query import race_blocks

    extra = race.get("extra") if isinstance(race.get("extra"), dict) else {}
    goal = str((extra or {}).get("goal_time") or race.get("goal_time") or "")
    found = _GOAL_TIME.match(goal.strip())
    if found:
        return int(found.group(1)) * 60 + int(found.group(2)) + int(found.group(3) or 0) / 60
    km = race_blocks.race_km(race)
    table = kb.get("race_length") if isinstance(kb.get("race_length"), dict) else {}
    paces = (table or {}).get("minutes_per_km")
    sport = race_blocks.sport_of(race) or str(race.get("sport") or "").lower()
    pace = paces.get(sport) if isinstance(paces, dict) else None
    if km is None or isinstance(pace, bool) or not isinstance(pace, (int, float)) or pace <= 0:
        return None
    return km * float(pace)


def race_own_hours(
    races: list[dict[str, Any]], kb: dict[str, Any], target: float, lacking: set[str]
) -> tuple[float, float]:
    """(hours, minutes) of the races of one week that count in that week's hours (#734): each
    B or C race's estimated time (``race_minutes``) at the season method's ``[races.<P>]
    race_load_share``, together at most ``race_load_max_share`` of ``target`` (the week's hours
    before the race). Nothing without the rule (then it is named in ``lacking``) or without a
    race length (named too)."""
    from vibesynergy.query import season_method

    hours = 0.0
    raw = 0.0
    cap = 1.0
    for r in races:
        priority = r.get("priority") or ""
        if priority not in ("B", "C"):
            continue
        share = season_method.number(kb, "races", priority, "race_load_share")
        if share is None:
            lacking.add(f"races.{priority}.race_load_share")
            continue
        minutes = race_minutes(r, kb)
        if minutes is None:
            lacking.add("race_length.minutes_per_km")
            continue
        raw += minutes
        hours += minutes / 60 * share
        limit = season_method.number(kb, "races", priority, "race_load_max_share")
        cap = min(cap, limit) if limit is not None else cap
    return min(hours, max(target, 0.0) * cap), raw


def week_target(
    hours: float, races: list[dict[str, Any]], kb: dict[str, Any]
) -> tuple[float, float]:
    """(the week's hours before its races' own time, that time in hours) for a week whose
    sessions hold ``hours`` (#734): the inverse of ``race_own_hours`` for a stored week."""
    lacking: set[str] = set()
    own, _ = race_own_hours(races, kb, float("inf"), lacking)
    if own <= 0:
        return hours, 0.0
    from vibesynergy.query import season_method

    caps = [
        season_method.number(kb, "races", r.get("priority") or "", "race_load_max_share")
        for r in races
        if r.get("priority") in ("B", "C")
    ]
    cap = min([c for c in caps if c is not None] or [1.0])
    target = hours + own
    if own > target * cap and cap < 1.0:
        target = hours / (1 - cap)
        own = target * cap
    return target, own


# How far before the first new week a race can still ask for easy days in it.
RACE_BEHIND_DAYS = 21


def recovery_days(race: dict[str, Any], kb: dict[str, Any], lacking: set[str]) -> int | None:
    """The days after a B or C race without a test or a key or hard session (#290 F32):
    the season method's ``[races.<P>] recovery_days``, a list of rows ``{up_to_minutes,
    days}`` (the last without a limit) by how long the race takes (``race_minutes``; a
    race of unknown length takes the first row). None, with the rule in ``lacking``, when
    the KB does not have it: then only the race's easy days after it hold (as before)."""
    from vibesynergy.query import season_method

    priority = race.get("priority") or ""
    rule = season_method.race_rule(kb, priority) or {}
    rows = rule.get("recovery_days")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        lacking.add(f"races.{priority}.recovery_days")
        return None
    if race_minutes(race, kb) is None:
        lacking.add("race_length.minutes_per_km")
    minutes = race_minutes(race, kb) or 0.0
    for row in rows:
        limit = row.get("up_to_minutes")
        if not isinstance(limit, (int, float)) or minutes <= float(limit):
            days = row.get("days")
            return int(days) if isinstance(days, (int, float)) and days >= 0 else None
    days = rows[-1].get("days")
    return int(days) if isinstance(days, (int, float)) and days >= 0 else None


def _race_week_longs(
    sessions: list[dict[str, Any]],
    races: list[dict[str, Any]],
    kb: dict[str, Any],
    method: Any,
    lacking: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the week, problems) with its long sessions as a B or C race of the week asks (#290
    F30, F31): a long session of the race's sport goes when the race takes at least as long
    (the race is that week's long session); every other long session keeps the season
    method's ``[races.<P>] long_share`` of its minutes (0: it goes; the strictest race of
    the week counts). Without ``long_share`` the long sessions stay (as before) and the rule
    is named; a race of unknown length (``race_minutes``) is named too."""
    from vibesynergy.query import race_blocks, season_method

    if not races:
        return sessions, []
    shares = []
    for r in races:
        share = season_method.number(kb, "races", r["priority"], "long_share")
        if share is None:
            lacking.add(f"races.{r['priority']}.long_share")
        else:
            shares.append(min(share, 1.0))
    share = min(shares) if shares else None
    out: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    for s in sessions:
        if s.get("role") != "long" or s.get("fixed") or s.get("was"):
            out.append(s)
            continue
        fam = _family(s)
        own = [r for r in races if race_blocks.sport_of(r) == fam]
        if own and any(race_minutes(r, kb) is None for r in own):
            lacking.add("race_length.minutes_per_km")
        if any((race_minutes(r, kb) or 0) >= (s.get("minutes") or 0) for r in own):
            problems.append(_problem(s, "race_long", "race"))
            continue
        if share is None or share >= 1.0:
            out.append(s)
            continue
        wanted = int(round((s.get("minutes") or 0) * share / 5) * 5)
        if wanted <= 0 or "template" not in s:
            problems.append(_problem(s, "race_dropped", "race"))
            continue
        monday = _monday(date.fromisoformat(s["date"]))
        day = (date.fromisoformat(s["date"]) - monday).days
        done = _render(monday, day, s["sport"], s["template"], {"minutes": wanted}, method)
        out.append({**s, **done, "role": "long", "eased_for": "race"})
        problems.append(_problem(s, "race_shortened", "race"))
    return out, problems


def _b_race_week(
    sessions: list[dict[str, Any]],
    races: list[dict[str, Any]],
    kb: dict[str, Any],
    method: Any,
    lacking: set[str],
    b_days: list[date] | None = None,
) -> list[dict[str, Any]]:
    """The week of a B race is a race week (#730): per sport at most the season method's
    ``[races.B] sharpen_per_sport`` sharpening sessions (key sessions, hard sessions and tests;
    the earliest stay, the others become their easier template or go), and no hard strength
    session in the ``[races.B] heavy_strength_days`` before the race (its easier template, or
    gone). Those days can start in the week before: ``b_days`` are the season's B races.
    Without a rule the sessions stay and the rule is named."""
    from vibesynergy.query import season_method

    b = [r["date"] for r in races if r["priority"] == "B"]
    ahead = sorted({*b, *(b_days or ())})
    if not ahead:
        return sessions
    sharpen = season_method.number(kb, "races", "B", "sharpen_per_sport")
    stop = season_method.number(kb, "races", "B", "heavy_strength_days")
    if sharpen is None and b:
        lacking.add("races.B.sharpen_per_sport")
    if stop is None and b:
        lacking.add("races.B.heavy_strength_days")
    out: list[dict[str, Any]] = []
    seen: Counter[str] = Counter()
    for s in sorted(sessions, key=lambda x: x["date"]):
        day = date.fromisoformat(s["date"])
        family = _family(s) or s["sport"]
        if s.get("fixed") or s.get("was"):
            out.append(s)
            continue
        if s["sport"] == "strength":
            heavy = s.get("load") == "hard"
            if stop is None or not heavy or not any(0 <= (d - day).days <= stop for d in ahead):
                out.append(s)
                continue
        elif (
            sharpen is None
            or not b
            or s["sport"] in _NOT_HARD
            or s.get("eased_for")
            or not (s.get("role") in (*KEY_ROLES, "test") or s.get("load") == "hard")
        ):
            out.append(s)
            continue
        elif seen[family] < sharpen:
            seen[family] += 1
            out.append(s)
            continue
        eased = None if s.get("role") == "test" else _ease(s, method)
        if eased is not None:
            out.append({**eased, "eased_for": "race"} if eased is not s else s)
    return out


def _after_race_longs(
    sessions: list[dict[str, Any]],
    before: list[dict[str, Any]],
    kb: dict[str, Any],
    method: Any,
    lacking: set[str],
    priority: str = "B",
    now: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """A long session in the recovery week after a long B or C race keeps at most the season
    method's ``[races.<P>] recovery_week_long_share`` of the longest long session of its sport
    in the weeks before (#730, #783); in the season's first week that is what the athlete does
    ``now`` (``recent_start``). Without the rule it stays and the rule is named."""
    from vibesynergy.query import season_method

    share = season_method.number(kb, "races", priority, "recovery_week_long_share")
    if share is None:
        lacking.add(f"races.{priority}.recovery_week_long_share")
        return sessions
    longest: dict[str, float] = {} if before else dict(now or {})
    for w in before:
        for s in w["sessions"]:
            if s.get("role") == "long" and not s.get("fixed"):
                fam = _family(s) or s["sport"]
                longest[fam] = max(longest.get(fam, 0), s["minutes"])
    out = []
    for s in sessions:
        cap = int(round(longest.get(_family(s) or s["sport"], 0) * share / 5) * 5)
        if s.get("role") != "long" or s.get("fixed") or not cap or s["minutes"] <= cap:
            out.append(s)
            continue
        if "template" not in s:
            out.append(s)
            continue
        monday = _monday(date.fromisoformat(s["date"]))
        day = (date.fromisoformat(s["date"]) - monday).days
        done = _render(monday, day, s["sport"], s["template"], {"minutes": cap}, method)
        out.append({**s, **done, "role": "long", "eased_for": "race"})
    return out


LIGHT_SPORTS = ("strength", "mobility", "core")  # no part of a day's endurance load


# The kinds of session a race week can give up (``[races.B] give_up``).
GIVE_UP = frozenset(
    ("easy", "steady", "recovery", "long", "brick", "test", "key", "strength", "mobility", "core")
)


def _fit_b_race_weeks(
    weeks: list[dict[str, Any]],
    limits_of: dict[str, Any],
    moments: list[dict[str, Any]],
    current: dict[str, Any],
    method: Any = None,
    kb: dict[str, Any] | None = None,
    lacking: set[str] | None = None,
) -> None:
    """A B race's week loses volume and does not crowd a day (#290 F30, #810): while the
    sessions before the race are more than the week's hours, or a day holds more minutes or
    key sessions than a normal load day of the phase, a session goes, named. Which one is the
    method's: ``[races.B] give_up`` lists the kinds of session in the order they go
    (``GIVE_UP``; kinds in one list go together, the shortest first), a kind it does not list
    stays, and never a fixed moment. Without the rule nothing goes: the week says that it
    holds too much, and the rule is named (``lacking``)."""
    from vibesynergy.query import season_method

    found = (season_method.race_rule(kb or {}, "B") or {}).get("give_up")
    order = [
        {k for k in (row if isinstance(row, list) else [row]) if k in GIVE_UP}
        for row in (found if isinstance(found, list) else [])
    ]
    covers = plan_week_hours.covers_of(current)
    normal: dict[str, tuple[int, int]] = {}
    for w in weeks:
        if w["races"] or w["kind"] != "load":
            continue
        minutes: Counter = Counter()
        keys: Counter = Counter()
        for s in w["sessions"]:
            if not s.get("fixed") and s["sport"] not in LIGHT_SPORTS:
                minutes[s["date"]] += s["minutes"]
                keys[s["date"]] += s.get("role") in KEY_ROLES
        most = normal.get(w["phase"], (0, 0))
        normal[w["phase"]] = (
            max(most[0], max(minutes.values(), default=0)),
            max(most[1], max(keys.values(), default=0)),
        )

    def rank(s: dict[str, Any]) -> int | None:
        role = s.get("role")
        kind = (
            s["sport"]
            if s["sport"] in ("mobility", "core", "strength")
            else "key"
            if role in KEY_ROLES
            else role or "easy"
        )
        return next((i for i, kinds in enumerate(order) if kind in kinds), None)

    for w in weeks:
        races = [r["date"] for r in w["races"] if r.get("priority") == "B"]
        if not races:
            continue
        first = min(races)
        sessions = list(w["sessions"])
        changed = False

        def drop(
            found: list[dict[str, Any]],
            w: dict[str, Any] = w,
            sessions: list[dict[str, Any]] = sessions,
        ) -> bool:
            mine = [
                (at, s["minutes"], i)
                for i, s in enumerate(found)
                if not s.get("fixed") and not s.get("was") and (at := rank(s)) is not None
            ]
            if not mine:
                w["crowded"] = not order
                return False
            gone = found[min(mine)[2]]
            sessions.remove(gone)
            why = "hours" if gone["sport"] == "strength" else "race"
            kind = "dropped" if gone["sport"] == "strength" else "race_dropped"
            w["checks"] = [*w["checks"], _problem(gone, kind, why)]
            return True

        while True:
            before = [
                s
                for s in sessions
                if s["date"] < first and plan_week_hours.counts(s, moments, covers)
            ]
            if sum(s["minutes"] for s in before) <= w["hours"] * 60 + 5 * max(len(before), 1):
                break
            if not drop(before):
                break
        most = normal.get(w["phase"])
        for day in sorted({s["date"] for s in sessions}):
            while most is not None:
                mine = [
                    s
                    for s in sessions
                    if s["date"] == day and not s.get("fixed") and s["sport"] not in LIGHT_SPORTS
                ]
                heavy = sum(s["minutes"] for s in mine) > most[0] + 5
                many = sum(s.get("role") in KEY_ROLES and not s.get("eased_for") for s in mine)
                if heavy and len(mine) == 1 and not order:
                    w["crowded"] = True
                    break
                if (
                    order
                    and heavy
                    and len(mine) == 1
                    and _shorten(sessions, mine[0], most[0], method)
                ):
                    w["checks"] = [*w["checks"], _problem(mine[0], "race_eased", "race")]
                    changed = True
                    break
                if not (heavy or many > max(most[1], 1)) or len(mine) < 2 or not drop(mine):
                    break
        if w.pop("crowded", False):
            if lacking is not None:
                lacking.add("races.B.give_up")
            crowd = {"kind": "race_crowded", "sport": "", "role": None, "why": "race"}
            w["checks"] = [*w["checks"], {**crowd, "date": w["start"], "name": ""}]
        if changed or len(sessions) < len(w["sessions"]):
            w["sessions"] = sessions
            w["hours_detail"] = plan_week_hours.week_hours(
                w["hours"], sessions, limits_of.get(w["start"]), moments, covers
            )


def _fit_left_out(
    weeks: list[dict[str, Any]],
    limits_of: dict[str, Any],
    moments: list[dict[str, Any]],
    current: dict[str, Any],
    method: Any = None,
    kb: dict[str, Any] | None = None,
) -> None:
    """Of the swims left out for want of a pool (#256), keep for later what the week of a B
    race has room for (``_fit_b_race_weeks``), as a build with a pool gives it."""
    if not any(w["left_out"] and w["races"] for w in weeks):
        return
    whole = []
    for w in weeks:
        out = w["left_out"]
        sessions = sorted([*w["sessions"], *out], key=lambda s: (s["date"], s["sport"]))
        hours = w["hours"] + sum(s["minutes"] for s in out) / 60
        whole.append({**w, "sessions": sessions, "hours": hours})
    _fit_b_race_weeks(whole, limits_of, moments, current, method, kb)
    for w, full in zip(weeks, whole, strict=True):
        days = {s["date"] for s in w["left_out"]}
        w["left_out"] = [
            s
            for s in full["sessions"]
            if s["sport"] == "swim" and s["date"] in days and s not in w["sessions"]
        ]


def _shorten(sessions: list[dict[str, Any]], s: dict[str, Any], minutes: int, method: Any) -> bool:
    """Put a version of ``s`` of at most ``minutes`` in its place in ``sessions``; False
    when its template cannot be made that short."""
    from vibesynergy.query import workout_library

    template = s.get("template")
    if s.get("was") or not template or not workout_library.sizable(template, method):
        return False
    monday = _monday(date.fromisoformat(s["date"]))
    day = (date.fromisoformat(s["date"]) - monday).days
    done = _render(monday, day, s["sport"], template, {"minutes": minutes // 5 * 5}, method)
    if done["minutes"] > minutes + plan_week_hours.ROUND_MIN:
        return False
    sessions[sessions.index(s)] = {**s, **done, "eased_for": "race"}
    return True


def _problem(s: dict[str, Any], kind: str, why: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "sport": _family(s),
        "role": s.get("role"),
        "date": s["date"],
        "why": why,
        "name": s["name"],
    }


def _near_race(day: date, side: list[dict[str, Any]], kb: dict[str, Any]) -> bool:
    """Is the day among the easy days around a B or C race (KB season method)?"""
    return any(
        -_easy_window(kb, r["priority"])[0]
        <= (day - r["date"]).days
        <= _easy_window(kb, r["priority"])[1]
        for r in side
    )


def _build_week(
    monday: date,
    w: dict[str, Any],
    minutes: dict[str, float],
    current: dict[str, Any],
    method: Any,
    pattern: dict[str, Any],
    fresh: set[str],
    specs: list[Any] | None,
    limit: Limit | None,
    block: list[Any],
    gap: int,
    race_day: dict[str, int],
    doubles: bool,
    counted: dict[str, float] | None = None,
    arrange: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
    grow: Grow | None = None,
    avoid: set[int] | frozenset[int] = frozenset(),
    room: float = 0.0,
    fill: bool = False,
    ladder: tuple[int, dict[str, Any]] = (0, {}),
    no_strength: frozenset[int] = frozenset(),
    long_free: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """One week's sessions from its specs, with the race block, the athlete's day
    preferences (``arrange``, #270) and the fixed moments (the strength days are the
    method's, #339); the fixed moments' effect with what ``_sessions`` found (``info``: specs,
    minutes below the hours, missing limits)."""
    info: dict[str, Any] = {}
    found = _sessions(
        monday,
        w["phase"],
        w["kind"],
        minutes,
        current,
        method,
        pattern,
        counted,
        fresh,
        specs,
        limit,
        info,
        grow,
        avoid,
        room,
        fill,
        ladder,
        no_strength,
        long_free,
    )
    if block:
        found = sorted(
            found + _block_days(monday, block, found, current, gap, race_day, method),
            key=lambda s: (s["date"], s["sport"]),
        )
    if arrange is not None:
        found = arrange(found)
    placed, effect = _place(monday, w["kind"], found, current, method, doubles)
    return placed, {**effect, "info": info}


def _refuse_unfit(
    engine: Any, current: dict[str, Any], plan: Any, notes: list[dict[str, Any]]
) -> None:
    """Refuse a method that cannot fill the goal (#801), the same way in every entry point
    (the form, preview and MCP check it as ``choice_problems``; the draft and the audit end
    here): an id the knowledge base does not have, a sport method that cannot fill its sport,
    and a goal with a sport no method fills (a swim method for a triathlon)."""
    from vibesynergy.query import plan_methods

    ident = current.get("method") or plan_methods.BUILTIN
    if plan is None:
        if ident != plan_methods.BUILTIN and plan_methods.get(engine, ident) is None:
            raise InputError(
                "The method {method} is not in the knowledge base; choose another method.",
                method=ident,
            )
        return
    standing_in = {k: m.id for k, m in plan.sport_methods.items()}
    found = plan_methods.season_gaps(
        plan.defn, plan_methods.definitions(engine), current, standing_in
    )
    for plan_sport, other in found["mixes"]:
        raise InputError(
            "The method {method} cannot fill {sport}; choose another sport method.",
            method=other,
            sport=plan_sport,
        )
    if found["gaps"]:
        raise InputError(
            "{method} cannot plan this whole goal: it has no sessions for {sports}. "
            "Choose another method.",
            method=plan.name(),
            sports=", ".join(found["gaps"]),
        )


def _season(
    engine: Any,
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
) -> dict[str, Any]:
    """The whole season from next Monday, week by week, with a session for every day the
    pattern trains. Nothing is written. ``from_day`` (a replan, #824): when it is later than
    next Monday and the build goes on from the recent training, the season starts in its week,
    so the rhythm and the phases continue from the weeks before it that stay as stored
    (``recent_start`` walks back from there). Without recent training the build is the same
    from any day, so a replan changes nothing it need not.

    Behind a switch that is off (``template_season``) a plan template is asked first: it gives
    the season, or the reasons why no template fits, and then the weeks are calculated here.
    ``limit``: a limit of the athlete asks for this build; ``partial``: only a part of it is
    stored; ``lighter``: the athlete chose the weeks that follow on what was done, also when
    the goal is then out of reach; ``own``: the athlete asks for it by a setting;
    ``picked``: that setting is the builder itself; ``release_agreed``: as in ``merge``."""
    from vibesynergy.query import template_season

    asked = template_season.answer(
        engine,
        data_dir,
        today,
        from_day,
        limit=limit,
        partial=partial,
        lighter=lighter,
        own=own,
        picked=picked,
        release_agreed=release_agreed,
    )
    if asked.season is not None:
        return asked.season
    found = _season_weeks(engine, data_dir, today, from_day)
    found["notes"].extend(asked.notes)
    if asked.record is not None:
        found[template_season.RECORD] = asked.record
    if asked.outlook is not None:
        found[template_season.NO_OUTLOOK] = asked.outlook
    return found


def _season_weeks(
    engine: Any, data_dir: Any, today: date, from_day: date | None = None
) -> dict[str, Any]:
    """The season by the week calculation (``_season``)."""
    found = _season_at(engine, data_dir, today, None)
    if from_day is None or not (found.get("start_point") or {}).get("used"):
        return found
    start = date.fromisoformat(found["start"])
    if _monday(from_day) <= start or not found["weeks"]:
        return found
    if _monday(from_day) > date.fromisoformat(found["weeks"][-1]["start"]):
        return found
    return _season_at(engine, data_dir, today, _monday(from_day))


# How many weeks per sport the builder tries for a longest session that came out too short.
_REACH_TRIES = 3


def _season_at(engine: Any, data_dir: Any, today: date, begin_at: date | None) -> dict[str, Any]:
    """The season from ``begin_at`` (``_season_once``), whole where the hours and the limits
    allow it: a sport whose longest session stays below what the goal asks (``plan_goal``) is
    built again with that length asked of its longest week, the next longest when that does
    not help. The other sessions of the sport give the minutes. Only a build that comes
    closer to the goal, and no other sport further from it, is taken."""
    from vibesynergy.query import plan_goal

    found = _season_once(engine, data_dir, today, begin_at, {})
    asked: dict[tuple[str, str], float] = {}
    for gap in list(found["goal"]["gaps"]):
        if gap["what"] != plan_goal.LONG:
            continue
        sport = gap["sport"]
        for _minutes, monday in plan_goal.longest(found["weeks"], sport)[:_REACH_TRIES]:
            more = {**asked, (sport, monday): found["goal"]["asks"][sport]}
            tried = _season_once(engine, data_dir, today, begin_at, more)
            if _closer(tried["goal"]["gaps"], found["goal"]["gaps"]):
                found, asked = tried, more
            if not any(g["sport"] == sport for g in found["goal"]["gaps"]):
                break
    return found


_HOURS_TRIES = 10  # hours above the athlete's maximum that are looked at
_HOURS_TOP = 30


def enough_hours(
    engine: Any, data_dir: Any, today: date, begin_at: date | None
) -> dict[str, float] | None:
    """The fewest weekly hours, in whole hours above the athlete's own, with which the season
    holds what the goal asks (``plan_goal``), the spread between least and most kept; None when
    no number looked at is enough. The builder that would make the plan is asked: a plan
    template first, as ``_season`` does. Read only: a way out to name, never a setting to
    change."""
    from vibesynergy.query import limits, plan_goal, template_season

    now = settings(engine, data_dir, today)["settings"]
    chosen = chosen_settings(data_dir)
    high = high_hours(now)
    spread = max(high - float(now.get("hours_min") or high), 0.0)
    paused = limits.paused_sports(limits.active_rows(engine), today)

    def whole(top: float) -> bool:
        with pending({**chosen, "hours_min": top - spread, "hours_max": top}):
            try:
                made = template_season.answer(engine, data_dir, today, begin_at).season
                made = made or _season_at(engine, data_dir, today, begin_at)
                found = made["goal"]["gaps"]
            except ValueError:
                return False
        return not plan_goal.unpaused(found, paused)

    tops = [math.floor(high) + n for n in range(1, _HOURS_TRIES + 1)]
    tops = [float(top) for top in tops if top <= _HOURS_TOP]
    # Halved, not counted up: every step builds whole seasons and the athlete waits for it.
    enough = next((n for n in (len(tops) - 1, len(tops) // 2) if n >= 0 and whole(tops[n])), None)
    if enough is None:
        return None
    short = -1  # the last step known to be too few; -1 is the athlete's own maximum
    while enough - short > 1:
        middle = (enough + short) // 2
        if whole(tops[middle]):
            enough = middle
        else:
            short = middle
    return {"low": tops[enough] - spread, "high": tops[enough]}


def _closer(new: list[dict[str, Any]], old: list[dict[str, Any]]) -> bool:
    """Whether ``new`` lacks less than ``old`` and nothing more than it did."""
    from vibesynergy.query import plan_goal

    before = {(g["what"], g["sport"]): g["reached"] for g in old}
    for g in new:
        had = before.get((g["what"], g["sport"]))
        if had is None or g["reached"] < had:
            return False
    return plan_goal.lack(new) < plan_goal.lack(old)


def _season_once(
    engine: Any,
    data_dir: Any,
    today: date,
    begin_at: date | None,
    reach: dict[tuple[str, str], float],
) -> dict[str, Any]:
    """``_season`` from ``begin_at`` (a Monday after next Monday), else from next Monday.
    ``reach``: the least minutes asked of a sport's long session in the week of a Monday."""
    from vibesynergy.query import (
        brick_pairs,
        plan_changes,
        plan_custom_distance,
        plan_goal,
        plan_methods,
        plan_preferences,
        race_blocks,
        race_formats,
        recent_start,
        season_method,
        workout_method,
    )
    from vibesynergy.query import limits as athlete_limits
    from vibesynergy.query import races as own_races

    info = settings(engine, data_dir, today)
    current = info["settings"]
    # The kilometres of a custom distance pick its band (#802); a goal beyond them is refused.
    current, custom = plan_custom_distance.read(race_formats.load(engine), current)
    race = _race_date(current, info["races"])
    if over := plan_blocks.no_weeks(current):
        raise over
    if (current.get("goal") or {}).get("none"):
        # A plan without a race (#339, #287) is made by the AI coach from the method's
        # article; this builder only builds towards a race.
        raise InputError("no main race: ask the AI coach in the chat for a plan without a race")
    if race is None or race <= today:
        raise InputError(
            "Choose a race in the future first. For a plan without a race, ask your AI coach "
            "or take a ready-made plan."
        )
    goal_name = _race_name(current, info["races"])
    start = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    if begin_at is not None:
        start = max(start, begin_at)
    upcoming = [r for r in own_races.rows(engine, today, since=start) if r["date"] >= start]
    kb = season_method.load(engine)
    # The workouts are written in the plan's language (#273).
    lang = plan_changes.plan_language(data_dir)
    method = replace(
        workout_method.load(engine), lang=lang, equipment=current.get("equipment") or {}
    )
    from vibesynergy.query import standing_agreements

    method = standing_agreements.with_choice(engine, method, current.get("agreements"))
    # The athlete's limits (#332): a paused sport's sessions and excluded exercises go.
    limit_rows = athlete_limits.active_rows(engine)
    limit_counts: dict[str, dict[str, int]] = {}
    split = _split(current)  # the season's sports; their shares once the method is known
    # A sport with a race block (#254) gets the sport method the athlete chose, the one the
    # main method names, or the KB's suggestion; the settings themselves stay as they are.
    with_blocks = dict(current)
    chosen_methods = dict(current.get("sport_methods") or {})
    for r in upcoming:
        sport = race_blocks.sport_of(r)
        if (
            sport is not None
            and sport not in split
            and sport not in chosen_methods
            and r.get("priority") in ("B", "C")
            and race_blocks.wanted(current, sport)
        ):
            suggested = race_blocks.suggested_method(engine, current, sport, kb)
            if suggested:
                chosen_methods[sport] = suggested
    with_blocks["sport_methods"] = chosen_methods
    # The training method from the KB drives the season (#253); None: the builder of before
    # (Friel without its article, or a method that is not complete, named in the notes).
    plan, method_notes = plan_methods.season_plan(engine, with_blocks, method)
    _refuse_unfit(engine, current, plan, method_notes)
    if plan is not None:
        kb = method_kb(kb, plan)
    split = _split(current, kb, plan)
    # Build on the recent training (#251): where the athlete is, or None to build from the
    # settings alone (the setting off, a KB rule missing, or nothing done to build on).
    begin, start_point, recent_notes = recent_start.start_point(
        engine,
        current,
        kb,
        today,
        start,
        list(split),
        rhythm_in={plan.maps_to(p) for p in plan.rhythm.get("recovery_in") or []}
        if plan is not None
        else None,
    )
    frame, notes, values = _segments(race, goal_name, upcoming, start, current, kb, begin, plan)
    notes = method_notes + recent_notes + notes
    notes.insert(0, goal_note(current, custom, plan))
    if not frame:
        raise too_close()
    if len(frame) > MAX_PLAN_WEEKS:
        raise InputError(
            "The race is more than two years away. A plan covers at most {weeks} weeks: "
            "choose a race within two years.",
            weeks=MAX_PLAN_WEEKS,
        )
    segment = 0
    for i, w in enumerate(frame):
        after = frame[i + 1] if i + 1 < len(frame) else None
        w["phase_end"] = after is None or after.get("method_phase") != w.get("method_phase")
        w["segment"] = segment  # the weeks up to one anchor race (#285: ``grow_target``)
        segment += 1 if w.get("race") else 0
    if plan is not None:
        min_weeks = (plan.data.get("season") or {}).get("min_weeks")
        if isinstance(min_weeks, int) and len(frame) < min_weeks:
            notes.append(
                plan_texts.with_text(
                    {
                        "kind": "method",
                        "name": plan.name(),
                        "weeks": len(frame),
                        "min_weeks": min_weeks,
                    }
                )
            )
        else:
            notes += _band_notes(frame, plan)
    tested: dict[str, int] = {}
    streak = 0  # days in a row with endurance training at the end of the week before (#785)
    lacking: set[str] = set()
    no_tests = (begin or {}).get("no_tests") or {}
    end = frame[-1]["monday"] + timedelta(days=6) if frame else start
    events = own_races.event_rows(engine, start, end)
    off: set[date] = set()
    for event in events:
        if season_method.trains_on(kb, event.get("event_kind") or ""):
            continue
        first = event["date"]
        last = date.fromisoformat(event["extra"]["end"]) - timedelta(days=1)
        off |= {first + timedelta(days=i) for i in range((last - first).days + 1)}
    # What each event kind does to the days around it (#424), from the KB article
    # ``event-kinds``: no hard session on an event's hard day, an easy day or rest after it.
    event_calm, event_rest = event_days(events)
    off |= event_rest
    race_days = _race_days(upcoming) | {race}
    mobility, mobility_notes = _mobility_plan(current, method)
    notes += mobility_notes
    core, core_notes = _core_plan(current, method)
    notes += core_notes
    turn = core_turn = 0
    short: list[int] = []  # mobility sessions that fitted, in weeks where fewer did
    core_short: list[int] = []  # the same for core and stability (#250)
    last_race = frame_end(frame)
    side = [r for r in upcoming if r.get("priority") in ("B", "C") and r["date"] != last_race]
    missing = {n.get("rule") for n in notes}
    for r in side:
        if season_method.race_rule(kb, r["priority"]) is None:
            rule = f"races.{r['priority']}"
            if rule not in missing:
                notes.append({"kind": "kb_rule_missing", "rule": rule})
                missing.add(rule)
    # Race blocks for B and C races in another sport (#254).
    blocks = race_blocks.layout(
        kb, current, [r for r in upcoming if r.get("priority") in ("B", "C")], frame, set(split)
    )
    for note in blocks["notes"]:
        if note.get("kind") != "kb_rule_missing" or note.get("rule") not in missing:
            notes.append(note)
            missing.add(note.get("rule"))
    gap = plan.min_gap_days if plan is not None else 0
    if blocks["blocks"] and not gap:
        found_gap = race_blocks.hard_gap_days(kb)
        if found_gap is None and plan is None:
            notes.append({"kind": "kb_rule_missing", "rule": "blocks.hard_gap_days"})
        gap = found_gap or 1
    by_key = {b["key"]: b for b in blocks["blocks"]}
    block_lacking: set[str] = set()
    # Complete weeks (#268): the KB's session limits, two sessions a day or not, and what the
    # entry names afterwards.
    limit_rules = limits_table(kb, plan)
    distance = current.get("distance")
    # Two sessions on one day belong to the method (#339): only where it allows them, and
    # ``_relocate`` makes one only when no other day has room.
    doubles = plan is None or plan.doubles()
    relocated = 0
    below: dict[str, list[tuple[str, float]]] = {}
    above: list[tuple[str, float]] = []  # weeks raised to their sessions' minimum (#810)
    limits_of: dict[str, Any] = {}  # per built week its session limits (_fit_b_race_weeks)
    limits_missing: set[str] = set()
    # The athlete's day preferences (#270, #335): soft, named when not met.
    prefs = plan_preferences.stored(current)
    tally = plan_preferences.Tally()
    # Day choices that contradict each other are named, as the form warns (#290 F19).
    notes += plan_preferences.conflict_notes(prefs, tuple(split), rest_days(current))
    across, strength_counts = _hard_rule(plan)
    # The long sessions start from what the athlete does now and grow in steps (#290 F20).
    longs = LongSessions(
        limit_rules,
        distance,
        frame,
        plan,
        (begin or {}).get("longest"),
        custom.scale if custom is not None else None,
    )
    # Tests (#290 F9, F18, F21): the weeks between two tests of a sport, counted from the
    # athlete's last real test too, and the method's last days without strength.
    gaps: dict[str, int] = {}
    test_missing: set[str] = set()
    if plan is not None and current.get("tests"):
        for sport in split:
            found_test = plan.tests(sport)
            if found_test is not None:
                gaps[sport], lacks = test_gap(kb, found_test)
                if lacks:
                    test_missing.add("recent.test_fresh_weeks")
        for sport, day in recent_start.last_tests(engine).items():
            if sport in gaps:
                tested[sport] = (day - start).days // 7
    # The KB's test rules (#735): the days around a race without a test, the most tests of a
    # recovery week, and the weeks after which a sport with key sessions in % of its threshold
    # is retested; what it lacks is named.
    test_kb = test_rules_kb(kb)
    if plan is not None and current.get("tests") and gaps:
        for key, value in test_kb.items():
            if value is None and key not in ("retest_late_weeks", "long_free_days"):
                test_missing.add(f"tests.{key}")
    percent_sports: set[str] = set()
    # A sport does not start far below its recent average (#732): the KB's ``[recent]
    # sport_floor`` times the sport's recent minutes, over the first ``sport_floor_weeks``
    # load weeks; what the hours cannot give is named.
    floor_rule = _floor_rule(kb) if (start_point or {}).get("used") else None
    recent_sports = {
        k: float(v) * 60 for k, v in ((start_point or {}).get("sports") or {}).items() if v
    }
    floor_seen = 0
    floor_short: set[str] = set()
    a_races = {race} | {r["date"] for r in upcoming if r.get("priority") == "A"}
    stop = strength_stop(plan, values.get("strength"))
    # The days after a B or C race without a test or a key or hard session (#290 F32), and
    # the race rules the KB lacks (named once).
    race_lacking: set[str] = set()
    recovering: set[date] = set()
    no_strength: set[date] = set()  # recovery days without strength (#783)
    # A B or C race just before the first new week: its recovery days and the days without a
    # test run on into the season, also when its own week stays as it is stored.
    before = own_races.rows(
        engine, today, since=start - timedelta(days=RACE_BEHIND_DAYS), until=start
    )
    before = [r for r in before if r["date"] < start]
    for r in [*(r for r in before if r.get("priority") in ("B", "C")), *side]:
        n = recovery_days(r, kb, race_lacking)
        days = {r["date"] + timedelta(days=k) for k in range(1, (n or 0) + 1)}
        recovering |= days
        if recovery_strength_off(kb, r.get("priority")):
            no_strength |= days
    # Where a hard session moved for an event may not land either (#424).
    calm_days = recovering | event_calm
    sim_calm = _sim_calm(engine, kb, start)
    # No test within the KB's days of a race, before or after (#735).
    buffer_days = test_kb["race_buffer_days"]
    test_calm: set[date] = (
        {
            d + timedelta(days=k)
            for d in race_days | _race_days(before)
            for k in range(-buffer_days, buffer_days + 1)
        }
        if buffer_days
        else set()
    )
    # The long brick pairs of a full-distance triathlon (BRICK-2, #829).
    pair_rule = (
        brick_pairs.rule(kb, str(current.get("distance")))
        if current.get("sport") == "triathlon" and current.get("distance")
        else None
    )
    pairs = brick_pairs.Planner(pair_rule, race, frame, race_days - {race}) if pair_rule else None
    for i, w in enumerate(frame):
        for sport in split:
            least = reach.get((sport, w["monday"].isoformat()))
            if least is not None:
                longs.raise_target(sport, "long", i, least)
    if pairs is not None and pair_rule is not None:
        for i, w in enumerate(frame):
            if w["monday"] in pairs.targets:
                longs.raise_target("ride", "long", i, pair_rule["ride_min"])
    weeks = []
    for w in frame:
        monday = w["monday"]
        total = w["hours"]
        sunday = monday + timedelta(days=6)
        in_week = [r for r in side if monday <= r["date"] <= sunday]
        week_races = {d for d in race_days if monday <= d <= sunday}
        race_iso = {d.isoformat() for d in week_races}
        room, lacks_room = test_room(plan, w, len({r["date"] for r in in_week}))
        retest_after = test_kb["retest_weeks"]
        retest = frozenset(
            sport
            for sport in gaps
            if retest_after
            and sport in percent_sports
            and frame.index(w) - tested.get(sport, 0) >= retest_after
        )
        per_recovery = test_kb["per_recovery_week"]
        test_rules = TestRules(
            gaps,
            room,
            frozenset(
                d
                for d in range(7)
                if stop is not None
                and any(0 <= (a - (monday + timedelta(days=d))).days <= stop for a in a_races)
            ),
            strength=values.get("strength"),
            cap=per_recovery if w["kind"] == "recovery" else None,
            retest=retest,
            long_free=test_kb["long_free_days"],
        )
        for r in in_week:
            share = season_method.number(kb, "races", r["priority"], "week_hours_share")
            if share is not None:
                total = _round_quarter(total * share)
        # The races' own time counts in their week (#734): the other sessions get the rest.
        own_hours, _own_minutes = race_own_hours(in_week, kb, total, race_lacking)
        total = max(_round_quarter(total - own_hours), 0.0)
        items = blocks["weeks"][frame.index(w)]
        block, block_minutes, ratios = _block_week(
            monday,
            items,
            total,
            kb,
            plan,
            method,
            block_lacking,
            values["recovery_share"] if w["kind"] == "recovery" else 1.0,
            w["kind"] == "load",
        )
        for key, ratio in ratios.items():
            b = by_key[key]
            b["needed_ratio"] = max(b["needed_ratio"], ratio)
            if ratio > 1.0:
                b["fits"] = False
        for sport, m in block_minutes.items():
            b = by_key[items[sport]["key"]]
            b["borrowed_hours"] = max(b["borrowed_hours"], _round_quarter(m / 60))
        main_minutes = max(total * 60 - sum(block_minutes.values()), 0)
        minutes = {sport: main_minutes * share for sport, share in split.items()}
        if floor_rule is not None and w["kind"] == "load" and w.get("segment") == 0:
            if floor_seen < floor_rule[1]:
                minutes, lacking_floor = _sport_floor(minutes, recent_sports, floor_rule[0])
                floor_short |= lacking_floor
            floor_seen += 1
        # Block sports end with their race: in race week only the days before it.
        race_day = {
            sport: (item["race"]["date"] - monday).days - 1
            for sport, item in items.items()
            if item["stage"] == "race"
        }
        # A sport tested recently gets no new test yet (#251).
        fresh = {sport for sport, until in no_tests.items() if monday < until}
        # No FTP test in a week without what measures power, no swim test without a pool (#256).
        no_test = {}
        for sport in ("ride", "swim"):
            mine = (plan.tests(sport) or {}).get("template") if plan else TESTS[sport][1]
            no_test[sport] = _no_test(monday, method, mine or "")
            if len(no_test[sport]) == 7:
                fresh.add(sport)
        specs = None
        if plan is not None:
            specs, gone = _method_specs(
                w,
                minutes,
                current,
                plan,
                method,
                fresh,
                tested,
                frame.index(w),
                test_rules,
                (values.get("pattern") or {}).get("_open_water"),
            )
            lacking.update(gone)
            if lacks_room and test_rules.waited:
                test_missing.add("hard_days.recovery_tests")
        # The KB's limits of one session this week (#268).
        keys = week_keys(w, plan)

        limit = WeekLimits(limit_rules, keys, distance) if limit_rules is not None else None
        # The least and the most minutes of a growing session this week (#285, #290 F20).
        grow = longs.week(frame.index(w))
        # What could not stay on its day goes to the best other free day (#268); the
        # preferences (#270) keep off these days too.
        blocked = off | race_days
        blocked |= {
            d for d in (monday + timedelta(days=i) for i in range(7)) if _near_race(d, side, kb)
        }
        # A test is not on those days nor on the day before a race (#290 F10), nor in the
        # recovery after one (#290 F32).
        avoid = frozenset(
            i
            for i in range(7)
            if monday + timedelta(days=i) in blocked | calm_days | test_calm | sim_calm
            or monday + timedelta(days=i + 1) in race_days
        )
        # The week of a B race loses volume (#290 F30): what cannot be on its day because of
        # the race stays there (eased) or goes; nothing crowds the other days.
        b_week = any(r["priority"] == "B" for r in in_week)
        week_days = {monday + timedelta(days=i) for i in range(7)}
        arrange = None
        if prefs:
            per_week = (
                plan.per_week(w["method_phase"], w["phase"], w["kind"], w.get("week_kind"))
                if plan is not None
                else None
            )
            arrange = partial(
                plan_preferences.arrange,
                plan_preferences.Week(
                    monday,
                    prefs,
                    rest=set(rest_days(current)),
                    blocked=set(blocked),
                    keep=set(blocked & week_days) if b_week else set(),
                    calm=calm_days & week_days,
                    moments=[
                        (m["day"], FIXED_KINDS[m["kind"]].get("family"), m["load"])
                        for m in fixed_moments(current)
                        if m["frequency"] != "optional" and _active(m, monday, w["kind"])
                    ],
                    doubles=doubles,
                    limit=per_week,
                    gap=0
                    if plan is None or (w.get("week_kind") and (per_week or 0) > 2)
                    else plan.min_gap_days,
                    across=across,
                    strength_counts=strength_counts,
                ),
            )
        args = (monday, w, minutes, current, method, values["pattern"], fresh, specs, limit)
        lay = (block, gap, race_day, doubles)
        # A load week without a race may go up to the athlete's maximum for what the method
        # requires (#810): its strength is reserved before the sports are divided.
        room = (
            max(high_hours(current) - total, 0.0) * 60
            if w["kind"] == "load" and not in_week and not week_races
            else 0.0
        )
        fill = not in_week and not week_races and w["kind"] != "race"
        # How far the key sessions are in their progression (#789): the load weeks left in
        # this phase. A method that repeats its key sessions on purpose has none.
        repeats = plan is not None and (plan.data.get("variety") or {}).get("repeat") is True
        weeks_left = (
            sum(
                x["kind"] == "load"
                and x.get("segment") == w.get("segment")
                and (x.get("method_phase") or x["phase"]) == (w.get("method_phase") or w["phase"])
                for x in frame[frame.index(w) :]
            )
            if w["kind"] == "load" and not repeats
            else 0
        )
        rules = kb.get("progression")
        ladder = (weeks_left, rules if isinstance(rules, dict) else {})
        long_free = test_rules.long_free if w["kind"] == "load" else None
        more = (arrange, grow, avoid, room, fill, ladder, test_rules.no_strength, long_free)
        sessions, effect = _build_week(*args, *lay, None, *more)
        # A fixed moment that counts toward the week's hours: the other sessions of its
        # sport share what is left (#249).
        # A group session on a race day is not counted: the race is that day's session and its
        # own time already counts in the week (#734).
        on_race = {
            sport: sum(
                m.get(sport, 0) for day, m in effect["extra_days"].items() if day in race_iso
            )
            for sport in effect["extra"]
        }
        counted = {
            sport: extra - on_race[sport]
            for sport, extra in effect["extra"].items()
            if sport in minutes and extra - on_race[sport] > 0
        }
        if counted:
            sessions, effect = _build_week(*args, *lay, counted, *more)
        info = effect["info"]
        week_specs = info.get("specs") or []
        tests = {spec[2] for spec in week_specs if spec[4] == "test"}
        # Strength follows no key session onto a day it may not be on: that one has to leave it.
        closed = blocked | off | race_days | no_strength | effect["light"]
        strength_off = (
            effect["strength_away"]
            | test_rules.no_strength
            | {i for i in range(7) if monday + timedelta(days=i) in closed}
        )
        if plan is not None:
            # Strength follows a key session that a preference, a rest day or a fixed
            # moment moved (STR-2, #810).
            sessions = _strength_on_key_days(
                monday, sessions, current, plan.strength_placement(), strength_off
            )
            sessions = _slot_times(sessions, w, plan, monday)
            sessions = _hard_days(sessions, w, plan, method, tests, week_races)
            sessions = _one_hard_a_day(sessions, method, across=_hard_rule(plan)[0])
            if b_week:
                # A B race's week loses volume (#290 F30): a hard session beyond the week's
                # hard days stays as its easier template (or goes), it does not join another.
                sessions = [
                    {**s, "stay": True, "race_week": True}
                    if s.get("was") and s.get("eased_for") == "hard_days"
                    else s
                    for s in sessions
                ]
        for s in sessions:
            if (
                s.get("block")
                and s.get("eased_for") == "hard_days"
                and s["block_stage"] == "sharpen"
                and w["kind"] == "load"
            ):
                # The method's hard days leave no room for the block's specific session.
                by_key[s["block"]]["eased_specific"] += 1

        blocked |= effect["light"]
        # The long sessions of a B or C race's week (#290 F30, F31): the race of their sport
        # is the long session when it takes as long; the others keep the KB's share.
        sessions, race_problems = _race_week_longs(sessions, in_week, kb, method, race_lacking)
        # No long, key or brick session and no test on a race day or the easy days around a
        # B or C race (#290 F22): to another day of the week, or it goes; in a B race's week
        # it stays (eased) or goes (#290 F30).
        sessions = _race_window(
            sessions,
            (week_races | blocked) & week_days - effect["light"] - off,
            method,
            stay=b_week,
        )
        # The same for a day that is not available (#290 F23): to another day, or it goes.
        sessions = _race_window(sessions, off & week_days, method, "off")
        # No test and no key or hard session in the recovery after a race (#290 F32).
        sessions = _race_window(
            sessions, recovering & week_days, method, "recovery", roles=(*KEY_ROLES, "test")
        )
        # No strength in those days either when the KB says so (#783): it goes, named.
        sessions, no_gym = _recovery_strength(sessions, no_strength & week_days)
        # No key or hard session and no test on an event's hard day or the easy day after it
        # (#424, ``event_days``).
        sessions = _race_window(
            sessions, event_calm & week_days, method, "event", roles=(*KEY_ROLES, "test")
        )
        sessions, problems = _relocate(
            monday,
            sessions,
            w,
            plan,
            current,
            blocked,
            doubles,
            tests | TEST_TEMPLATES,
            week_races,
            calm_days & week_days,
        )
        # Nor may another day's strength move onto them.
        sessions, moved_gym = _recovery_strength(sessions, no_strength & week_days)
        problems = race_problems + problems + no_gym + moved_gym
        # No test within the KB's days of a race (#735) or a simulation: it waits for a later
        # week.
        sessions, waiting = _test_window(sessions, test_calm & week_days)
        problems += waiting
        sessions, waiting = _test_window(sessions, sim_calm & week_days, "test_sim")
        problems += waiting
        # One endurance session of a sport a day (#290 F23).
        sessions, merged = _one_endurance(monday, sessions, limit, method)
        problems += merged
        if plan is not None:
            # A key session that moved for the hard days, a race or a day off: strength
            # follows it once more, not onto a day it may not be on (STR-2, #810).
            sessions = _strength_on_key_days(
                monday, sessions, current, plan.strength_placement(), strength_off
            )
        relocated += sum(1 for s in sessions if s.get("moved_from"))
        for sport, m in (info.get("below") or {}).items():
            if m >= BELOW_MIN:
                below.setdefault(sport, []).append((monday.isoformat(), m))
        limits_missing.update(info.get("missing") or ())
        kept = []
        for s in sessions:
            day = date.fromisoformat(s["date"])
            if day in off or day in race_days:
                continue  # not available, or a race day: the race is the session
            if _near_race(day, side, kb):
                if s.get("role") in ("long", "brick", "test"):
                    continue  # ``_race_window`` found no other day for it
                eased = _ease(s, method)
                if eased is None:
                    continue
                s = {**eased, "eased_for": "race"} if eased is not s else s
            elif in_week and s.get("role") == "long" and not s.get("eased_for"):
                # The long session of a B or C race's week is eased for that race (#290 F22):
                # the build-up does not count from it.
                s = {**s, "eased_for": "race"}
            kept.append(s)
        # The week of a B race and the recovery week after a long one (#730).
        kept = _b_race_week(
            kept,
            in_week,
            kb,
            method,
            race_lacking,
            [r["date"] for r in side if r["priority"] == "B"],
        )
        if w.get("after_race"):
            kept = _after_race_longs(
                kept,
                weeks,
                kb,
                method,
                race_lacking,
                str(w["after_race"]),
                (begin or {}).get("longest"),
            )
        # At most so many days in a row with endurance training (#785): the rest go optional.
        kept, streak, long_run = _optional_streak(
            monday,
            kept,
            streak,
            season_method.number(kb, "rest", "max_streak_days"),
            race_days & week_days,
            method.lang if method else "nl",
        )
        problems += long_run
        if pair_rule is not None and pairs is not None and pairs.wants(monday):
            step = grow_step(_limit_node(longs.table, "ride", "long", longs.distance))
            before = longs.prev.get(("ride", "long"))
            kept = _brick_pair_week(
                monday,
                kept,
                pair_rule,
                pairs,
                method,
                before + step if before is not None and step is not None else None,
            )
        if mobility:
            # Each fixed moment the method counts as mobility stands for one session (#249).
            wanted = max(mobility["per_week"] - effect["mobility"], 0)
            added, turn = _mobility_week(
                monday,
                kept,
                current,
                {**mobility, "per_week": wanted},
                off | race_days | effect["mobility_days"],
                method,
                turn,
            )
            if len(added) < wanted:
                short.append(len(added))
            kept = sorted(kept + added, key=lambda s: (s["date"], s["sport"]))
        if core:
            # Each fixed core moment stands for one session, and so does each strength
            # session when the method counts their core work (#250).
            counted = effect["core"]
            if core["strength_counts"]:
                counted += sum(1 for s in kept if s["sport"] == "strength") + effect["strength"]
            wanted = max(core["per_week"] - counted, 0)
            added, core_turn = _core_week(
                monday,
                kept,
                current,
                {**core, "per_week": wanted},
                off | race_days | effect["core_days"],
                method,
                core_turn,
            )
            if len(added) < wanted:
                core_short.append(len(added))
            kept = sorted(kept + added, key=lambda s: (s["date"], s["sport"]))
        longs.done(frame.index(w), kept)
        for s in kept:
            day_of = (date.fromisoformat(s["date"]) - monday).days
            lost = day_of in no_test.get(_family(s) or "", ())
            if s.get("role") == "test" and not lost:
                tested[_family(s) or s["sport"]] = frame.index(w)
        percent_sports |= percent_key_sports(kept)
        # Is the week complete (#268)? What relocation could not fix is named.
        checks = _check_week(kept, week_specs, limit)
        named = {(p["sport"], p.get("role")) for p in problems}
        checks = [
            c for c in checks if c["kind"] != "missing" or (c["sport"], c["role"]) not in named
        ] + problems
        checks += _missing_filler(kept, week_specs, checks)
        if info.get("strength_dropped"):
            # Strength the week could not hold, even up to the athlete's maximum (#810).
            checks = [
                {**c, "kind": "dropped", "why": "hours"}
                if c["kind"] == "missing" and c["sport"] == "strength"
                else c
                for c in checks
            ]
        if b_week:
            # Strength a B race's week takes out (#290 F30) is named with that reason (#810).
            wanted = sum(spec[1] == "strength" or "strength" in spec[2] for spec in week_specs)
            have = sum(s["sport"] == "strength" for s in kept)
            named_gone = sum(
                c.get("count", 1)
                for c in checks
                if c["sport"] == "strength"
                and c["kind"] != "missing"
                and c.get("why")
                and c["kind"] in ("dropped", "race_dropped")
            )
            if wanted - have - named_gone > 0:
                checks = [
                    c for c in checks if not (c["kind"] == "missing" and c["sport"] == "strength")
                ] + [
                    {
                        "kind": "dropped",
                        "sport": "strength",
                        "role": "strength",
                        "count": wanted - have - named_gone,
                        "why": "race",
                    }
                ]
        kept = equipment.refit(kept, method)  # for the days they ended up on (#256)
        kept, no_pool = equipment.without_pool(kept, method)
        limit_cut: dict[str, int] = {}
        if limit_rows:
            # After the week's checks: a session a limit leaves out is not "missing".
            kept, counted_limits, limit_cut = athlete_limits.apply_week(kept, limit_rows, method)
            for ident, n in counted_limits.items():
                mine = limit_counts.setdefault(ident, {"dropped": 0, "changed": 0})
                for key, value in n.items():
                    mine[key] = mine.get(key, 0) + value
        for s in no_pool:
            limit_cut["swim"] = limit_cut.get("swim", 0) + int(s.get("minutes") or 0)
        built = {
            "start": monday.isoformat(),
            "phase": w["phase"],
            "kind": w["kind"],
            "hours": total,
            "planned_hours": w["hours"],
            "line_hours": w.get("line_hours", w["hours"]),
            "sports": {
                sport: round(m / 60, 2) for sport, m in {**minutes, **block_minutes}.items()
            },
            "sessions": kept,
            # What the athlete cannot do now (#256): stored, so it can come back.
            "left_out": no_pool,
            "checks": checks,
            "races": [
                {
                    "title": r["title"],
                    "date": r["date"].isoformat(),
                    "priority": r["priority"],
                }
                for r in upcoming
                if monday <= r["date"] <= sunday
            ],
            "race_load": [
                {"priority": r["priority"], "minutes": race_minutes(r, kb)}
                for r in upcoming
                # The race that closes the season has the whole week: its own time is not in
                # the race week's hours.
                if monday <= r["date"] <= sunday and r["date"] != last_race
            ],
            "race_hours": round(own_hours, 2),
        }
        if w.get("after_race"):
            built["after_race"] = w["after_race"]
        for sport, cut_minutes in limit_cut.items():
            # The hours of a sport a limit pauses go with its sessions (#332), as do those of
            # a swim without a pool (#256).
            if sport in built["sports"]:
                left = max(0.0, built["sports"][sport] - cut_minutes / 60)
                built["hours"] = round(
                    max(0.0, built["hours"] - (built["sports"][sport] - left)), 2
                )
                built["sports"][sport] = round(left, 2)
        # What the sessions cannot hold (every one at the KB's maximum) is not the week's
        # hours either: the week's hours follow its sessions (#755), so a stored week, a
        # rebuild and the plan check read the same hours. The entry names it (``limits``).
        covers = plan_week_hours.covers_of(current)
        moments = fixed_moments(current)

        # The target, what the sessions can hold, what counts and what does not (#679).
        built["hours_detail"] = plan_week_hours.week_hours(
            built["hours"], built["sessions"], limit, moments, covers
        )
        if _above_target(built["hours_detail"], built["sessions"]) and not built["races"]:
            # The week's required sessions, each at its minimum (or the long session at its
            # step of the build-up), are more than its hours (#810): the hours follow the
            # sessions up, named, as they follow them down below (#755). The method's hours
            # stay in ``planned_hours`` and ``line_hours``.
            added = _raise_to_minima(built, high_hours(current))
            if added > 0:
                above.append((built["start"], added))
            built["hours_detail"] = plan_week_hours.week_hours(
                built["hours"], built["sessions"], limit, moments, covers
            )
        eased = [s for s in built["sessions"] if s.get("eased_for") == "race"]
        if eased and _below_target(built["hours_detail"], built["sessions"]) and not built["races"]:
            # Lighter around a race next week (#810): the other days do not get fuller, so
            # the week's hours follow its sessions down, named.
            _lower_hours(built, built["hours_detail"]["counted_min"])
            built["checks"] = built["checks"] + [
                _problem(s, "race_eased", "race")
                for s in eased
                if not any(
                    c["sport"] == _family(s) and c.get("role") == s.get("role")
                    for c in built["checks"]
                )
            ]
            built["hours_detail"] = plan_week_hours.week_hours(
                built["hours"], built["sessions"], limit, moments, covers
            )
        if (
            built["hours_detail"]["reason"] == plan_week_hours.MAXIMA_BELOW_TARGET
            or _short_of_target(built["hours_detail"], built["sessions"], info.get("unspent", 0))
        ) and not built["races"]:
            # The week keeps what its sessions hold, counted in all: the sports whose
            # sessions fall short give up that much, in proportion to how short they are.
            gap = (built["hours_detail"]["target_min"] - built["hours_detail"]["counted_min"]) / 60
            room = {
                sport: max(
                    hours
                    - sum(
                        x["minutes"]
                        for x in kept
                        if x["sport"] == sport and plan_week_hours.counts(x, moments, covers)
                    )
                    / 60,
                    0.0,
                )
                for sport, hours in built["sports"].items()
            }
            for sport, free in room.items():
                cut = min(free, gap * free / sum(room.values())) if free > 0 else 0.0
                if cut <= 0:
                    continue
                built["hours"] = round(max(0.0, built["hours"] - cut), 2)
                built["sports"][sport] = round(built["sports"][sport] - cut, 2)
                # A week without its swims (#256) is short for want of a pool, not of the limits.
                dry = sport == "swim" and bool(no_pool)
                if not dry and not any(d == built["start"] for d, _ in below.get(sport, [])):
                    below.setdefault(sport, []).append((built["start"], round(cut * 60, 1)))
            built["hours_detail"] = plan_week_hours.week_hours(
                built["hours"], built["sessions"], limit, moments, covers
            )
        if plan is not None:
            # The method's own phase and week kind, and the intensity split it aims for.
            built["method_phase"] = w["method_phase"]
            if w.get("week_kind"):
                built["week_kind"] = w["week_kind"]
            built["intensity"] = plan.intensity(w["method_phase"], w["phase"], w["kind"])
        weeks.append(built)
        limits_of[built["start"]] = limit
        if prefs:
            tally.week(monday.isoformat(), kept, prefs)
    if mobility and short:
        notes.append(light_short("mobility", mobility, short))
    if core and core_short:
        notes.append(light_short("core", core, core_short))
    _fit_left_out(weeks, limits_of, fixed_moments(current), current, method, kb)
    _fit_b_race_weeks(weeks, limits_of, fixed_moments(current), current, method, kb, race_lacking)
    notes += completeness_notes(weeks, relocated, below)
    if above:
        notes.append(minima_note(above))
    notes += athlete_limits.season_notes(limit_rows, limit_counts)
    if pool_cut := sum(len(w.get("left_out") or []) for w in weeks):
        notes.append(plan_texts.with_text({"kind": "equipment", "swims": pool_cut}))
    notes += longs.notes()
    if pairs is not None and pair_rule is not None and pairs.made_n < pair_rule["count_min"]:
        notes.append(pairs.note())
    if floor_short:
        notes.append(plan_texts.with_text({"kind": "recent_floor", "sports": sorted(floor_short)}))
    notes += [
        plan_texts.with_text({"kind": "kb_rule_missing", "rule": rule})
        for rule in sorted(test_missing)
    ]
    if prefs:
        notes += tally.notes(prefs)
    limit_notes: list[dict[str, Any]] = []
    if limit_rules is None:
        limit_notes.append(plan_texts.with_text({"kind": "kb_rule_missing", "rule": "limits"}))
    for rule in sorted(limits_missing):
        limit_notes.append(plan_texts.with_text({"kind": "kb_rule_missing", "rule": rule}))
    # A missing limit first: the other lines of the entry stay in their order.
    notes[:0] = limit_notes
    if lacking:
        notes.append(
            plan_texts.with_text(
                {
                    "kind": "method",
                    "rule": "method",
                    "missing": sorted(lacking),
                    "name": plan.name() if plan else "",
                }
            )
        )
    # A block that does not fit asks the athlete to choose; each block in one line (#254).
    for rule in sorted(block_lacking - missing):
        notes.append({"kind": "kb_rule_missing", "rule": rule})
    notes += [race_rule_note(rule) for rule in sorted(race_lacking - missing)]
    notes += race_blocks.finish_notes(blocks["blocks"], current)
    for b in blocks["blocks"]:
        b["text"] = plan_texts.block_line(b["race"], b, i18n.translator("nl"))
        notes.append(
            plan_texts.with_text(
                {
                    "kind": "block_plan",
                    "race": b["race"],
                    "block": {k: b.get(k) for k in race_blocks.SUMMARY_KEYS},
                }
            )
        )
    cap_note = hours_cap_built(weeks, current)
    if cap_note is not None:
        notes.append(cap_note)
    if start_point is not None:
        start_point = recent_start.finish(start_point, weeks)
        if start_point.get("used"):
            notes.insert(
                0,
                plan_texts.with_text(
                    {
                        "kind": "recent",
                        "info": {k: start_point.get(k) for k in recent_start.LINE_KEYS},
                    }
                ),
            )
    wanted = plan_goal.asks(
        limit_rules, split, distance, frame, plan, custom.scale if custom is not None else None
    )
    made = (
        {"made": pairs.made_n, "asked": int(pair_rule["count_min"])}
        if pairs is not None and pair_rule is not None
        else None
    )
    return {
        "race_date": race.isoformat(),
        "race_name": goal_name,
        "end_date": (frame_end(frame) or race).isoformat(),
        # The athlete's maximum and what it covers: the agreed weeks are compared with it (#731).
        "hours_cap": {"max": high_hours(current), "covers": plan_week_hours.covers_of(current)},
        # The long session after a race simulation the plan keeps (#290 F26, ``merge``).
        "race_sim": _sim_rule(kb),
        "race_sim_tests": _sim_test_days(kb),
        "start": start.isoformat(),
        "language": lang,
        "start_point": start_point,
        "weeks": weeks,
        "notes": notes,
        "goal": {
            "asks": wanted,
            "gaps": plan_goal.gaps(weeks, wanted, made),
            "pair": pair_rule if pairs is not None else None,
        },
        "blocks": blocks["blocks"],
        "block_methods": {sport: chosen_methods.get(sport) for sport in blocks["sports"]},
        "method": {
            "season_method": kb.get("_version"),
            "workout_method": method.version,
            # The training method that drove the season (#253): None for the builder of before.
            "plan_method": {"id": plan.id, "version": plan.defn.version} if plan else None,
        },
    }


def goal_note(current: dict[str, Any], custom: Any, plan: Any) -> dict[str, Any]:
    """The goal properties that steer the build (#802): sport, distance, type and method. A custom
    distance is the standard one its kilometres map to, or for a template the name it has
    (``NAMED_KM``). Several distances can share one build-up; this line says which properties
    the plan was made from."""
    return plan_texts.with_text(
        {
            "kind": "goal_build",
            "sport": current.get("sport"),
            "distance": named_distance(current),
            "type": current.get("type"),
            "method": plan.id if plan is not None else None,
            "method_name": plan.name() if plan is not None else None,
            "custom_km": dict(custom.km) if custom is not None else None,
            **plan_blocks.noted(current),
        }
    )


def high_hours(current: dict[str, Any]) -> float:
    """The most hours a week in these settings (the same default as the season's weeks)."""
    return float(current.get("hours_max") or 10)


def frame_end(frame: list[dict[str, Any]]) -> date | None:
    """The last race of the season (the race in its last week)."""
    for w in reversed(frame):
        if w.get("race"):
            return w["race"][2]
    return None


def draft(engine: Any, data_dir: Any, today: date) -> dict[str, Any]:
    """The season from the builder's settings, week by week, to look at. Nothing is
    written; ``apply`` stores the same season."""
    season = _season(engine, data_dir, today)
    if season["weeks"]:
        first = date.fromisoformat(season["weeks"][0]["start"])
        now = _current_weeks(engine, first, first + timedelta(days=7 * len(season["weeks"])))
        for w in season["weeks"]:
            # The same week in the plan you have now, to compare (nothing is changed).
            w["current"] = now.get(w["start"])
    return season


# Applying the season (#229, phase 2) ---------------------------------------------------------

# A plan version made with the athlete's yes: an approved proposal, an approval reference,
# the athlete's own change in the portal, or one he asked for in a chat. A revision keeps what
# such a version wrote.
_AGREED = re.compile(r"approved by the athlete|goedgekeurd door de atleet", re.IGNORECASE)
AGREED_AUTHORS = frozenset({"portal", "user"})


def own_words(reason: str) -> str:
    """An app's reason without the words that record the athlete's approval: only VibeSynergy
    itself writes those (``_AGREED``)."""
    return _AGREED.sub("…", reason or "")


def agreements(engine: Any, plan_id: str, *, release: bool = False, asked: bool = True) -> set[int]:
    """The plan versions that carry the athlete's agreement. ``release`` (the athlete asked
    to have agreed weeks rebuilt): leave out the versions a plan revision made, whoever
    applied them, and those that undid one: an undo puts the weeks back as they were, so
    they can be released again. What stays agreed is the athlete's own single edits (a
    session set, moved or skipped by hand), which are no revision. ``asked``: with what he
    asked for in a chat; a limit and new training values still reach those sessions."""
    from sqlalchemy import select

    from vibesynergy.query import chat_approval
    from vibesynergy.store.schema import plan_version

    with engine.connect() as conn:
        # What he asked for in a chat is as much his as what he changes in the portal.
        his = chat_approval.asked_versions(conn, plan_id) if asked else set()
        rows = conn.execute(
            select(
                plan_version.c.n,
                plan_version.c.author,
                plan_version.c.reason,
                plan_version.c.summary,
            ).where(plan_version.c.plan_id == plan_id)
        ).all()
        # What the AI coach once changed by itself (#844) is no agreement, whatever its words say.
        mine = chat_approval.by_itself_versions(conn, plan_id)
    return {
        r.n
        for r in rows
        if r.n not in mine
        and (r.author in AGREED_AUTHORS or r.n in his or _AGREED.search(r.reason or ""))
        and not (
            release
            and isinstance(r.summary, dict)
            and ("revision" in r.summary or "revert" in r.summary)
        )
    }


def own_edits(engine: Any, plan_id: str) -> tuple[set[str], set[int], set[int]]:
    """The sessions the athlete edited one by one (set, moved, put back, skipped and still
    so), the weeks (their number) they edited so, and the versions that undid a revision. One
    of those sessions or weeks that an undo put back is still their own."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session, plan_version

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_version.c.n, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id
            )
        ).all()
        off = set(
            conn.execute(
                select(plan_session.c.id).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.status == "skipped"
                )
            ).scalars()
        )
    summaries = {r.n: r.summary for r in rows if isinstance(r.summary, dict)}
    undone = {n for n, said in summaries.items() if "revert" in said}
    edited = set()
    weeks = set()
    for n in agreements(engine, plan_id, release=True) & set(summaries):
        said = summaries[n]
        weeks.add(said.get("week"))
        edited.add(said.get("session") or said.get("put_back") or (said.get("move") or [None])[0])
        if said.get("skip") in off:
            edited.add(said["skip"])
    return edited - {None}, weeks - {None}, undone


def _before_undo(engine: Any, plan_id: str) -> dict[tuple[Any, ...], int]:
    """Per session, week and target of the plan (``_written``) the plan version that holds it,
    an undo looked through: what an undo put back is held by the version that wrote it before
    the revision it undid. Empty when nothing was undone."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_revision, plan_version, plan_week

    with engine.connect() as conn:
        t = plan_version.c
        rows = conn.execute(select(t.n, t.summary).where(t.plan_id == plan_id).order_by(t.n)).all()
        said = {r.n: r.summary for r in rows if isinstance(r.summary, dict)}
        if not any("revert" in s for s in said.values()):
            return {}
        t = plan_revision.c
        rows = conn.execute(
            select(t.id, t.version, t.changes, t.tuning).where(t.plan_id == plan_id)
        ).all()
        t = plan_week.c
        mondays = {
            r.n: r.monday.isoformat()
            for r in conn.execute(select(t.n, t.monday).where(t.plan_id == plan_id))
        }
    wrote = {r.id: _written(r.changes or {}) for r in rows}
    made = {r.version: r.id for r in rows}
    tuned = {
        e["version"]: _written(e.get("own") or e.get("wrote") or {})
        for r in rows
        for e in r.tuning or []
    }
    holds: dict[tuple[Any, ...], int] = {}
    mine: dict[int, set[int | None]] = {}  # the versions of a revision, with its fine-tuning
    before: dict[int, dict[tuple[Any, ...], int | None]] = {}
    for n, s in said.items():
        if "revert" in s:
            ident = s["revert"]
            for key in wrote.get(ident, ()):
                if holds.get(key) in mine.get(ident, ()):  # else the undo left it as it was
                    was = before[ident][key]
                    holds.pop(key)
                    if was is not None:
                        holds[key] = was
            continue
        ident = s["revision"] if "tuning" in s else made.get(n)
        if ident is not None:
            versions = mine.setdefault(ident, set())
            for key in tuned.get(n) or wrote.get(ident, ()):
                if holds.get(key) not in versions:
                    before.setdefault(ident, {})[key] = holds.get(key)
                elif not tuned.get(n):
                    continue  # from before the builder wrote down which ones (``amend``)
                holds[key] = n
            versions.add(n)
        elif "week" in s:
            holds["week", mondays.get(s["week"])] = n
        elif "target" in s:
            week, sport = s["target"]
            holds["target", mondays.get(week), sport] = n
        elif one := s.get("session") or s.get("skip") or s.get("put_back") or s.get("move"):
            holds["session", one[0] if isinstance(one, list) else one] = n
    return holds


def _written(changes: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [
        *(("session", i["id"]) for i in changes.get("sessions") or []),
        *(("week", i["monday"]) for i in changes.get("weeks") or []),
        *(("target", i["monday"], i["sport"]) for i in changes.get("targets") or []),
    ]


def standing(engine: Any, plan_id: str) -> Callable[..., int | None]:
    """The plan version a stored part of the plan stands on, for a rebuild: its own, but an
    undo agrees to nothing by itself, so what one put back stands where it stood before the
    undone change: ``stands(version, "session", id)``, ``("week", monday)`` or ``("target",
    monday, sport)``, the day as text."""
    undone = own_edits(engine, plan_id)[2]
    holds = _before_undo(engine, plan_id) if undone else {}
    return lambda version, *key: holds.get(key) if version in undone else version


def agreed_on(
    engine: Any, plan_id: str, *, release: bool = False, asked: bool = True
) -> Callable[..., bool]:
    """Whether a stored part of the plan carries the athlete's agreement, asked as
    ``standing`` is: ``is_agreed(version, "session", id)``. The one answer for a rebuild, a
    limit, new training values and a concept. ``release`` and ``asked``: see ``agreements``."""
    agreed = agreements(engine, plan_id, release=release, asked=asked)
    stands = standing(engine, plan_id)
    return lambda version, *key: stands(version, *key) in agreed


def _hand_made(engine: Any, row: dict[str, Any], methods: list[Any]) -> bool:
    """A session not from a template: the same check as ``workout_rerender``."""
    from vibesynergy.query import plan_model, strength_fill, workout_rerender

    workout = row.get("workout") or {}
    # Written by an AI session through a concept plan (#382): not the athlete's own.
    if workout.get("template") or workout.get("origin") == plan_model.CONCEPT:
        return False
    text = strength_fill.unfilled(row)
    return workout_rerender.recognise(row["name"], row["date"], text, methods) is None


def _pushed_out(
    replaceable: dict[str, dict[str, Any]],
    ids: set[str],
    current: list[dict[str, Any]],
    wanted: list[dict[str, Any]],
    later: list[dict[str, Any]],
    until: date,
) -> set[str]:
    """The stored sessions of the week the window cuts that the build would move to a day
    after the window: writing nothing there and taking these out would lose them, so they
    stay. Counted per sport: as many as the build has more on the days of that week after the
    window than the plan has there, whatever the day."""
    monday = _monday(until)
    short = Counter(
        _row_family(_SPORT_TYPE.get(s["sport"], s["sport"]), s["sport"])
        for w in wanted
        for s in w["sessions"]
        if date.fromisoformat(s["date"]) > until
    )
    short.subtract(
        _row_family(r["sport"], r["slot"])
        for r in later
        if r["status"] == "planned" and r["date"] < monday + timedelta(days=7)
    )
    out = set()
    for row in sorted(current, key=lambda r: (r["date"], r["id"]), reverse=True):
        fam = _row_family(row["sport"], row.get("slot"))
        if (
            row["id"] in replaceable
            and row["id"] not in ids
            and row["date"] >= monday
            and short[fam] > 0
        ):
            short[fam] -= 1
            out.add(row["id"])
    return out


def _filled_moments(rows: list[dict[str, Any]]) -> dict[date, list[dict[str, Any]]]:
    """The replaceable sessions of a fixed coaching moment that hold a real group workout, by
    day: a rebuild knows only the moment, so it keeps their content instead of writing the
    placeholder over it."""
    from vibesynergy.query import group_training

    out: dict[date, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda r: r["id"]):
        stamp = (row.get("workout") or {}).get("template")
        if (
            isinstance(stamp, dict)
            and stamp.get("id") == "fixed"
            and group_training.is_coached(row)
            and not group_training.is_placeholder(group_training.session_text(row))
        ):
            out.setdefault(row["date"], []).append(row)
    return out


def _filled_for(
    filled: list[dict[str, Any]], moment: str | None, others: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The filled session of this moment, taken from the day's ``filled``: by the moment's key,
    else one stored without a key that is not one of the day's other moments (``others``) by
    name. A session with the key of another moment is never this one's."""
    names = {o["name"] for o in others}

    def key(row: dict[str, Any]) -> str | None:
        return row["workout"]["template"].get("moment")

    found = next((r for r in filled if key(r) is not None and key(r) == moment), None)
    if found is None:
        found = next(
            (r for r in filled if (key(r) is None or moment is None) and r["name"] not in names),
            None,
        )
    if found is not None:
        filled.remove(found)
    return found


def _sport_family(sport: str | None) -> str | None:
    from vibesynergy.query.plan import family

    return family(sport) or (sport or "").lower() or None


def _whole_groups(
    protected: list[dict[str, Any]], replaceable: dict[str, dict[str, Any]]
) -> list[tuple[dict[str, Any], str]]:
    """The replaceable parts of a combined workout (``plan_guard.together``: a planned
    multisport, #806, or the ride and the run of a brick) with a protected part on the same
    day, each with the reason ``multisport``: the group is one workout, so a rebuild replaces
    all of it or none."""
    from vibesynergy.query import plan_guard

    held = [row for row in protected if row["status"] == "planned"]
    return [
        (row, "multisport")
        for row in replaceable.values()
        if any(plan_guard.together(row, other) for other in held)
    ]


def _easy_of_template(row: dict[str, Any]) -> bool:
    """Whether a stored session is an easy one of a plan template."""
    stamp = (row.get("workout") or {}).get("template")
    measured = stamp.get("measured") if isinstance(stamp, dict) else None
    return isinstance(measured, dict) and measured.get("role") == "easy"


def _row_family(sport: str | None, slot: str | None) -> str | None:
    """A plan session's sport family; a core session (#250) is its own family, though its
    intervals.icu type is WeightTraining."""
    from vibesynergy.query.plan import plan_core_family

    return "core" if plan_core_family(slot) else _sport_family(sport)


# Settings that only concern some sessions (#739): the slots (the head of a session's slot)
# whose sessions a change of that setting may touch. A change of these alone leaves the other
# sessions, the weeks' hours and the day pattern of the season as they are, so the revision
# holds only what it concerns. The no-longer-used choices concern no session. Any other
# setting (hours, days, rest days, preferences, race, sport, method, rhythm, taper, tests,
# strength, fixed moments, ...) can reshape the season and rebuilds it all.
LOCAL_SETTINGS: dict[str, frozenset[str]] = {
    "mobility": frozenset({"mobility"}),
    "core": frozenset({"core"}),
    "doubles": frozenset(),
    "strength_place": frozenset(),
}


def slot_head(slot: str | None) -> str:
    """The kind of a session's slot (``mobility-2`` is ``mobility``)."""
    return str(slot or "").split("-")[0]


def local_slots(cause: dict[str, Any] | None) -> frozenset[str] | None:
    """The slot kinds a revision may touch when its cause is a change of local settings
    only (``LOCAL_SETTINGS``); None when it is anything else (a race, an injury, an hours or
    days setting, a setting this does not know): then the season is rebuilt as a whole."""
    items = (cause or {}).get("items") or []
    if not items or any(i.get("kind") != "settings" for i in items):
        return None
    keys = {str(k) for i in items for k in i.get("settings") or []}
    if not keys or not keys <= set(LOCAL_SETTINGS):
        return None
    return frozenset().union(*(LOCAL_SETTINGS[k] for k in keys))


def _restamped(
    engine: Any,
    protected: list[dict[str, Any]],
    wanted: list[dict[str, Any]],
    first: date,
    only: frozenset[str] | None,
) -> list[dict[str, Any]]:
    """The kept hand-edit sessions that are the coached session of a fixed coaching moment
    (same day and sport family, a "Training geven" name) without the fixed stamp, written
    again with it and with their own content (#763). A real edit of the content stays."""
    from vibesynergy.query import group_training, plan_model

    if only is not None:
        return []
    moments = {
        date.fromisoformat(s["date"]): s
        for w in wanted
        for s in w["sessions"]
        if s.get("fixed") and s.get("kind") == "coaching" and date.fromisoformat(s["date"]) >= first
    }
    out: list[dict[str, Any]] = []
    for row in protected:
        moment = moments.get(row["date"])
        workout = row.get("workout") or {}
        if (
            moment is None
            or row["status"] != "planned"
            or row["date"] <= first - timedelta(days=1)
            or workout.get("template")
            or workout.get("origin") == plan_model.CONCEPT
            or not group_training.is_coached(row)
            or _row_family(row["sport"], row.get("slot")) != _row_family(moment["sport"], None)
        ):
            continue
        out.append(
            {
                "id": row["id"],
                "date": row["date"],
                "name": row["name"],
                "sport": row["sport"],
                "description": plan_model.session_text(row),
                "slot": row.get("slot"),
                "template": {
                    "id": "fixed",
                    "kind": moment.get("kind"),
                    "moment": moment.get("moment"),
                    "counts": moment.get("counts"),
                },
                "layer": workout.get("layer"),
            }
        )
    return out


def _retimed(
    protected: list[dict[str, Any]], done: set[str], first: date, only: frozenset[str] | None
) -> list[dict[str, Any]]:
    """The kept planned swims from ``first`` on whose stored minutes are not what their steps
    take at the athlete's CSS now, written again with their own content (#793)."""
    from vibesynergy.query import plan_model, workout_rerender

    if only is not None:
        return []
    out: list[dict[str, Any]] = []
    for row in protected:
        if (
            row["status"] != "planned"
            or row["date"] < first
            or row["id"] in done
            or workout_rerender.retimed(row) is None
        ):
            continue
        workout = row.get("workout") or {}
        out.append(
            {
                "id": row["id"],
                "date": row["date"],
                "name": row["name"],
                "sport": row["sport"],
                "description": plan_model.session_text(row),
                "slot": row.get("slot"),
                "template": workout.get("template"),
                "layer": workout.get("layer"),
                "origin": workout.get("origin"),
            }
        )
    return out


def _beside(
    stored: list[dict[str, Any]],
    written: list[dict[str, Any]],
    wanted: list[dict[str, Any]],
    first: date,
) -> dict[str, float]:
    """Per week (its Monday) the minutes the plan will really hold more, or less, than the
    season gives it: what the athlete set, moved or skipped stays so. Only what the week's
    hours count (``plan_week_hours.counts``): never core and mobility."""
    from vibesynergy.query import template_season

    def minutes(session: dict[str, Any], week: dict[str, Any]) -> float:
        covers = (week.get("hours_detail") or {}).get("covers") or plan_week_hours.COVERS_ALL
        own = bool(week.get("own_lengths"))
        return session["minutes"] if plan_week_hours.counts(session, (), covers, own) else 0

    writes = {str(s["id"]): s for s in written}
    out = {}
    for w in wanted:
        monday = date.fromisoformat(w["start"])
        if monday < first:
            continue  # a week that is running has its days behind it
        days = {monday + timedelta(days=n) for n in range(7)}
        ids = {i for i, s in writes.items() if s["date"] in days}
        season = {(s["date"], slot_head(s["sport"])) for s in w["sessions"]}
        more = sum(
            minutes({**template_season.counted(r), "minutes": (r["duration_s"] or 0) / 60}, w)
            for r in stored
            if r["status"] == "planned"
            and r["date"] in days
            and str(r["id"]) not in ids
            and (r["date"].isoformat(), slot_head(r.get("slot"))) not in season
        )
        there = {
            (r["date"].isoformat(), slot_head(r.get("slot")))
            for r in stored
            if r["status"] == "planned" and str(r["id"]) not in ids
        } | {
            (s["date"].isoformat(), slot_head(s.get("slot")))
            for s in writes.values()
            if not s.get("remove")
        }
        less = sum(
            minutes(s, w) for s in w["sessions"] if (s["date"], slot_head(s["sport"])) not in there
        )
        if round(more - less):
            out[w["start"]] = more - less
    return out


def _too_much_strength(
    seconds: float, week: dict[str, Any], cap: dict[str, Any] | None
) -> str | None:
    """``hours`` when ``seconds`` of strength make ``week`` longer than the athlete's hours. A week
    that names no strength has it within the time of its sports; hours for the endurance
    sports only say nothing about strength."""
    from vibesynergy.query import plan_week_hours, week_goals

    if not cap or not cap.get("max") or cap.get("covers") == plan_week_hours.COVERS_ENDURANCE:
        return None
    apart = week_goals.STRENGTH in week["sports"]
    beside = sum(h for s, h in week["sports"].items() if apart and s != week_goals.STRENGTH)
    return "hours" if seconds / 3600 + beside > cap["max"] + 1 / 60 else None


def _of_earlier_plan(
    engine: Any,
    plan_id: str,
    season: dict[str, Any],
    weeks: dict[date, dict[str, Any]],
    wanted: list[dict[str, Any]],
    last: date,
    today: date,
) -> tuple[str | None, dict[str, Any]]:
    """What becomes of the weeks an earlier plan still has after ``last``, the season's last
    day. ``goes``: nothing follows on a block without a race, and a plan whose own race is gone
    from the calendar, or is a main race no longer, has nothing to lead to. ``stays``: its race
    is still a main race. ``on``: it is still there, and the season goes on to it after an earlier
    race that is new. None: nothing to say, or it cannot be told what they were for. With that
    race."""
    from vibesynergy.query import plan_blocks, races, template_season

    if template_season.is_block(season):
        return "goes", {}
    made = template_season.stored(engine, plan_id) or {}
    if plan_blocks.is_key(str(made.get("key"))):
        # A block has no race: the new plan is the goal now.
        return ("goes" if max(weeks, default=last) > last else None), {}
    its_race = max((m for m, w in weeks.items() if w["kind"] == "race"), default=None)
    first_race = min((w["start"] for w in wanted if w["kind"] == "race"), default=None)
    if its_race is None or first_race is None or its_race.isoformat() <= first_race:
        return None, {}
    ahead = races.rows(engine, today, since=its_race, until=its_race + timedelta(days=6))
    race = next((r for r in ahead if r.get("priority") == "A"), None)
    if its_race <= last:
        race = race or next(iter(ahead), None)
    else:
        return ("goes", {}) if race is None else ("stays", race)
    before = weeks.get(date.fromisoformat(first_race))
    new = before is None or before["kind"] != "race"
    return ("on", race) if race is not None and new else (None, {})


def _dropped(
    current: list[dict[str, Any]], wanted: list[dict[str, Any]], stay: set[str]
) -> dict[str, int]:
    """The sports of the earlier plan that the season has no more after its first race, each with
    how many of its workouts go. ``stay``: the sessions that stay as they are."""
    from vibesynergy.query import sport_family

    first = min(w["start"] for w in wanted if w["kind"] == "race")
    after = date.fromisoformat(first) + timedelta(days=6)
    has = {
        sport_family.classify(s["sport"])
        for w in wanted
        if w["start"] > first
        for s in w["sessions"]
    }
    went = Counter(
        sport_family.classify(r["sport"])
        for r in current
        if r["status"] == "planned" and r["date"] > after and r["id"] not in stay
    )
    return {s: went[s] for s in ("swim", "ride", "run") if went[s] and s not in has}


def merge(
    engine: Any,
    plan_id: str,
    season: dict[str, Any],
    *,
    first: date,
    today: date,
    only: frozenset[str] | None = None,
    release_agreed: bool = False,
    until: date | None = None,
    no_strength: bool = False,
    previewed: bool = False,
) -> dict[str, Any]:
    """The season from ``first`` merged with what must stay: past days, agreements (plan
    versions with the athlete's yes), hand edits (a session without a template, or one
    the athlete changed) and what the AI coach changed with a reason that still applies
    (``coach_changes``). Returns the revision's weeks, targets and sessions, and what was
    kept. ``only`` (#739, ``local_slots``): the slot kinds a local settings change concerns;
    the weeks, their targets and every other session stay exactly as they are stored.
    ``release_agreed``: the athlete asked to rebuild the agreed weeks too; the weeks and
    sessions that are agreed only through a plan revision (``agreements``) are built again
    and listed in ``released``; his own single edits and hand-made sessions stay.
    What only an undo put back is no agreement: it is built again like the rest (``standing``).
    A coached group training keeps the workout it was filled with (``_filled_moments``).
    ``until`` (#807): the last day of the change window (a B or C race, ``window_end``), which
    may fall midweek; the sessions after it and the weeks that start after it stay exactly as
    stored, so the carry-over of the build (the long-session path, test spacing, the hours cap)
    is recomputed inside the window only.
    ``previewed``: the athlete sees a preview of this rebuild. Then what an earlier plan still has
    after the season's last day is taken out too (``_of_earlier_plan``), by the same rules for
    what the athlete agreed on, and a note says how much; else it stays as it is stored.
    ``no_strength``: the athlete has strength training switched off, so its goals go, also one
    the AI coach set; else a goal that somebody set by hand stays."""
    from sqlalchemy import or_, select

    from vibesynergy.query import (
        chat_approval,
        coach_changes,
        group_training,
        plan_revision,
        sport_types,
        standing_agreements,
        week_goals,
        workout_method,
        workout_rerender,
    )
    from vibesynergy.store.schema import plan_session, plan_target, plan_week

    is_agreed = agreed_on(engine, plan_id, release=release_agreed)
    was_agreed = agreed_on(engine, plan_id) if release_agreed else is_agreed
    edited, edited_weeks, undone = own_edits(engine, plan_id)
    # An own edit that a standing agreement wrote over is still the athlete's.
    undone = undone | standing_agreements.versions(engine, plan_id)
    methods = workout_method.versions(engine)
    method = replace(workout_method.load(engine), lang=season.get("language") or "nl")
    # The days still to come of the week that is running, made lighter after missed weeks
    # (``template_season``): only with all the weeks after it.
    running = season.get("running") if until is None and only is None else None
    if running is not None and first <= date.fromisoformat(season["start"]):
        first = today
    else:
        running = None
    stays = set((running or {}).get("keep") or [])
    first = max(first, today + timedelta(days=1))
    first_monday = _monday(first)
    wanted = [
        w
        for w in [*([running] if running else []), *season["weeks"]]
        if date.fromisoformat(w["start"]) >= first_monday
        and (until is None or date.fromisoformat(w["start"]) <= until)
    ]
    last = date.fromisoformat(wanted[-1]["start"]) + timedelta(days=6) if wanted else first_monday
    if until is not None:
        last = min(last, until)
    with engine.connect() as conn:
        weeks = {
            r["monday"]: dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id)
            ).mappings()
        }
    rest, its_race = None, {}
    if previewed and until is None and only is None and wanted:
        rest, its_race = _of_earlier_plan(engine, plan_id, season, weeks, wanted, last, today)
    ends = rest == "goes"
    with engine.connect() as conn:
        current = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.date >= first_monday,
                    plan_session.c.date <= (date.max if ends else last),
                )
            ).mappings()
        ]
        # A session moved to a day before or after the window keeps the id of its first day:
        # that id is not free for a new session inside the window.
        outside = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    or_(
                        plan_session.c.date > (date.max if ends else last),
                        plan_session.c.date < first_monday,
                    ),
                )
            ).mappings()
        ]
    later = [r for r in outside if until is not None and r["date"] > last]
    kept: list[dict[str, Any]] = []
    released: list[dict[str, Any]] = []  # agreed weeks built again at the athlete's request
    out: dict[str, list[dict[str, Any]]] = {"weeks": [], "targets": [], "sessions": []}
    lost: dict[date, str] = {}  # the weeks whose strength goal of the AI coach goes, and why
    tuned = coach_changes.strength_goals(engine, plan_id)
    held: list[tuple[date, float, float]] = []  # (monday, stored hours, hours the settings give)
    with engine.connect() as conn:
        day_of = {w["n"]: monday.isoformat() for monday, w in weeks.items()}
        stored_goals = conn.execute(
            select(plan_target).where(plan_target.c.plan_id == plan_id)
        ).all()
        goals = {
            (r.week, r.sport)
            for r in stored_goals
            if is_agreed(r.version, "target", day_of.get(r.week), r.sport)
        }
        by_hand = week_goals.by_hand(conn, plan_id, {r.version for r in stored_goals})
        # The strength the AI coach set for a week stays while it fits.
        coach = by_hand | tuned
        coached = {
            r.week: r.time_s
            for r in stored_goals
            if r.sport == week_goals.STRENGTH
            and r.time_s
            and (r.week, r.sport) not in goals
            and r.version in coach
        }
        # Asked for in a chat and written again since (new values, a limit): still his.
        asked = chat_approval.asked_sessions(conn, plan_id)
        asked_weeks = chat_approval.asked_weeks(conn, plan_id)
        goals |= chat_approval.removed_targets(conn, plan_id)
    for w in wanted:
        monday = date.fromisoformat(w["start"])
        row = weeks.get(monday)
        if only is not None:
            continue  # a local change leaves the week's phase, kind and hours as they are
        if row is not None and (
            is_agreed(row["version"], "week", w["start"])
            or row["n"] in asked_weeks
            or (row["version"] in undone and row["n"] in edited_weeks)
        ):
            kept.append({"week": row["n"], "monday": monday.isoformat(), "why": "agreement"})
            stored = sum(float(v) for v in (row.get("hours") or {}).values())
            held.append((monday, stored, float(sum(w["sports"].values()))))
            continue
        if row is not None and was_agreed(row["version"], "week", w["start"]):
            released.append({"week": row["n"], "monday": monday.isoformat()})
        out["weeks"].append(
            {
                "monday": monday,
                "phase": w["phase"],
                "kind": w["kind"],
                "hours": w["sports"],
                "hours_detail": w.get("hours_detail"),
            }
        )
        # A sport the week no longer has leaves no goal of a builder behind. One set by hand
        # goes only when strength is switched off: a week does not always name strength apart.
        gone = {
            r.sport: 0.0
            for r in stored_goals
            if row is not None
            and r.week == row["n"]
            and r.sport not in w["sports"]
            and (
                (no_strength and r.sport == week_goals.STRENGTH)
                or (r.sport in (row.get("hours") or {}) and r.version not in by_hand)
            )
        }
        own = coached.get(row["n"]) if row is not None else None
        stays_own = False
        if own is not None:
            why = "off" if no_strength else _too_much_strength(own, w, season.get("hours_cap"))
            stays_own = why is None
            if why is not None:
                lost[monday] = why
                if week_goals.STRENGTH not in w["sports"]:
                    gone[week_goals.STRENGTH] = 0.0
        for sport, hours in {**w["sports"], **gone}.items():
            if row is not None and (row["n"], sport) in goals:
                continue  # a weekly goal the athlete set
            if sport == week_goals.STRENGTH and stays_own:
                continue  # the AI coach's
            out["targets"].append(
                {"monday": monday, "sport": sport, "time_s": round(hours * 3600) or None}
            )
    for monday, row in sorted(weeks.items()) if ends else ():
        if monday <= last:
            continue
        mine = [r.sport for r in stored_goals if r.week == row["n"]]
        if (
            is_agreed(row["version"], "week", monday.isoformat())
            or row["n"] in asked_weeks
            or (row["version"] in undone and row["n"] in edited_weeks)
            or any((row["n"], sport) in goals for sport in mine)
        ):
            kept.append({"week": row["n"], "monday": monday.isoformat(), "why": "agreement"})
            continue
        fields = dict.fromkeys(("phase", "kind", "hours"))
        out["weeks"].append({"monday": monday, **fields, "remove": True})
        out["targets"] += [{"monday": monday, "sport": s, "time_s": None} for s in mine]
    protected: list[dict[str, Any]] = []
    replaceable: dict[str, dict[str, Any]] = {}
    for row in current:
        why = None
        if row["date"] <= today:
            why = "past"
        elif (
            is_agreed(row["version"], "session", row["id"])
            or row["id"] in asked
            or (row["version"] in undone and row["id"] in edited)
        ):
            why = "agreement"
        elif row["status"] == "planned" and _hand_made(engine, row, methods):
            why = "hand_edit"
        if why is None and row["id"] in stays:
            protected.append(row)  # it fits as it is stored
        elif why:
            protected.append(row)
            if row["status"] == "planned":
                kept.append({"session": row["id"], "date": row["date"].isoformat(), "why": why})
        elif row["status"] == "planned" or (row["workout"] or {}).get(plan_revision.LEFT_OUT):
            # A swim left out for want of a pool (#256) goes for good when the season no
            # longer has it.
            replaceable[row["id"]] = row
    # A planned multisport is one workout (#806): when any part is protected the whole group
    # stays, so no part is replaced and the group keeps no hole.
    for row, why in _whole_groups(protected, replaceable):
        protected.append(row)
        del replaceable[row["id"]]
        kept.append({"session": row["id"], "date": row["date"].isoformat(), "why": why})
    taken = {
        (r["date"], _row_family(r["sport"], r.get("slot")))
        for r in protected
        if r["status"] == "planned"
    }
    protected_ids = {r["id"] for r in (*protected, *outside)}
    # Skipping an easy session of a template is no skip of the key or long session that comes
    # on that day later: it gets an id of its own. Anything else there stays skipped.
    easy_off = {r["id"] for r in protected if r["status"] == "skipped" and _easy_of_template(r)}
    # The days of the first week before ``first`` are not built again either.
    early = [r for r in current if r["date"] < first]
    protected_ids |= {r["id"] for r in early}
    # Moved to a day that is not built again: the week each of these is in now. Within its own
    # week that session is still the one the season means. In another week it is not, so its
    # first day gets a session of its own, under the next free id.
    beyond = [r for r in protected if r["date"] > last]
    away = {r["id"]: _monday(r["date"]) for r in (*outside, *early, *beyond)}
    # A coached session of a fixed coaching moment keeps its own content, but its length is
    # the moment's (#763): one that lost its stamp (a sync wrote its workout, #763) gets the
    # fixed stamp back, so it is counted at the slot length again.
    out["sessions"].extend(_restamped(engine, protected, wanted, first, only))
    # A kept swim keeps its content; its planned minutes follow the athlete's CSS (#793).
    out["sessions"].extend(_retimed(protected, {s["id"] for s in out["sessions"]}, first, only))
    ids: set[str] = set()
    filled = _filled_moments(list(replaceable.values()))
    reserved = {row["id"] for rows in filled.values() for row in rows}
    sims = _simulation_days(protected)
    rule = season.get("race_sim")
    test_free = season.get("race_sim_tests")
    eased: list[tuple[str, str]] = []  # (week, day) of a long session after a simulation
    marks = {r["id"]: (r["workout"] or {}).get(plan_revision.LEFT_OUT) or {} for r in current}
    agreed_weeks = {monday for monday, _, _ in held}
    waited: list[tuple[str, str]] = []  # (week, day) of a test close after a simulation (#784)
    for w in wanted:
        gone = [{**s, "left_out": s["minutes"] * 60} for s in w.get("left_out") or []]
        for s in [*w["sessions"], *gone]:
            day = date.fromisoformat(s["date"])
            if day < first or (until is not None and day > until):
                continue
            if only is not None and slot_head(s["sport"]) not in only:
                continue  # not what the change concerns: the stored session stays
            if sims and s.get("role") == "long" and not s.get("fixed"):
                s = _after_simulation(s, day, sims, rule, method, eased, w["start"])
            if (
                sims
                and test_free
                and s.get("role") == "test"
                and not s.get("fixed")
                and any(0 < (day - d).days <= test_free for d in sims)
            ):
                waited.append((w["start"], day.isoformat()))  # no test so soon after one (#784)
                continue
            sport = sport_types.normalise(_SPORT_TYPE.get(s["sport"], s["sport"]))
            if (day, _row_family(sport, s["sport"])) in taken:
                continue  # a hand edit or an agreement holds that day for this sport
            stored = None
            if s.get("fixed") and s.get("kind") == "coaching":
                others = [
                    o
                    for o in w["sessions"]
                    if o is not s and o.get("kind") == "coaching" and o["date"] == s["date"]
                ]
                stored = _filled_for(filled.get(day, []), s.get("moment"), others)
            slot, k = s["sport"], 2
            ident = f"{plan_id}:{day.isoformat()}:{slot}"
            more = easy_off if (s.get("measured") or {}).get("role", "easy") != "easy" else set()
            while ident in ids | reserved | more or away.get(ident, _monday(day)) != _monday(day):
                slot, k = f"{s['sport']}-{k}", k + 1
                ident = f"{plan_id}:{day.isoformat()}:{slot}"
            if stored is not None:
                ident, slot = stored["id"], stored["slot"]
            ids.add(ident)  # also when it stays as it is: the day's next one is another
            if ident in protected_ids:
                continue
            # A fixed moment is the season's own too (#249): a next revision may replace it.
            # Its id is no template, so a re-render leaves it as it is.
            stamp: dict[str, Any] | None = {
                "id": "fixed",
                "kind": s.get("kind"),
                "moment": s.get("moment"),
                "counts": s.get("counts"),
            }
            if s.get("built"):
                stamp["built"] = s["built"]  # so it can follow the equipment (#256)
            if not s.get("fixed"):
                stamp = workout_rerender.stamp(
                    {
                        "template": s["template"],
                        "params": s.get("params") or {},
                        "pool_m": s.get("pool_m"),
                        "agreed": s.get("agreed"),
                    },
                    method,
                    season.get("language") or "nl",
                )
                if s.get("measured"):
                    # A plan template's workout: how it was made (``template_season``).
                    stamp["measured"] = dict(s["measured"])
                if s.get("instead_of"):
                    stamp["instead_of"] = s["instead_of"]  # the FTP test it stands in for (#256)
                if s.get("optional"):
                    stamp["optional"] = True  # the week's day off in a long run (#785)
                if s.get("time"):
                    stamp["time"] = s["time"]  # the pattern's time of day (#805)
                if s.get("double"):
                    stamp["double"] = True  # the method's double day, one hard day (#805)
                if s.get("block"):
                    # A race block's session (#254) is no pattern session of the week: the
                    # stored plan keeps that, so a check reads it as the draft does (#408).
                    stamp["block"] = s["block"]
            mark: dict[str, Any] | None = None
            if s.get("left_out"):
                mark = {"item": "pool", "hours_s": s["left_out"], "target_s": s["left_out"]}
                if date.fromisoformat(w["start"]) in agreed_weeks:
                    # The week keeps its hours: only what was taken from them before comes back.
                    mark |= {"hours_s": 0, "target_s": 0} | marks.get(ident, {})
            out["sessions"].append(
                {
                    "id": ident,
                    "date": day,
                    "name": stored["name"] if stored else s["name"],
                    "sport": stored["sport"] if stored else sport,
                    "description": (
                        group_training.session_text(stored) if stored else s["description"]
                    ),
                    "slot": slot,
                    "template": stamp,
                    "layer": (stored["workout"] or {}).get("layer") if stored else "season",
                    **({"left_out": mark} if mark else {}),
                }
            )
    stay = (
        _pushed_out(replaceable, ids, current, wanted, later, until) if until is not None else set()
    )
    for ident, row in replaceable.items():
        if only is not None and slot_head(row.get("slot")) not in only:
            continue
        if ident in stay:
            kept.append({"session": ident, "date": row["date"].isoformat(), "why": "window"})
        elif ident not in ids and row["date"] >= first:
            out["sessions"].append({"id": ident, "date": row["date"], "remove": True})
    season.setdefault("notes", []).extend(_simulation_notes(eased, rule))
    season["notes"].extend(_simulation_test_notes(waited, test_free))
    if not release_agreed:
        # What the AI coach changed with a reason stays while its place in the season does.
        out, stays, gone = coach_changes.keep(
            engine, plan_id, out, current, weeks, held=protected_ids, lost=set(lost)
        )
        kept.extend(stays)
        note = coach_changes.gone_note(gone)
        if note is not None:
            season["notes"].append(note)
    written = {t["monday"] for t in out["targets"] if t["sport"] == week_goals.STRENGTH}
    season["notes"].extend(
        coach_changes.strength_notes({d: why for d, why in lost.items() if d in written})
    )
    after = [
        r["date"]
        for r in (current if ends else outside)
        if r["date"] > last and r["status"] == "planned"
    ]
    left = [s["date"] for s in out["sessions"] if s.get("remove") and s["date"] > last]
    if found := left if ends else after if rest == "stays" else []:
        said = {"kind": "after_plan", "sessions": len(found), "goes": ends}
        days = {"from": min(found).isoformat(), "until": max(found).isoformat()}
        said |= {"stay": len(after) - len(left)} if ends else {}
        season["notes"].append(plan_texts.with_text({**said, **days}))
    elif rest == "on":
        said = {"race": its_race["title"], "date": its_race["date"].isoformat()}
        stay = protected_ids | {k["session"] for k in kept if "session" in k}
        said["drops"] = _dropped(current, wanted, stay)
        season["notes"].append(plan_texts.with_text({"kind": "goes_on", **said}))
    note = hours_cap_note(held, season.get("hours_cap"))
    if note is not None:
        season["notes"].append(note)
    beside = {} if only is not None else _beside(current, out["sessions"], wanted, first)
    return {**out, "kept": kept, "released": released, "beside": beside}


# The weeks the athlete agreed to keep their hours (#731); a change of ``hours_max`` or of what
# the hours cover (``hours_covers``) does not reach them, so the revision says so once.
HOURS_TOLERANCE = 0.25
# The minutes a week's sessions may lack of its hours before the week is named and lowered (#755).
BELOW_MIN = 15


def hours_cap_built(weeks: list[dict[str, Any]], current: dict[str, Any]) -> dict[str, Any] | None:
    """One flag for the built weeks whose sessions hold more than the athlete's maximum: the
    knowledge base's minimum per session, together, is above it (``week.hours_cap``)."""

    high = high_hours(current)
    over = [
        w["start"]
        for w in weeks
        if not w.get("races")
        and w["kind"] != "race"
        and (w.get("hours_detail") or {}).get("counted_min", 0) / 60 > high + HOURS_TOLERANCE
    ]
    if not over:
        return None
    covers = plan_week_hours.covers_of(current)
    return plan_texts.with_text(
        {
            "kind": "hours_cap",
            "why": "minima",
            "weeks": over,
            "over": over,
            "max": high,
            "covers": covers,
        }
    )


def hours_cap_note(
    held: list[tuple[date, float, float]], cap: dict[str, Any] | None
) -> dict[str, Any] | None:
    """One flag for the agreed weeks the settings could not change: those above the athlete's
    maximum and those whose hours differ from what the settings give now. None when every
    agreed week fits, so a settings change never leaves a silent mismatch."""

    high = (cap or {}).get("max")
    over = [m for m, stored, _ in held if high is not None and stored > high + HOURS_TOLERANCE]
    differ = [m for m, stored, now in held if abs(stored - now) > HOURS_TOLERANCE]
    shown = sorted(set(over) | set(differ))
    if not shown:
        return None
    covers = (cap or {}).get("covers")
    return plan_texts.with_text(
        {
            "kind": "hours_cap",
            "why": "agreed",
            "weeks": [m.isoformat() for m in shown],
            "over": [m.isoformat() for m in over],
            "max": high,
            "covers": covers,
            "release_agreed": True,
        }
    )


def _simulation_days(rows: list[dict[str, Any]]) -> set[date]:
    """The days of a planned race simulation the plan keeps (#290 F26): a multisport of two
    or more parts (slots ``ms1-swim``, ``ms2-ride``, ...; ``multisport.slot_part``), made by
    hand or with the AI coach."""
    from vibesynergy.query import multisport

    parts: dict[tuple[date, str], int] = {}
    for r in rows:
        found = multisport.slot_part(r.get("slot"))
        if r.get("status") == "planned" and found is not None:
            parts[(r["date"], found[0])] = parts.get((r["date"], found[0]), 0) + 1
    return {day for (day, _), n in parts.items() if n >= 2}


def _after_simulation(
    s: dict[str, Any],
    day: date,
    sims: set[date],
    rule: dict[str, Any] | None,
    method: Any,
    eased: list[tuple[str, str]],
    week: str,
) -> dict[str, Any]:
    """A long session shortly after a race simulation (#290 F26): the season method's
    ``[race_sim] long_share`` of its length when it is at most ``within_days`` after it,
    marked ``eased_for = "race_sim"``. Without the rule it stays as it is; a long session
    later in the simulation's week is then noted (``eased`` gets the week and no day)."""
    if rule is None:
        if any(d < day and _monday(d) == _monday(day) for d in sims):
            eased.append((week, ""))
        return s
    if not any(0 < (day - d).days <= rule["within_days"] for d in sims):
        return s
    minutes = int(round(s["minutes"] * rule["long_share"] / 5) * 5)
    done = _render(
        _monday(day), day.weekday(), s["sport"], s["template"], {"minutes": minutes}, method
    )
    eased.append((week, day.isoformat()))
    return {**s, **done, "role": s.get("role"), "eased_for": "race_sim"}


def _simulation_test_notes(waited: list[tuple[str, str]], days: Any) -> list[dict[str, Any]]:
    """The revision's line about a test left out soon after a race simulation (#784)."""
    if not waited:
        return []
    return [
        plan_texts.with_text(
            {
                "kind": "race_sim_test",
                "weeks": sorted({w for w, _ in waited}),
                "days": [d for _, d in waited],
                "after": days,
            }
        )
    ]


def _simulation_notes(eased: list[tuple[str, str]], rule: dict[str, Any] | None) -> list[dict]:
    """The revision's line about long sessions after a race simulation (#290 F26)."""
    if not eased:
        return []
    if rule is None:
        return [plan_texts.with_text({"kind": "kb_rule_missing", "rule": "race_sim.long_share"})]
    return [
        plan_texts.with_text(
            {
                "kind": "race_sim",
                "weeks": sorted({w for w, _ in eased}),
                "share": rule["long_share"],
                "days": [d for _, d in eased],
            }
        )
    ]


def _beyond_note(
    engine: Any,
    plan_id: str,
    season: dict[str, Any],
    first: date,
    today: date,
    release_agreed: bool,
    until: date,
) -> dict[str, Any] | None:
    """What the build would change after the change window (#807) and does not: the weeks
    and sessions there stay as stored, and this names them. None when nothing would change."""
    import copy

    from vibesynergy.query import plan_revision

    full = merge(
        engine,
        plan_id,
        copy.deepcopy(season),
        first=first,
        today=today,
        release_agreed=release_agreed,
    )
    changes = plan_revision._diff(  # pyright: ignore[reportPrivateUsage]
        engine,
        plan_id,
        weeks=[w for w in full["weeks"] if w["monday"] > until],
        targets=[t for t in full["targets"] if t["monday"] > until],
        sessions=[s for s in full["sessions"] if s["date"] > until],
        today=today,
    )
    days = sorted(
        {
            date.fromisoformat(str(state["date"])[:10])
            for item in changes["sessions"]
            for state in (item.get("before"), item.get("after"))
            if state and state.get("date")
        }
    )
    if not days and not changes["weeks"]:
        return None
    first_day = days[0] if days else date.fromisoformat(changes["weeks"][0]["monday"])
    return plan_texts.with_text(
        {
            "kind": "beyond_window",
            "until": until.isoformat(),
            "sessions": len(changes["sessions"]),
            "weeks": len(changes["weeks"]),
            "first": first_day.isoformat(),
        }
    )


def glance(season: dict[str, Any], beside: dict[str, float] | None = None) -> dict[str, Any]:
    """The season in a few numbers, for the athlete who chooses it: how long, the hours a
    week it starts and peaks at, its longest ride and run, and the weeks over the maximum.
    Weeks after the goal race (toward a later race) do not count. A season from a plan
    template counts its own workouts; ``fixed_min``: what the athlete's fixed trainings take
    at most of a week on top of them (the chart's weeks have both). Work outside the hours
    (core and mobility) is in the totals of a block, whose hours are to hold it; for a race it
    is said apart as ``on_top``. ``beside``: the minutes a
    week will really hold more or less than the season gives it (``merge``)."""
    from vibesynergy.query import plan_blocks, template_season

    if beside:
        weeks = [
            {**w, "hours": max(round(w["hours"] + beside.get(w["start"], 0) / 60, 2), 0)}
            for w in season["weeks"]
        ]
        season = {**season, "weeks": weeks}

    goal = season["race_date"]
    weeks = [w for w in season["weeks"] if not goal or str(w["start"]) <= str(goal)]
    loads = [w for w in weeks if w["kind"] == "load"] or weeks
    longest: dict[str, int] = {}
    for w in weeks:
        for s in w["sessions"]:
            family = _family(s)
            if family in ("swim", "ride", "run") and s.get("minutes") and not s.get("fixed"):
                longest[family] = max(longest.get(family, 0), int(s["minutes"]))
    cap = next((n for n in season["notes"] if n["kind"] == "hours_cap"), None)
    above = {str(day) for day in (cap or {}).get("over") or []}
    over = [w for w in weeks if str(w["start"]) in above]
    # Such a week's sessions take longer than the hours it was given.
    peak = max(
        [w["hours"] for w in loads]
        + [round(w["hours_detail"]["counted_min"] / 60, 1) for w in over if w.get("hours_detail")]
    )
    first, more = loads[0]["hours"], {}
    record = season.get(template_season.RECORD) or {}
    if record.get("kind") == template_season.TEMPLATE:
        block = plan_blocks.is_key(str(record.get("key")))
        # What comes on top is at most so much in any week: a recovery week can hold more of it.
        own, fixed, light, what = dict[int, float](), list[float](), list[float](), set[str]()
        for n, w in enumerate(weeks):
            covers, lengths = w["hours_detail"]["covers"], bool(w.get("own_lengths"))
            out = [x for x in w["sessions"] if not plan_week_hours.counts(x, (), covers, lengths)]
            set_by_athlete = [x for x in w["sessions"] if x.get("fixed")]
            fixed.append(sum(x["minutes"] for x in set_by_athlete))
            counted = sum(x["minutes"] for x in set_by_athlete if x not in out)
            besides = [x for x in out if not x.get("fixed")]
            light.append(sum(x["minutes"] for x in besides))
            what |= {x["sport"] for x in besides}
            own[n] = w["hours"] - counted / 60 + (light[-1] / 60 if block else 0)
        of_loads = [own[n] for n, w in enumerate(weeks) if w in loads]
        first, peak = round(of_loads[0], 4), round(max(of_loads), 4)
        if took := round(max(fixed)):
            more["fixed_min"] = took
        if (took := round(max(light))) and not block:
            more["on_top"] = {"minutes": took, "what": sorted(what)}
    return {
        "weeks": len(weeks),
        "race_date": goal,
        "first_hours": first,
        "peak_hours": peak,
        "longest": {k: longest[k] for k in ("ride", "run") if k in longest} or longest,
        "over_max": {"weeks": len(over), "hours": cap["max"]} if cap and over else None,
        **more,
    }


# What a revision's result carries of the season it was built from.
SEASON_KEYS = ("start", "race_date", "end_date", "method", "start_point", "blocks", "block_methods")


def apply(
    engine: Any,
    data_dir: Any,
    today: date,
    *,
    reason: str,
    author: str,
    cause: dict[str, Any] | None = None,
    from_day: date | None = None,
    horizon_end: date | None = None,
    dry_run: bool = False,
    into_revision: int | None = None,
    release_agreed: bool = False,
    until: date | None = None,
    whole: bool = False,
    judge: bool = True,
    create: bool = False,
    lighter: bool = False,
    previewed: bool = False,
) -> dict[str, Any]:
    """Store the season as the season layer, as one plan revision (``plan_revision``):
    week phase, kind, hours per sport, time targets and a session for every training day,
    from ``from_day`` (the first affected day; default the whole season from next Monday).
    It is the builder run again, merged with what must stay (``merge``). A chosen setting
    that did not fit and a KB rule that is missing are named in the revision.

    ``dry_run``: compute the same revision and write nothing (the preview, #245).
    ``into_revision``: add the changes to that applied revision instead of a new one (a
    settings or race change the athlete asked for inside a replan run: one entry, one
    undo). ``release_agreed``: build the weeks agreed through a plan revision again too
    (``merge``); the athlete's own edits stay. ``until`` (#807): the last day of a local
    change (``plan_changes.window_end``); later weeks and sessions stay as stored, and what
    the build would have changed there is named in a note, not applied.

    A plan that is not whole is not stored (``plan_goal.refuse``, a ``ValueError``): with
    ``whole`` (a replan), another goal or no plan yet it holds all the goal asks, else it
    comes no further from the goal than the plan there is. A limit always applies.
    ``lighter``: the athlete's yes to weeks that follow on what was done although the goal is
    then out of reach (a plan from a template under way); without it such a plan stays, and
    those weeks are offered as the one open proposal (``template_season.offer_lighter``, which
    also takes that proposal back once the season is stored again). A build the athlete asks
    for by a setting stores those weeks while the proposal waits and after a no to it.
    ``judge``: False only for the plan audit, which reads plans that fall short too.
    ``create``: without a plan yet, make it in the same transaction (the athlete chose the
    settings to build from); else that is an error. ``previewed``: the athlete saw, or sees now,
    what this does; any other rebuild takes nothing of an earlier plan out after the season."""
    from vibesynergy.query import horizon, plan_goal, plan_guard, plan_model, plan_revision

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None and not create:
        raise ValueError("there is no plan yet: create one with `vibesynergy plan create`")
    read_at = plan_model.version_now(engine, plan_id)  # all that follows rests on this plan
    only = None if plan_id is None else local_slots(cause)
    limit = "limit" in ((cause or {}).get("kinds") or [(cause or {}).get("kind")])
    partial = until is not None or only is not None
    from vibesynergy.query import template_season

    # Only a plan from a template knows these weeks: any other plan holds its goal or stays.
    lighter = lighter and not partial and template_season.in_use(engine)
    kinds = (cause or {}).get("kinds") or [(cause or {}).get("kind")]
    own = "settings" in kinds and not partial
    items = (cause or {}).get("items") or ()
    picked = own and any(template_season.SETTING in (i.get("settings") or ()) for i in items)
    offers = not dry_run and not partial and template_season.enabled()
    try:
        season = _season(
            engine,
            data_dir,
            today,
            from_day,
            limit=limit,
            partial=partial,
            lighter=lighter,
            own=own,
            picked=picked,
            release_agreed=release_agreed,
        )
    except Stays as exc:
        # The plan stays for another reason: nothing changed, so a proposal that waits does.
        if not offers or not exc.flag.get("outlook"):
            raise
        waits, closed = template_season.offer_lighter(engine, data_dir, exc.flag)
        if not waits:
            raise
        raise Stays({**exc.flag, "offered": True, "closed": closed}) from exc
    new_plan = None
    if plan_id is None:
        plan_id = f"season-{season['race_date'][:4]}"
        new_plan = {
            "name": season["race_name"] or plan_id,
            "start": date.fromisoformat(season["start"]),
            "end": date.fromisoformat(season["end_date"]),
        }
        into_revision = None
    first = from_day or date.fromisoformat(season["start"])
    found = merge(
        engine,
        plan_id,
        season,
        first=first,
        today=today,
        only=only,
        release_agreed=release_agreed,
        until=until,
        no_strength=chosen_settings(data_dir).get("strength") is False,
        previewed=previewed and not limit,
    )
    if until is not None and only is None:
        beyond = _beyond_note(engine, plan_id, season, first, today, release_agreed, until)
        if beyond is not None:
            season["notes"].append(beyond)
    if horizon_end is None:
        horizon_end = horizon.window(data_dir, today)[1]
    from vibesynergy.query import plan_changes

    language = plan_changes.plan_language(data_dir)
    # Which builder made the plan, kept with the revision (``template_season``). A part of a
    # season says nothing about the whole plan.
    made_by = None if partial else season.get("builder")
    revision: dict[str, Any] = {
        "reason": reason,
        "author": author,
        "cause": {**(cause or {"kind": "build"}), **({"builder": made_by} if made_by else {})},
        "today": today,
        "horizon_end": horizon_end,
        "weeks": found["weeks"],
        "targets": found["targets"],
        "sessions": found["sessions"],
        "notes": season["notes"],
        "plan_id": plan_id,
        "new_plan": new_plan,
        "language": language,
    }
    tried = plan_revision.apply(engine, dry_run=True, **revision)
    if tried["faults"]:  # a preview says so too, before anything of the change is saved
        raise plan_guard.Broken(tried["faults"])
    # A season from a template that is stored short of its goal is the athlete's own choice
    # (``template_season``): its notes say what the goal lacks.
    short = (season.get("outlook") or {}).get("state") == template_season.NOT_ENOUGH
    # Why a proposal of lighter weeks that waits is closed once this season is stored.
    why = "limit" if limit else "chosen" if own and short else "gone"
    if judge and not limit and not lighter and not short:
        plan_goal.refuse(
            engine,
            plan_id,
            season,
            tried["changes"],
            today=today,
            since=first,
            whole=until is None and (whole or plan_goal.goal_changed(cause)),
        )
    if into_revision is not None and not dry_run:
        out = plan_revision.amend(
            engine,
            into_revision,
            reason=reason,
            author=author,
            today=today,
            horizon_end=horizon_end,
            weeks=found["weeks"],
            targets=found["targets"],
            sessions=found["sessions"],
            notes=season["notes"],
            language=language,
            read_at=read_at,
            builder=made_by,
        )
        out["kept"] = found["kept"]
        out["released"] = found["released"]
        out["season"] = {k: season[k] for k in SEASON_KEYS}
        if offers:
            template_season.offer_lighter(engine, data_dir, None, why)
            template_season.use_up(data_dir)
        return out
    out = tried if dry_run else plan_revision.apply(engine, read_at=read_at, **revision)
    if offers:  # the season is stored: a proposal of lighter weeks no longer fits
        template_season.offer_lighter(engine, data_dir, None, why)
        template_season.use_up(data_dir)
    out["kept"] = found["kept"]
    out["released"] = found["released"]
    out["season"] = {k: season[k] for k in SEASON_KEYS}
    if dry_run:
        out["season"]["glance"] = glance(season, found["beside"])
        out["season"]["template"] = template_season.shown(
            season, str(season.get("language") or "nl")
        )
    return out
