"""Planned sessions built from a template, and building them again after a method change.

A session in VibeSynergy's plan records the template that built it in ``workout.template``
(#142): ``{"id", "params", "lang", "method_version", "source"}``. It is recorded when the
session is written with ``template_id`` (``vibesynergy_plan_session_set``), or when its text
is exactly what a template gives under its name (``recognise``). A session whose text was
changed by hand no longer matches, so it is never rebuilt.

``changes`` lists, on request, the planned sessions from a day on whose text the current
method would build differently. Only sessions still ``planned`` and dated after today: a
session of today may be under way and a done session never changes. The caller writes each
one as a ``vibesynergy_plan_session_set`` with its ``session_id``, so the usual approval and
the mirror to intervals.icu, Zwift and Garmin apply.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace
from datetime import date
from functools import lru_cache
from itertools import combinations, product
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.engine import Engine

from vibesynergy.query import (
    equipment,
    exercise_time,
    garmin_strength,
    plan_lint,
    plan_model,
    standing_agreements,
    swim_drills,
    workout_library,
    workout_method,
)
from vibesynergy.query.workout_method import Method, Values

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


# The same few names per template and language are asked for every session of the plan.
@lru_cache(maxsize=1024)
def _name_pattern(text: str) -> re.Pattern[str] | None:
    if not text:
        return None
    parts, last = [], 0
    for match in _PLACEHOLDER.finditer(text):
        parts.append(re.escape(text[last : match.start()]))
        parts.append(rf"(?P<{match.group(1)}>\d+(?:\.\d+)?)")
        last = match.end()
    parts.append(re.escape(text[last:]))
    return re.compile("^" + "".join(parts) + "$")


def _number(text: str) -> float | int:
    value = float(text)
    return int(value) if value.is_integer() else value


def _normalised(text: str) -> str:
    from vibesynergy.query import plan_model

    return plan_model._normalised(text)


def stamp(found: dict[str, Any], method: Method, lang: str) -> dict[str, Any]:
    """What a session records about the template and the method version that built it."""
    return {
        "id": found["template"],
        "params": dict(found["params"]),
        "lang": lang,
        "method_version": method.version,
        "source": method.source,
        **({"pool_m": found["pool_m"]} if found.get("pool_m") else {}),
        **({"agreed": found["agreed"]} if found.get("agreed") else {}),
    }


def _optional(text: str) -> tuple[str, str]:
    """(the reason a session is optional with the blank line after it, the workout's own text):
    the builder puts that reason on top of the template's text (#785)."""
    from vibesynergy import i18n
    from vibesynergy.query.plan_builder import STREAK_REASON

    first, _, rest = text.partition("\n")
    for lang in i18n.LANGUAGES:
        before, after = i18n.translator(lang)(STREAK_REASON).split("{n}")
        if rest and first.startswith(before) and first.endswith(after):
            return first + "\n\n", rest.lstrip("\n")
    return "", text


def _with_equipment(method: Method, template: workout_library.Template) -> list[Method]:
    """The method for every choice of the template's equipment switched off."""
    if template.sport == "strength":
        items = (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("equipment") or []
    elif template.sport == "ride":
        items = workout_method.ride_kit(method)
    else:
        exercises = method.values(template.id).get("exercises") or []
        items = sorted({x for e in exercises for x in (e.get("kit") or {}).get("any") or []})
    return [
        replace(method, equipment={"off": list(off)})
        for n in range(1, len(items) + 1)
        for off in combinations(items, n)
    ]


def _with_pool(method: Method, text: str) -> list[Method]:
    """The method for each length of pool in which the distances of ``text`` are whole lengths
    (#256): which pool a swim without a stamp was built for is not stored."""
    metres = [int(m) for m in re.findall(r"(\d+)mtr", text)]
    low, high = equipment.POOL_RANGE
    shared = math.gcd(*metres)
    pools = [float(n) for n in range(low, high + 1) if shared and shared % n == 0]
    third = equipment.THIRD_M  # its lengths are no whole metres
    if metres and all(equipment.whole_lengths(m, third) == m for m in metres):
        pools.append(third)
    return [replace(method, equipment={"pool_m": pool}) for pool in pools]


def _every_drill(method: Method) -> Method:
    """The method as it was when a short technique swim explained every drill of its focus."""
    return replace(method, settings={**method.settings, swim_drills.EVERY: True})


def recognise(
    name: str | None, day: date, text: str, methods: list[Method]
) -> dict[str, Any] | None:
    """The template (and method version) whose workout is exactly this session: same name
    pattern, same text. None when the session was written or changed by hand. A workout that
    says it was fitted to the athlete's equipment (#256) is compared with what each choice of
    the equipment its exercises need gives, and a swim with what the pools it fits give: which
    one held then is not stored."""
    if not name or not text:
        return None
    fitted = equipment.touched(text)
    wanted = _normalised(text)
    asked = exercise_time.minutes(text) if garmin_strength.MARKER in text else None
    for template in workout_library.TEMPLATES:
        for method in methods:
            v = Values(template.id, method.values(template.id))
            for lang in workout_method.LANGS:
                pattern = _name_pattern(v.text("name", lang))
                match = pattern.match(name.strip()) if pattern else None
                if match is None:
                    continue
                params = {k: _number(x) for k, x in match.groupdict().items()}
                if template.id == "swim_technique":
                    params["week"] = day.isocalendar()[1]
                choices = _with_equipment(method, template) if fitted else [method]
                if template.sport == "swim":
                    choices += _with_pool(method, text)
                # The name of an exercise session says how long it takes, not the length that
                # was asked for: that is about the same, or the template's own.
                lengths = [params]
                if asked is not None and "minutes" in params:
                    usual = (v.get("params") or {}).get("minutes")
                    lengths += [{**params, "minutes": m} for m in (asked, usual) if m]
                for choice, given in product(choices, lengths):
                    try:
                        found = workout_library.render(template.id, lang, choice, **given)
                    except (ValueError, KeyError, TypeError):
                        continue
                    if _normalised(found["text"]) == wanted:
                        return stamp(found, method, lang)
    return None


def retimed(row: dict[str, Any]) -> float | None:
    """The planned seconds of a stored swim at the athlete's CSS pace now (#793), when they
    differ from the stored ones; None otherwise or for any other sport. The content of the
    session is not touched: only its time follows the pace (``workout_model.swim_css``)."""
    from vibesynergy.query import workout_model
    from vibesynergy.query.plan import family

    steps = (row.get("workout") or {}).get("steps") or []
    if family(row.get("sport")) != "swim" or not steps:
        return None
    seconds, _ = workout_model.planned_totals(steps, swim=True)
    if not seconds:
        return None
    stored = row.get("duration_s")
    return float(seconds) if stored is None or abs(seconds - float(stored)) >= 1 else None


def _planned(
    engine: Engine, start: date, also: set[str] | frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        raise ValueError("there is no plan yet: create one with `vibesynergy plan create`")
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session)
            .where(
                plan_session.c.plan_id == plan_id,
                or_(plan_session.c.status == "planned", plan_session.c.id.in_(also)),
                plan_session.c.date >= start,
            )
            .order_by(plan_session.c.date, plan_session.c.id)
        ).mappings()
        return [dict(r) for r in rows]


def changes(
    engine: Engine,
    from_date: date,
    today: date,
    *,
    only_limits: bool = False,
    only_equipment: bool = False,
    last: date | None = None,
    data_dir: Any = None,  # the athlete's unavailable equipment (#256)
    also: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """What building the planned sessions from ``from_date`` again with the current method
    would change. Nothing is written. The athlete's limits in force on each session's day
    apply (#332), so a workout adjusted for a limit stays adjusted.

    ``only_limits``: only the sessions a limit changes now, or changed before (its line is
    in the workout), so a limit's revision carries no change of the method itself.
    ``only_equipment``: the same for what the athlete can use. ``last``: the last day.
    ``also``: ids of sessions that are out of the plan and come back."""
    from vibesynergy.query import limits, strength_fill, template_season

    by_stamp = template_season.Methods(engine)
    start = max(from_date, date.fromordinal(today.toordinal() + 1))
    agreed = standing_agreements.athlete(engine, workout_method.load(engine), data_dir)
    plan_id = plan_model.current_plan_id(engine) if agreed.agreements else None
    chosen = standing_agreements.hand_set(engine, plan_id) if plan_id else set()
    in_force = limits.active_rows(engine)
    older: list[Method] | None = None
    out: list[dict[str, Any]] = []
    same, by_hand = 0, 0
    for row in _planned(engine, start, also):
        if last is not None and row["date"] > last:
            continue
        text = strength_fill.unfilled(row)
        made = (row.get("workout") or {}).get("template")
        # An exercise somebody put back for that day gives way to no other agreement.
        own = bool(made) and standing_agreements.is_own(row, chosen)
        current = standing_agreements.for_own(agreed, row) if own else agreed
        if not made:
            if older is None:
                older = workout_method.versions(engine)
            made = recognise(row["name"], row["date"], text, older)
        retime = retimed(row)
        # A fixed ride's own workout follows only what the athlete can use (#256).
        fixed = made if only_equipment and (made or {}).get("built") else None
        if fixed:
            made = fixed["built"]
        # A plan template's workout is built the way it was made (``template_season``).
        of_template = bool(made) and isinstance(made.get(template_season.MEASURED), dict)
        current = by_stamp(made, current)
        known = bool(made) and made.get("id") in workout_library.BY_ID
        # A template the method defines (swim_steady, #736) follows a limit and the equipment;
        # every mobility session of the method (#292) follows a method change too (#845).
        mobility = str((made or {}).get("id")).startswith(workout_method.KB_ONLY_PREFIX + "_")
        if made and not known and (only_limits or only_equipment or mobility or of_template):
            known = workout_library.template(str(made.get("id")), current) is not None
        if not made or not known:
            by_hand += 1
            if retime is not None and not only_limits and not only_equipment:
                out.append(_retime_entry(row, text, made, retime))
            continue
        lang = made.get("lang") or "nl"
        params = dict(made.get("params") or {})
        if made["id"] == "swim_technique":
            params["week"] = row["date"].isocalendar()[1]
        # A planned FTP test the athlete cannot do becomes the method's ride for it (#256),
        # and the test again once they can.
        test, swapped = made.get("instead_of"), None
        if not only_limits:
            asked = test or {"id": made["id"], "params": params}
            stand_in = workout_library.without_power(
                asked["id"], asked["params"], current, row["date"]
            )
            if test and stand_in is None:
                swapped, test = (test["id"], dict(test["params"])), None
            elif stand_in and not test:
                swapped, test = stand_in, asked
        ident = made["id"]
        if swapped is not None:
            ident, params = swapped
        rules = limits.exercise_rules(in_force, row["date"])
        taken = exercise_time.minutes(text) if garmin_strength.MARKER in text else None
        try:
            fresh = workout_library.render(
                ident, lang, current, limits=rules, on=row["date"], **params
            )
            # A limit or the equipment changes exercises, not how many sets the session has:
            # one from before its length set them (#1111) is built for the time it takes.
            if (only_limits or only_equipment) and taken and "minutes" in params:
                sets = exercise_time.most_sets(text)
                again = {**params, "minutes": taken}
                kept = workout_library.render(
                    ident, lang, current, limits=rules, on=row["date"], **again
                )
                if (
                    exercise_time.most_sets(fresh["text"])
                    != sets
                    == exercise_time.most_sets(kept["text"])
                ):
                    fresh, params = kept, again
        except workout_library.EmptiedByLimits as exc:
            if only_limits:  # nothing of it is left: the limit's revision drops it (#332)
                out.append(
                    {
                        "session_id": row["id"],
                        "date": row["date"].isoformat(),
                        "sport": row["sport"],
                        "name": row["name"],
                        "remove": True,
                        "limits": exc.changed,
                    }
                )
            else:
                by_hand += 1
            continue
        except ValueError:
            by_hand += 1
            continue
        # A limit can also keep out an exercise that came in by a standing agreement.
        kept_out = standing_agreements.codes_of(made.get("agreed")) != standing_agreements.codes_of(
            fresh.get("agreed")
        )
        if only_limits and not fresh.get("limits") and not limits.touched(text) and not kept_out:
            continue
        head, body = _optional(text)
        if fixed:  # its first line says which moment it is
            first, _, body = text.partition("\n")
            head = first + "\n"
        written = head + fresh["text"]
        if older is None:
            older = workout_method.versions(engine)
        before = [by_stamp(made, m) for m in older] if of_template else older
        if (
            only_equipment
            and swapped is None
            and not _equipment_decides(
                made, lang, current, before, body, fresh["text"], rules, row["date"], params
            )
        ):
            continue
        # A name the AI coach gave stays; a name the template gave follows the method.
        name = row["name"]
        given = _template_names([*before, current], made, lang, params)
        if swapped is not None or name in given:
            name = fresh["name"]
        elif taken and _timeless(name) in {_timeless(n) for n in given}:
            # An exercise session's name states what its exercises take (#1111): another length
            # alone is no name of the coach, and with the same exercises no change.
            same_work = _normalised(written) == _normalised(text)
            name = row["name"] if same_work else fresh["name"]
        if _normalised(written) == _normalised(text) and name == row["name"]:
            if retime is not None and not only_limits and not only_equipment:
                out.append(_retime_entry(row, text, made, retime))
            else:
                same += 1
            continue
        template = {
            # What the builder marked on it: optional, time, double, block.
            **{k: v for k, v in made.items() if k not in ("instead_of", "agreed")},
            **({"instead_of": test} if test else {}),
            **stamp(fresh, current, lang),
            **({standing_agreements.BY_HAND: True} if own else {}),
        }
        out.append(
            {
                "session_id": row["id"],
                "date": row["date"].isoformat(),
                "sport": row["sport"],
                "name": name,
                "before": {"name": row["name"], "text": text},
                "description": written,
                "template": {**fixed, "built": template} if fixed else template,
                "built_with": made.get("method_version"),
            }
        )
    return {
        "from": start.isoformat(),
        "method": {"slug": workout_method.SLUG, "version": agreed.version},
        "changes": out,
        "unchanged": same,
        "not_from_a_template": by_hand,
        "note": (
            "Only planned sessions after today; done sessions never change. A session whose "
            "text was written or changed by hand is not from a template and stays as it is."
        ),
    }


def _equipment_decides(
    made: dict[str, Any],
    lang: str,
    method: Method,
    older: list[Method],
    text: str,
    fresh: str,
    rules: Any,
    day: date,
    params: dict[str, Any],
) -> bool:
    """Whether what the athlete can use makes the difference between a stored session and the
    same one built now. A strength, mobility or core session says so in its notes; a technique
    swim does when another choice of the swim gear gives exactly the stored text, and every swim
    when the pool it was built for does. The method version that built the session is tried too:
    when that one gives the stored text for the choice of now, only the method changed."""
    built = next((m for m in older if m.version == made.get("method_version")), method)
    stored = _normalised(text)

    def gives(source: Method, choice: dict[str, Any]) -> bool:
        now = swim_drills.EVERY not in source.settings
        if made["id"] == "swim_technique" and now and gives(_every_drill(source), choice):
            return True
        try:
            done = workout_library.render(
                made["id"],
                lang,
                replace(source, equipment=choice, agreements=method.agreements),
                limits=rules,
                on=day,
                **params,
            )
        except ValueError:  # that version does not know the template
            return False
        return _normalised(done["text"]) == stored

    if gives(built, method.equipment):
        return False
    if equipment.touched(text) or equipment.touched(fresh):
        return True
    pool = made.get("pool_m")  # the pool it was built for
    other = {**method.equipment, "pool_m": pool}
    if pool != method.equipment.get("pool_m") and (gives(built, other) or gives(method, other)):
        return True
    if made["id"] != "swim_technique":
        return False
    for source in (method, built):
        items = (source.settings.get(workout_method.SWIM_DRILLS) or {}).get("equipment") or []
        for n in range(len(items) + 1):
            if any(
                gives(source, {"off": list(off), "pool_m": pool}) for off in combinations(items, n)
            ):
                return True
    return False


def _retime_entry(
    row: dict[str, Any], text: str, made: dict[str, Any] | None, seconds: float
) -> dict[str, Any]:
    """A swim whose content stays and whose planned minutes follow the athlete's CSS
    (#793): written again as it is, so the stored time is the steps' time at that pace."""
    return {
        "session_id": row["id"],
        "date": row["date"].isoformat(),
        "sport": row["sport"],
        "name": row["name"],
        "before": {"name": row["name"], "text": text},
        "description": text,
        "template": made,
        "retimed": {
            "minutes_before": round((row.get("duration_s") or 0) / 60),
            "minutes_after": round(seconds / 60),
        },
        "built_with": (made or {}).get("method_version"),
    }


def _timeless(name: str) -> str:
    return plan_lint.restated(name, 0)


def _template_names(
    methods: list[Method], made: dict[str, Any], lang: str, params: dict[str, Any]
) -> set[str]:
    """The names the method version that built the session can have given it: a hill session
    has another one without a hill (#256). The last of ``methods`` is the one of now, which
    also holds the training methods' own templates."""
    names = set()
    for method in [m for m in methods if m.version == made.get("method_version")] + methods[-1:]:
        for off in ([], workout_method.run_kit(method)):
            # The pool it was built for: its name can hold the distance on whole lengths.
            choice = replace(method, equipment={"off": off, "pool_m": made.get("pool_m")})
            try:
                names.add(workout_library.render(made["id"], lang, choice, **params)["name"])
            except ValueError:  # that version does not know the template
                break
    return names
