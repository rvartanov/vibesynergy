"""What the athlete cannot use (#256): items switched off, or away for a period.

Stored in the plan builder settings (``equipment``): ``{"off": [item], "away": [{"item",
"from", "to"}], "weights": {...}, "pool_m": 50}``. An item never touched is available. The items
are the workout method's in the knowledge base (``equipment`` of ``[swim_drills]``,
``[strength_kit]`` and ``[ride_power]``); a drill that needs one the athlete cannot use on
the session's date takes the method's ``plain`` cue (``swim_drills``), a ride goes by heart rate, a
strength exercise the method's substitute, and a mobility or core exercise the one its own
``kit`` names (``fit_exercises``).

``weights`` is what the athlete has to load a strength exercise with, in kg: ``dumbbells``, the
dumbbells or kettlebells, and ``plate``, the smallest plate (a barbell goes up by two of them).
Without it a weight is rounded to the step of the strength-load method (``liftable``).

``pool_m`` is the length of the athlete's pool in metres: the distances of a swim come out on
whole lengths (``whole_lengths``) and the watch counts with it (``garmin_endurance``). Without
it the watch gets ``POOL_M`` and the distances stay the method's.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace
from datetime import date
from itertools import pairwise
from typing import Any

# The same form as a knowledge-base id; an input limit for the two lists.
_ITEM = re.compile(r"^[a-z0-9_]{2,40}$")
MAX_ENTRIES = 40
MAX_KG = 100  # one dumbbell or plate
ROUNDED_KG = 0.0051  # own weights are kept in hundredths: 10 lb is stored as 4.54 kg
# The sports whose exercises follow the equipment; a swim's drills do in ``swim_drills``.
FITTED = ("strength", "mobility", "core")
POOL_M = 25.0  # the watch's usual pool
POOL_RANGE = (10, 100)
THIRD_M = 33.33  # three lengths in 100 m
BARBELL = "barbell"
DUMBBELLS = "dumbbells"


def _item(value: Any) -> str:
    if not isinstance(value, str) or not _ITEM.match(value):
        raise ValueError("plan_builder.equipment: an item id such as fins")
    return value


def _kg(value: Any) -> float:
    from vibesynergy.query.plan_builder import InputError

    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    kg = round(float(value), 2) if number and 0 < value <= MAX_KG else 0.0
    if not kg:
        raise InputError(
            "Your own weights: each a number above 0, at most {kg} kg, with a space between them.",
            kg=MAX_KG,
        )
    return kg


def _pool(value: Any) -> float | None:
    """None clears it."""
    from vibesynergy.query.plan_builder import InputError

    if value is None:
        return None
    low, high = POOL_RANGE
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not number or not low <= value <= high:
        raise InputError("Pool length: {low} to {high} metres.", low=low, high=high)
    return round(float(value), 2)


def pool_m(choice: dict[str, Any] | None) -> float:
    """The length of the athlete's pool, for the watch."""
    return float((choice or {}).get("pool_m") or POOL_M)


def whole_lengths(metres: float, pool: float) -> int:
    """``metres`` as whole lengths of the pool, at least one, a half up."""
    return round(max(1, math.floor(metres / pool + 0.5)) * pool)


def _weights(value: Any) -> dict[str, Any]:
    """An empty list or None is kept: it clears what was stored (``merge``)."""
    if not isinstance(value, dict) or set(value) - {DUMBBELLS, "plate"}:
        raise ValueError("plan_builder.equipment.weights: {dumbbells: [kg], plate: kg}")
    out: dict[str, Any] = {}
    if DUMBBELLS in value:
        own = value[DUMBBELLS] or []
        if not isinstance(own, list) or len(own) > MAX_ENTRIES:
            raise ValueError(f"plan_builder.equipment.weights.dumbbells: at most {MAX_ENTRIES}")
        out[DUMBBELLS] = sorted({_kg(x) for x in own})
    if "plate" in value:
        out["plate"] = None if value["plate"] is None else _kg(value["plate"])
    return out


def merge(stored: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    """A change over the stored choice: what it does not name stays, also within ``weights``."""
    out = {**stored, **change}
    if "weights" in change:
        out["weights"] = {**(stored.get("weights") or {}), **change["weights"]}
    return out


def validate(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) - {"off", "away", "weights", "pool_m"}:
        raise ValueError(
            "plan_builder.equipment: {off: [item], away: [{item, from, to}], "
            "weights: {dumbbells: [kg], plate: kg}, pool_m: metres}"
        )
    out: dict[str, Any] = {}
    for key, entries in value.items():
        if key == "weights":
            out[key] = _weights(entries)
            continue
        if key == "pool_m":
            out[key] = _pool(entries)
            continue
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
            raise ValueError(f"plan_builder.equipment.{key}: at most {MAX_ENTRIES}")
        if key == "off":
            out[key] = list(dict.fromkeys(_item(x) for x in entries))
            continue
        periods = []
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"item", "from", "to"}:
                raise ValueError("plan_builder.equipment.away: item, from and to")
            start = date.fromisoformat(str(entry["from"]))
            end = date.fromisoformat(str(entry["to"]))
            if end < start:
                raise ValueError("plan_builder.equipment.away: to is before from")
            periods.append(
                {"item": _item(entry["item"]), "from": start.isoformat(), "to": end.isoformat()}
            )
        out[key] = periods
    return out


def unavailable(choice: dict[str, Any], day: date) -> set[str]:
    """The items the athlete cannot use on ``day``."""
    iso = day.isoformat()
    away = {p["item"] for p in choice.get("away") or [] if p["from"] <= iso <= p["to"]}
    return away | set(choice.get("off") or [])


def on_barbell(codes: list[str], needs: dict[str, Any], choice: dict[str, Any]) -> bool:
    """Whether an exercise (its Garmin ``codes``) is done with a barbell: the method lets the
    athlete use one for it, or its name says so, and they have one."""
    if BARBELL in (choice.get("off") or []):
        return False
    return any(
        BARBELL in ((needs.get(code) or {}).get("any") or ()) or "BARBELL" in code for code in codes
    )


def liftable(
    kg: float, codes: list[str], needs: dict[str, Any], choice: dict[str, Any], day: date
) -> tuple[bool, float | None]:
    """Whether the athlete's own weights decide the load of an exercise (its Garmin ``codes``)
    on ``day``, and the heaviest they can make that is not above ``kg``: None when even the
    lightest is too heavy. The barbell goes first where the method lets the athlete choose.
    While the barbell is only away for a period the history is of the barbell, which says
    nothing of one dumbbell: then the usual step holds."""
    own = choice.get("weights") or {}
    can = {x for code in codes for x in (needs.get(code) or {}).get("any") or ()}
    if not can and any("DUMBBELL" in code for code in codes):
        # The method's last substitute (step-ups) asks for nothing, though its Garmin name
        # says dumbbells: without them it is done without weight.
        can = {DUMBBELLS}
        if DUMBBELLS in unavailable(choice, day):
            return True, None
    if BARBELL in can and BARBELL not in (choice.get("off") or []):
        if not own.get("plate") or BARBELL in unavailable(choice, day):
            return False, None
        step = 2 * own["plate"]
        return True, math.floor(kg / step + 1e-9) * step or None
    if DUMBBELLS in can and own.get(DUMBBELLS):
        return True, max((x for x in own[DUMBBELLS] if x <= kg + ROUNDED_KG), default=None)
    return False, None


def _fitting(
    exercise: dict[str, Any], needs: dict[str, Any], off: set[str]
) -> dict[str, Any] | None:
    """``exercise`` when the athlete can do it, else the first substitute down the method's
    line that they can, with its own repetitions and rest and the exercise's sets."""
    seen: set[str] = set()
    now = exercise
    while (need := now.get("kit") or needs.get(now["code"])) and set(need["any"]) <= off:
        swap = need.get("instead")
        if "kit" not in now:  # one that names its own kit can become itself, without it
            seen.add(now["code"])
        if swap is None or swap["code"] in seen:
            return None
        now = {k: exercise[k] for k in ("sets", "rest_s") if k in exercise} | swap
    return now


def fit_exercises(
    exercises: list[dict[str, Any]], needs: dict[str, Any], off: set[str]
) -> tuple[list[dict[str, Any]], list[tuple[Any, Any]]]:
    """A workout's exercises with what the athlete can use (the exercise's own ``kit``, else
    ``needs``: ``[strength_kit.needs]`` for a strength workout), and per change the label before
    and after (after None: left out, because the method names no substitute or it is in the
    workout already)."""
    fitted = [_fitting(x, needs, off) for x in exercises]
    codes = {x["code"] for x, new in zip(exercises, fitted, strict=True) if new is x}
    kept: list[dict[str, Any]] = []
    changed: list[tuple[Any, Any]] = []
    for old, new in zip(exercises, fitted, strict=True):
        if new is old:
            kept.append(old)
        elif new is None or new["code"] in codes:
            changed.append((old.get("label"), None))
        else:
            codes.add(new["code"])
            kept.append(new)
            changed.append((old.get("label"), new["label"]))
    return kept, changed


def touched(text: str) -> bool:
    """Whether a workout's text says it was fitted to the equipment (``workout_line``)."""
    from vibesynergy.i18n import LANGUAGES, Translator

    return any(
        Translator(lang)("Fits what you can use: {what}.", what="\n").split("\n")[0] in text
        for lang in LANGUAGES
    )


def refit(sessions: list[dict[str, Any]], method: Any) -> list[dict[str, Any]]:
    """A built week with every strength, mobility and core session, ride, hill session and
    technique swim written again for the day it ended up on: the builder moves and eases
    sessions after it wrote them, and an item can be away on the one day and not on the
    other."""
    from vibesynergy.query import workout_library

    if method is None or not (method.equipment.get("away") or method.agreements):
        return sessions
    out = []
    for s in sessions:
        found = workout_library.template(str(s.get("template") or ""), method)
        if s.get("fixed") or found is None:
            out.append(s)
            continue
        hills = (method.settings.get("run_flat") or {}).get("templates") or []
        if found.sport in (*FITTED, "ride") or found.id in ("swim_technique", *hills):
            day = date.fromisoformat(s["date"])
            made = {"id": found.id, "params": s.get("params") or {}}
            stand_in = workout_library.without_power(made["id"], made["params"], method, day)
            ident, params = stand_in or (made["id"], made["params"])
            done = workout_library.render(ident, method.lang, method, on=day, **params)
            if stand_in:  # an FTP test that found no other day
                s = {
                    **s,
                    **{k: done[k] for k in ("template", "name", "params", "load", "easier")},
                    "minutes": round(done["seconds"] / 60),
                    "role": "easy",
                    "instead_of": made,
                }
            if found.id in hills:  # its name says uphill or flat
                s = {**s, "name": done["name"]}
            # The reason a session is optional stays on top of its text (#785).
            head = f"{s['optional']}\n\n" if s.get("optional") else ""
            s = {**s, "description": f"{head}{done['text']}"}
            if method.agreements and found.sport in FITTED:
                # Another exercise can take a little longer; the session says what it holds.
                s = {
                    **s,
                    "name": done["name"],
                    "minutes": round(done["seconds"] / 60),
                    "agreed": done.get("agreed"),
                }
        out.append(s)
    return out


def lacks_pool(method: Any) -> bool:
    """Whether the athlete has no pool at all, not only for a period (#256)."""
    from vibesynergy.query import workout_method

    if method is None:
        return False
    pool = workout_method.pool_kit(method)
    return bool(pool) and set(pool) <= set((method.equipment or {}).get("off") or [])


def without_pool(
    sessions: list[dict[str, Any]], method: Any
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(a built week, the swims left out of it): those on a day without a pool. Fixed moments
    stay as they are."""
    from vibesynergy.query import workout_method

    if method is None:
        return sessions, []
    pool = workout_method.pool_kit(method)
    out = [
        s
        for s in sessions
        if s["sport"] == "swim"
        and not s.get("fixed")
        and missing(pool, method.equipment, date.fromisoformat(s["date"]))
    ]
    return [s for s in sessions if s not in out], out


def fitted_line(what: str, lang: str) -> str:
    """The line by which a workout says it was fitted (``touched``)."""
    from vibesynergy.i18n import Translator

    return Translator(lang)("Fits what you can use: {what}.", what=what)


def workout_line(changed: list[tuple[Any, Any]], lang: str) -> str:
    """The workout's own words about what the equipment changed, in its language."""
    from vibesynergy.i18n import Translator
    from vibesynergy.query.workout_method import word

    tr = Translator(lang)

    def name(label: Any) -> str:  # a mobility or core label goes on with how to do it
        return re.split(r"[:.]", word(label, lang))[0]

    parts = [
        tr("{new} instead of {old}", new=name(new), old=name(old))
        for old, new in changed
        if new is not None
    ]
    if left_out := [name(old) for old, new in changed if new is None]:
        parts.append(tr("without {what}", what=", ".join(left_out)))
    return fitted_line("; ".join(parts), lang)


def missing(items: list[str], choice: dict[str, Any], day: date) -> bool:
    """Whether the athlete can use none of ``items`` on ``day`` (no items: nothing needed)."""
    return bool(items) and set(items) <= unavailable(choice, day)


def by_heart_rate(steps: list[dict[str, Any]], rule: dict[str, Any]) -> bool:
    """A ride's power targets as heart rate, in place, with the method's ``[ride_power]``;
    a step above ``above`` goes on feel. Returns whether a target changed."""
    points = rule["heart_rate"]

    def heart(ftp: float) -> int:
        ftp = min(max(ftp, points[0][0]), points[-1][0])
        (x0, y0), (x1, y1) = next((a, b) for a, b in pairwise(points) if ftp <= b[0])
        return math.floor(y0 + (y1 - y0) * (ftp - x0) / (x1 - x0) + 0.5)

    changed = False
    for step in steps:
        if step.get("kind") == "repeat":
            changed |= by_heart_rate(step["steps"], rule)
            continue
        target = step.get("target") or {}
        if target.get("type") != "pct_ftp":
            continue
        changed = True
        low, high = target["low"], target["high"]
        if high > rule["above"]:
            del step["target"]
            if "RPE" not in step.get("cue", ""):
                feel = f"RPE {rule['rpe'][0]:g}-{rule['rpe'][-1]:g}"
                step["cue"] = f"{step['cue']} ({feel})" if step.get("cue") else feel
            continue
        if low == high:
            low -= rule["band"]
        step["target"] = {"type": "pct_lthr", "low": heart(low), "high": heart(high)}
    return changed


def athlete(method: Any, data_dir: Any) -> Any:
    """``method`` as this athlete can carry it out (``workout_library.render``)."""
    from vibesynergy.query import plan_builder

    if data_dir is None:
        return method
    return replace(method, equipment=plan_builder.chosen_settings(data_dir).get("equipment") or {})
