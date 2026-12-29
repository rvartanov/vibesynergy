"""Standing agreements about exercises: "this exercise instead of that one" and "variation in
strength, core or mobility". They hold for every session the app builds, now and after every
rebuild or new plan, until the athlete changes or stops them.

They are a plan builder setting (``agreements``):

``{"swaps": [{"id", "replace", "with", "weeks", "from", "workouts"?, "sets"?, "reps"?, "time"?,
"side"?, "rest_s"?}], "vary": {"strength": "<from>", ...}}``

- A swap puts ``with`` (a Garmin exercise code) in the place of ``replace``, in every workout or
  only in ``workouts`` (template ids), every week or every other one (``weeks``: ``all`` or
  ``other``, counted from the week of ``from``).
- ``vary`` lets the exercises of one kind of session take turns within the groups of the
  knowledge base (``workout-method``, ``[variation]``).

``workout_library.render`` applies them to a workout's lines (``apply``) for the day it is for, so
the builder, a ready-made plan and a workout written again all follow. The session remembers the
lines that gave way (``agreed``: ``was``, ``now``, ``by``), so ``fit`` can put them back when an
agreement changes or stops, and changes nothing else. An exercise the athlete's limits exclude or
that needs something they cannot use never comes in.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

from sqlalchemy.engine import Engine

from vibesynergy.query import equipment, workout_method

KEY = "agreements"  # in the plan builder settings, and in a revision's cause
BY_HAND = "by_hand"  # on a template stamp: the athlete chose what is in it that day
AGREED = "agreed"  # on a session's template stamp, or on the workout of one without
WEEKS = ("all", "other")
KINDS = ("strength", "core", "mobility")
AMOUNTS = ("sets", "reps", "time", "side", "rest_s")
MOST = 30  # an input limit, not a coaching value
REASON = "Adapted to your standing agreements"
_TIME = re.compile(r"(\d{1,4})(s|m)")
_MOST_SECONDS = 1800  # an input limit too
_SETS = re.compile(r"\bsets=(\d+)")


class AgreementError(ValueError):
    """What is wrong with an agreement, in plain words."""


# --- the setting -------------------------------------------------------------------------------


def _day(value: Any) -> str:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as exc:
        raise AgreementError("from: a date, YYYY-MM-DD") from exc


def _count(item: dict[str, Any], key: str, low: int, high: int) -> int:
    value = item[key]
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise AgreementError(f"{key}: a whole number, {low} to {high}")
    return value


def _swap(item: Any) -> dict[str, Any]:
    known = {"id", "replace", "with", "weeks", "from", "workouts", *AMOUNTS}
    if not isinstance(item, dict) or set(item) - known:
        raise AgreementError(f"a swap has only {', '.join(sorted(known))}")
    out: dict[str, Any] = {"id": str(item.get("id") or "")}
    if not re.fullmatch(r"[a-z0-9-]{1,40}", out["id"]):
        raise AgreementError("a swap needs an id")
    from vibesynergy.query.workouts import _load_catalog

    labels, _ = _load_catalog()
    for key in ("replace", "with"):
        code = str(item.get(key) or "").strip().upper()
        category, _, name = code.partition("/")
        if (category, name) not in labels:
            raise AgreementError(f"{key}: an exercise code of Garmin, such as SQUAT/GOBLET_SQUAT")
        out[key] = code
    if out["replace"] == out["with"]:
        raise AgreementError("the two exercises are the same")
    out["weeks"] = item.get("weeks") or "all"
    if out["weeks"] not in WEEKS:
        raise AgreementError(f"weeks: one of {', '.join(WEEKS)}")
    out["from"] = _day(item.get("from"))
    workouts = item.get("workouts") or []
    if not isinstance(workouts, list) or not all(isinstance(w, str) and w for w in workouts):
        raise AgreementError("workouts: a list of workout ids")
    if workouts:
        out["workouts"] = sorted(set(workouts))
    if item.get("reps") is not None and item.get("time") is not None:
        raise AgreementError("give reps or time, not both")
    if item.get("sets") is not None:
        out["sets"] = _count(item, "sets", 1, 10)
    if item.get("reps") is not None:
        out["reps"] = _count(item, "reps", 1, 100)
    if item.get("rest_s") is not None:
        out["rest_s"] = _count(item, "rest_s", 0, 600)
    if item.get("time") is not None:
        found = _TIME.fullmatch(str(item["time"]))
        seconds = int(found[1]) * (60 if found[2] == "m" else 1) if found else 0
        if not 0 < seconds <= _MOST_SECONDS:
            raise AgreementError("time: such as 30s or 1m")
        out["time"] = str(item["time"])
    if item.get("side") is not None:
        if item["side"] not in ("both", ""):
            raise AgreementError("side: both, or leave it out")
        out["side"] = item["side"]
    return out


def _clash(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two swaps want the same exercise of the same workout in the same week."""
    if a["replace"] != b["replace"]:
        return False
    mine, other = set(a.get("workouts") or ()), set(b.get("workouts") or ())
    if mine and other and not mine & other:
        return False
    if a["weeks"] == b["weeks"] == "other":
        return _weeks(date.fromisoformat(a["from"]), date.fromisoformat(b["from"])) % 2 == 0
    return True


def validate(item: Any) -> dict[str, Any]:
    """The setting, checked; a ValueError says what is wrong."""
    if not isinstance(item, dict) or set(item) - {"swaps", "vary"}:
        raise AgreementError("agreements: swaps and vary")
    given = item.get("swaps") or []
    if not isinstance(given, list) or len(given) > MOST:
        raise AgreementError(f"swaps: a list of at most {MOST}")
    swaps = [_swap(s) for s in given]
    if len({s["id"] for s in swaps}) != len(swaps):
        raise AgreementError("each swap has its own id")
    for i, one in enumerate(swaps):
        if any(_clash(one, two) for two in swaps[i + 1 :]):
            raise AgreementError(
                "there already is an agreement for this exercise in the same workout: change that"
            )
    vary = item.get("vary") or {}
    if not isinstance(vary, dict) or set(vary) - set(KINDS):
        raise AgreementError(f"vary: {', '.join(KINDS)}, each with the day it starts")
    return {"swaps": swaps, "vary": {k: _day(vary[k]) for k in KINDS if vary.get(k)}}


def chosen(data_dir: Any) -> dict[str, Any]:
    from vibesynergy.query import plan_builder

    if data_dir is None:
        return {}
    return plan_builder.chosen_settings(data_dir).get(KEY) or {}


def _empty(choice: dict[str, Any] | None) -> bool:
    return not choice or not (choice.get("swaps") or choice.get("vary"))


# --- what a workout needs to follow them -------------------------------------------------------


@dataclass
class Agreements:
    """The setting with what ``apply`` weighs: the names, the races and the limits."""

    choice: dict[str, Any]
    names: dict[str, dict[str, str]] = field(default_factory=dict)  # code -> nl, en
    quiet: list[tuple[date, date]] = field(default_factory=list)  # nothing new in these days
    limits: list[dict[str, Any]] = field(default_factory=list)  # ``limits.active_rows``


def names(engine: Engine | None, codes: set[str]) -> dict[str, dict[str, str]]:
    """Each exercise's name in both languages: the library's, else Garmin's own."""
    from vibesynergy.query import exercise_library
    from vibesynergy.query.workouts import _load_catalog

    library = exercise_library.load(engine)
    labels, _ = _load_catalog()
    out = {}
    for code in codes:
        entry = library.entries.get(library.codes.get(code, ""))
        category, _, name = code.partition("/")
        plain = labels.get((category, name)) or name.replace("_", " ").capitalize()
        out[code] = dict(entry["name"]) if entry else {"nl": plain, "en": plain}
    return out


def _quiet(engine: Engine, method: Any) -> list[tuple[date, date]]:
    from vibesynergy.core.timeutil import user_today
    from vibesynergy.query import races

    days = (method.settings.get(workout_method.VARIATION) or {}).get("quiet_days") or {}
    found = races.rows(engine, user_today(), since=user_today())
    return sorted(
        (r["date"] - timedelta(days=days[r["priority"]]), r["date"])
        for r in found
        if r.get("priority") in days
    )


def with_choice(engine: Engine | None, method: Any, choice: dict[str, Any] | None) -> Any:
    """``method`` with these agreements in it; an empty choice leaves it as it is."""
    from vibesynergy.query import limits

    if _empty(choice) or choice is None:
        return replace(method, agreements=None) if method.agreements else method
    codes = {s["with"] for s in choice.get("swaps") or []}
    return replace(
        method,
        agreements=Agreements(
            choice,
            names(engine, codes),
            _quiet(engine, method) if engine is not None and choice.get("vary") else [],
            limits.active_rows(engine) if engine is not None else [],
        ),
    )


def athlete(engine: Engine | None, method: Any, data_dir: Any) -> Any:
    """``method`` as this athlete wants and can carry it out: equipment and agreements."""
    return with_choice(engine, equipment.athlete(method, data_dir), chosen(data_dir))


# --- a workout's lines -------------------------------------------------------------------------


def _weeks(first: date, day: date) -> int:
    """Whole weeks from the Monday of ``first`` to the Monday of ``day``."""
    return (
        (day - timedelta(days=day.weekday())) - (first - timedelta(days=first.weekday()))
    ).days // 7


def _code(line: str) -> str:
    return line.split(" ", 1)[0]


def holds(swap: dict[str, Any], template: str | None, day: date) -> bool:
    """Whether a swap is for this workout on this day."""
    first = date.fromisoformat(swap["from"])
    if day < first or (swap.get("workouts") and template not in swap["workouts"]):
        return False
    return swap["weeks"] == "all" or _weeks(first, day) % 2 == 0


def _member(method: Any, code: str) -> dict[str, Any]:
    """The knowledge base's own entry of an exercise in its group; empty without one."""
    for group in (method.settings.get(workout_method.VARIATION) or {}).get("groups") or []:
        for exercise in group["exercises"]:
            if exercise["code"] == code:
                return exercise
    return {}


def _needs(method: Any, exercise: dict[str, Any]) -> list[str]:
    """What an exercise is done with, one of them is enough: the knowledge base's own words,
    else what Garmin's name of it says."""
    table = method.settings.get(workout_method.STRENGTH_KIT) or {}
    kit = exercise.get("kit") or (table.get("needs") or {}).get(exercise["code"])
    if kit:
        return list(kit["any"])
    name = exercise["code"].partition("/")[2]
    words = {
        x: x.removesuffix("s").removesuffix("_machine").removesuffix("_bar").upper()
        for x in table.get("equipment") or []
    }
    return [x for x, word in words.items() if word in name][:1]


def _fits(method: Any, exercise: dict[str, Any], day: date) -> dict[str, Any] | None:
    """The exercise as the athlete can do it that day (a limit's words on its label), or None
    when a limit excludes it or it needs what they cannot use."""
    from vibesynergy.query import limits

    needs = _needs(method, exercise)
    if needs and equipment.missing(needs, method.equipment, day):
        return None
    rules = limits.exercise_rules(method.agreements.limits, day)
    if not rules:
        return exercise
    kept, _ = limits.filter_exercises([exercise], rules)
    return kept[0] if kept and kept[0].get("code") == exercise["code"] else None


def _line(line: str, exercise: dict[str, Any], most_sets: int | None = None) -> str:
    """``exercise`` in the place of ``line``: its own dose where it has one, else the line's."""
    head = line.split('"', 1)[0]
    given = dict(p.split("=", 1) for p in head.split()[1:] if "=" in p)
    sets = int(exercise.get("sets") or (given.get("sets") or 1))
    if most_sets is not None:
        sets = min(sets, most_sets)
    if exercise.get("reps") or exercise.get("time"):
        amount = f"reps={exercise['reps']}" if exercise.get("reps") else f"time={exercise['time']}"
        side = exercise.get("side")
    else:
        amount = next((f"{k}={given[k]}" for k in ("reps", "time") if k in given), "reps=10")
        side = exercise.get("side", given.get("side"))
    rest = exercise.get("rest_s")
    rest = given.get("rest") if rest is None else f"{rest:g}s" if rest else None
    label = " ".join(str(exercise["label"]).replace('"', "'").replace("\\", "/").split())
    parts = [exercise["code"], f"sets={sets}", amount]
    parts += [f"side={side}"] if side else []
    parts += [f"rest={rest}"] if rest else []
    return " ".join([*parts, f'"{label}"'])


def _swapped(method: Any, swap: dict[str, Any], lang: str) -> dict[str, Any]:
    """The exercise a swap brings in: the group's dose, with what the athlete chose over it."""
    member = _member(method, swap["with"])
    own = {k: swap[k] for k in AMOUNTS if k in swap}
    if "reps" in own or "time" in own:
        member = {k: v for k, v in member.items() if k not in ("reps", "time")}
    label = member.get("label") or method.agreements.names.get(swap["with"]) or {}
    # Every language, so a limit worded in one keeps the exercise out in the other.
    every = " ".join(str(v) for v in label.values())
    label = label.get(lang) or label.get("en") or swap["with"]
    return {**member, **own, "code": swap["with"], "label": label, "label_all": every}


def _offset(method: Any, kind: str, template: str, codes: set[str]) -> int:
    """The workout's place among those of its kind that hold an exercise of the group, so two
    sessions in one week do not turn at the same time."""
    holding = sorted(
        tid
        for tid, values in method.templates.items()
        if kind_of_template(tid) == kind
        and codes & {e.get("code") for e in values.get("exercises") or []}
    )
    return holding.index(template) if template in holding else 0


def kind_of_template(template: str) -> str | None:
    return next((k for k in KINDS if template.startswith(f"{k}_")), None)


def _turn(group: dict[str, Any], first: date, day: date, quiet: list[tuple[date, date]]) -> int:
    """How often the group has turned on ``day``. A heavy leg exercise keeps the turn it had
    when the quiet days before a race began."""
    if group["loaded"]:
        day = next((start for start, end in quiet if start <= day <= end), day)
    return max(0, _weeks(first, day)) // group["weeks"]


def _vary(
    lines: list[str], method: Any, kind: str, template: str, day: date, lang: str, held: set[str]
) -> dict[int, tuple[str, str]]:
    """Per line number the line that takes its turn and its group."""
    table = method.settings.get(workout_method.VARIATION)
    start = (method.agreements.choice.get("vary") or {}).get(kind)
    if not table or not start or day < (first := date.fromisoformat(start)):
        return {}
    groups = [g for g in table["groups"] if g["kind"] == kind]
    # Which groups go first changes with the slowest of them: a heavy exercise that came in
    # stays its own number of weeks.
    turned = _weeks(first, day) // max((g["weeks"] for g in groups), default=1)
    groups = groups[turned % len(groups) :] + groups[: turned % len(groups)] if groups else []
    codes = {_code(x) for x in lines}
    out: dict[int, tuple[str, str]] = {}
    for group in groups:
        members = group["exercises"]
        own = [m["code"] for m in members]
        for i, line in enumerate(lines):
            code = _code(line)
            if code not in own or code in held or i in out:
                continue
            if kind == "strength" and len(out) >= table["most"]:
                return out
            at = own.index(code) + _offset(method, kind, template, set(own))
            turn = _turn(group, first, day, method.agreements.quiet)
            for step in range(len(members)):
                new = members[(at + turn + step) % len(members)]
                if new["code"] == code:
                    break
                fitted = None
                if new["code"] not in codes:
                    fitted = _fits(method, workout_method.localised_exercises([new], lang)[0], day)
                if fitted is None:
                    continue
                before = members[(at + turn - 1) % len(members)]["code"]
                fresh = turn == 0 or before != new["code"]
                early = fresh and _weeks(first, day) == turn * group["weeks"]
                cap = table["intro_sets"] if group["loaded"] and early else None
                out[i] = (_line(line, fitted, cap), group["id"])
                codes.add(new["code"])
                break
    return out


def apply(
    lines: list[str],
    method: Any,
    *,
    kind: str,
    template: str | None,
    day: date,
    lang: str,
    only: set[str] | None = None,
) -> tuple[list[str], list[dict[str, str]]]:
    """A workout's exercise lines with the agreements for ``day``, and the lines that gave way.
    ``only``: no more than the swaps with these ids, and no variation (a session the athlete
    wrote)."""
    if method is None or method.agreements is None:
        return lines, []
    out, agreed = list(lines), []
    codes = {_code(x) for x in lines}
    held: set[str] = set()
    for swap in method.agreements.choice.get("swaps") or []:
        held |= {swap["replace"], swap["with"]}
        if not holds(swap, template, day) or (only is not None and swap["id"] not in only):
            continue
        for i, line in enumerate(lines):
            if _code(line) != swap["replace"] or swap["with"] in codes:
                continue
            fitted = _fits(method, _swapped(method, swap, lang), day)
            if fitted is None:
                continue
            out[i] = _line(line, fitted)
            codes.add(swap["with"])
            agreed.append({"was": line, "now": out[i], "by": swap["id"]})
    if template and only is None:
        turns = _vary(lines, method, kind, template, day, lang, held)
        for i, (now, group) in sorted(turns.items()):
            out[i] = now
            agreed.append({"was": lines[i], "now": now, "by": f"vary:{group}"})
    return out, agreed


def undo(lines: list[str], agreed: list[dict[str, str]]) -> list[str]:
    """The lines as they were before the agreements; one edited since stays as it is."""
    out = list(lines)
    for item in agreed:
        if item["now"] in out:
            out[out.index(item["now"])] = item["was"]
    return out


def codes_of(agreed: Any) -> list[tuple[str, str]]:
    """Which exercises gave way to which, to compare two versions of a session."""
    return sorted((_code(x["was"]), _code(x["now"])) for x in agreed or [])


# --- the planned sessions ----------------------------------------------------------------------


def of_session(row: dict[str, Any]) -> list[dict[str, str]]:
    """What a stored session remembers of the agreements."""
    workout = row.get("workout") or {}
    made = workout.get("template") if isinstance(workout.get("template"), dict) else {}
    made = (made or {}).get("built") or made or {}
    return list(workout.get(AGREED) or made.get(AGREED) or [])


def is_own(row: dict[str, Any], by_hand: set[int]) -> bool:
    """Whether the athlete decided what is in a planned session: no template built it, or its
    exercises were chosen for that day (``hand_set``), also when the app wrote it again since."""
    made = (row.get("workout") or {}).get("template")
    if not isinstance(made, dict) or not made:
        return True
    return row["version"] in by_hand or bool((made.get("built") or made).get(BY_HAND))


def for_own(method: Any, row: dict[str, Any]) -> Any:
    """``method`` for a session whose exercises the athlete chose: only the agreements that
    are in it already."""
    if method.agreements is None:
        return method
    there = {x["by"] for x in of_session(row)}
    choice = method.agreements.choice
    left = {
        "swaps": [s for s in choice.get("swaps") or [] if s["id"] in there],
        "vary": choice.get("vary") or {} if any(x.startswith("vary:") for x in there) else {},
    }
    return replace(
        method, agreements=None if _empty(left) else replace(method.agreements, choice=left)
    )


def _template_of(row: dict[str, Any], method: Any) -> tuple[str | None, str | None]:
    """(the template that built a session, or whose name it has; the language)."""
    from vibesynergy.query import workout_rerender

    made = (row.get("workout") or {}).get("template")
    made = made if isinstance(made, dict) else {}
    made = made.get("built") or made
    if made.get("id") and made["id"] != "fixed":
        return str(made["id"]), made.get("lang")
    for tid in method.templates:
        if kind_of_template(tid) is None:
            continue
        for lang in workout_method.LANGS:
            name = workout_method.word(method.values(tid).get("name"), lang)
            pattern = workout_rerender._name_pattern(name)
            if pattern and pattern.match(str(row.get("name") or "").strip()):
                return tid, lang
    return None, None


def _rewritten(
    row: dict[str, Any], method: Any, only: set[str] | None, language: str
) -> dict[str, Any] | None:
    """A planned session with the agreements of ``method``: only the lines they decide differ.
    None when nothing changes or it has no exercises."""
    from vibesynergy.query import exercise_time, garmin_strength, plan_lint, strength_fill

    text = strength_fill.unfilled(row)
    lines = text.split("\n")
    at = next((i for i, x in enumerate(lines) if x.strip().lower() == garmin_strength.MARKER), None)
    if at is None:
        return None
    end = next((i for i in range(at + 1, len(lines)) if not lines[i].strip()), len(lines))
    block = [x.strip() for x in lines[at + 1 : end]]
    sports = {garmin_strength.sport_line(k): k for k in ("mobility", "core")}
    kind = next((sports[x] for x in block if x in sports), "strength")
    template, lang = _template_of(row, method)
    lang = lang or language
    old = of_session(row)
    if only is not None:  # a session the athlete wrote: only what is new or gone
        kept = [x for x in old if x["by"] not in only]
        base = undo(block, [x for x in old if x["by"] in only])
    else:
        kept, base = [], undo(block, old)
    new, agreed = apply(
        base, method, kind=kind, template=template, day=row["date"], lang=lang, only=only
    )
    agreed = kept + agreed
    if new == block:
        return None
    before = exercise_time.minutes("\n".join(block))
    after = exercise_time.minutes("\n".join(new))
    rest = lines[end:]
    name = row["name"]
    if before and after and before != after:
        rest = [re.sub(rf"^- {before}m\b", f"- {after}m", x) for x in rest]
        if plan_lint.name_minutes(name) == before:
            name = plan_lint.restated(name, after)
    return {
        "id": row["id"],
        "date": row["date"],
        "name": name,
        "sport": row["sport"],
        "description": "\n".join([*lines[: at + 1], *new, *rest]),
        "agreed": agreed,
        "lines": [(a, b) for a, b in zip(block, new, strict=True) if a != b],
    }


def _ids(choice: dict[str, Any], other: dict[str, Any]) -> set[str]:
    """The swaps that are not the same in both choices."""
    mine = {s["id"]: s for s in choice.get("swaps") or []}
    theirs = {s["id"]: s for s in other.get("swaps") or []}
    return {k for k in {*mine, *theirs} if mine.get(k) != theirs.get(k)}


def hand_set(engine: Engine, plan_id: str) -> set[int]:
    """The plan versions that wrote one session's content (``plan_model.set_session``): an
    exercise somebody chose there for that day stays, also when it is one that gives way."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_version

    with engine.connect() as conn:
        found = conn.execute(
            select(plan_version.c.n, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id
            )
        ).all()
    return {r.n for r in found if isinstance(r.summary, dict) and "session" in r.summary}


def versions(engine: Engine, plan_id: str) -> set[int]:
    """The plan versions a change of the agreements wrote: a session the athlete moved or
    edited before is still their own after it."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_revision, plan_version

    with engine.connect() as conn:
        causes = conn.execute(
            select(plan_revision.c.id, plan_revision.c.cause).where(
                plan_revision.c.plan_id == plan_id
            )
        ).all()
        mine = {r.id for r in causes if isinstance(r.cause, dict) and KEY in r.cause}
        found = conn.execute(
            select(plan_version.c.n, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id
            )
        ).all()
    return {r.n for r in found if isinstance(r.summary, dict) and r.summary.get("revision") in mine}


def changes(
    engine: Engine,
    data_dir: Any,
    today: date,
    choice: dict[str, Any],
    before: dict[str, Any],
) -> list[dict[str, Any]]:
    """The planned sessions after today that differ under ``choice``. A session the athlete
    wrote or changed follows only the swaps that differ from ``before``, never the variation:
    an exercise they put back later stays. Nothing is written."""
    from vibesynergy.query import equipment_plan, plan_changes, plan_model

    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        return []
    base = equipment.athlete(workout_method.load(engine), data_dir)
    method = with_choice(engine, base, choice)
    by_hand = hand_set(engine, plan_id)
    language = plan_changes.plan_language(data_dir)
    out = []
    rows = equipment_plan._rows(engine, plan_id, today + timedelta(days=1), date.max)
    for row in sorted(rows.values(), key=lambda r: (r["date"], r["id"])):
        mine = is_own(row, by_hand)
        found = _rewritten(row, method, _ids(choice, before) if mine else None, language)
        if found is not None:
            out.append({**found, "row": row, BY_HAND: mine})
    return out


def _items(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``changes`` as a revision writes them; the session remembers what gave way."""
    out = []
    for c in found:
        workout = c["row"].get("workout") or {}
        made = workout.get("template") if isinstance(workout.get("template"), dict) else None
        item: dict[str, Any] = {k: c[k] for k in ("id", "date", "name", "sport", "description")}
        item["slot"] = c["row"].get("slot")
        item |= {k: v for k in ("layer", "origin") if (v := workout.get(k))}

        def marked(
            stamp: dict[str, Any], agreed: list[dict[str, str]], mine: bool = c[BY_HAND]
        ) -> dict[str, Any]:
            plain = {k: v for k, v in stamp.items() if k != AGREED}
            own = {BY_HAND: True} if mine else {}
            return {**plain, **({AGREED: agreed} if agreed else {}), **own}

        if made and made.get("built"):
            item["template"] = {**made, "built": marked(made["built"], c["agreed"])}
        elif made:
            item["template"] = marked(made, c["agreed"])
        elif c["agreed"]:
            item[AGREED] = c["agreed"]
        out.append(item)
    return out


def fit(
    engine: Engine,
    data_dir: Any,
    today: date,
    *,
    author: str,
    reason: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    revision: int | None = None,
) -> dict[str, Any]:
    """Let the planned sessions follow the stored agreements, as one revision (or into
    ``revision``). ``before`` and ``after``: the agreements before the change and as it
    wrote them, for the undo; a newer choice since then is not this change's."""
    from vibesynergy.query import horizon, plan_changes, plan_model, plan_revision

    choice = chosen(data_dir)
    out: dict[str, Any] = {"revision": revision, "changed": 0}
    plan_id = plan_model.current_plan_id(engine)
    read_at = plan_model.version_now(engine, plan_id)
    found = changes(engine, data_dir, today, choice, before or {})
    wrote = choice if after is None else after
    kit = {"after": wrote} | ({"before": before} if before is not None else {})
    if not plan_id or not found:
        # The season was just built with them: only the undo has to know.
        if plan_id and revision and before is not None and before != wrote:
            plan_revision.note_agreements(engine, int(revision), kit)
        return out
    shared: dict[str, Any] = {
        "reason": reason,
        "author": author,
        "today": today,
        "horizon_end": horizon.window(data_dir, today)[1],
        "sessions": _items(found),
        "language": plan_changes.plan_language(data_dir),
        "read_at": read_at,
    }
    if revision:
        plan_revision.amend(engine, int(revision), agreements=kit, **shared)
    else:
        item = {"kind": "settings", "settings": [KEY], "text": reason}
        cause = {"kind": "settings", "kinds": ["settings"], "text": reason, "items": [item]}
        done = plan_revision.apply(engine, cause={**cause, KEY: kit}, **shared)
        out["revision"] = done.get("revision")
    out["changed"] = len(found)
    return out


def restore(engine: Engine, data_dir: Any, revision: int, today: date | None = None) -> bool:
    """After the undo of a revision: when a change of the agreements caused it and nothing
    changed since, the agreements of before come back too. A session built in between, which
    that undo does not know, then follows them as well."""
    from sqlalchemy import select

    from vibesynergy import i18n
    from vibesynergy.core.timeutil import user_today
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder, plan_changes
    from vibesynergy.store.schema import plan_revision

    with engine.connect() as conn:
        cause = conn.execute(
            select(plan_revision.c.cause).where(plan_revision.c.id == int(revision))
        ).scalar()
    kit = (cause or {}).get(KEY)
    if data_dir is None or not isinstance(kit, dict) or "before" not in kit:
        return False
    with prefs.LOCK:
        if chosen(data_dir) != kit["after"]:
            return False
        stored = {**plan_builder.chosen_settings(data_dir), KEY: kit["before"]}
        prefs.save(data_dir, {"plan_builder": stored})
    tr = i18n.translator(plan_changes.plan_language(data_dir))
    fit(engine, data_dir, today or user_today(), author="athlete", reason=tr(REASON))
    return True


# --- the list on the schedule page, and one change to it ---------------------------------------


def _resolve(engine: Engine, value: Any, key: str) -> str:
    """An exercise by its Garmin code, its id or a name of the exercise library."""
    from vibesynergy.query import exercise_library

    text = str(value or "").strip()
    library = exercise_library.load(engine)
    found = library.entries.get(exercise_library.find(library, text) or "")
    if found and found.get("garmin") and text.upper() not in library.codes:
        return str(found["garmin"][0])
    if "/" in text:
        return text.upper()
    raise AgreementError(f"{key}: no exercise {text!r} in the library that a watch can show")


def changed(
    engine: Engine, choice: dict[str, Any], change: dict[str, Any], today: date
) -> dict[str, Any]:
    """The agreements with one change in them: ``{"set": swap}`` (with an ``id``: that one,
    where what is left out stays and an empty value takes it away), ``{"stop": id}`` or
    ``{"vary": {kind: true | false | day}}``."""
    if not isinstance(change, dict) or len(change) != 1 or set(change) - {"set", "stop", "vary"}:
        raise AgreementError("one change: set, stop or vary")
    swaps, vary = list(choice.get("swaps") or []), dict(choice.get("vary") or {})
    tomorrow = (today + timedelta(days=1)).isoformat()
    if "stop" in change:
        left = [s for s in swaps if s["id"] != change["stop"]]
        if len(left) == len(swaps):
            raise AgreementError("that agreement is not there any more")
        swaps = left
    elif "vary" in change:
        if not isinstance(change["vary"], dict) or not change["vary"]:
            raise AgreementError(f"vary: {', '.join(KINDS)}, each true or false")
        for kind, value in change["vary"].items():
            if value is False or value is None:
                vary.pop(kind, None)
            else:
                vary[kind] = (vary.get(kind) or tomorrow) if value is True else value
    else:
        given = change["set"]
        if not isinstance(given, dict):
            raise AgreementError("set: an agreement")
        old = next((s for s in swaps if given.get("id") and s["id"] == given["id"]), {})
        if given.get("with") and _resolve(engine, given["with"], "with") != old.get("with"):
            old = {k: v for k, v in old.items() if k not in AMOUNTS}  # its own dose
        elif given.get("reps") or given.get("time"):
            old = {k: v for k, v in old.items() if k not in ("reps", "time")}
        swap = {k: v for k, v in {**old, **given}.items() if v not in (None, "", [])}
        swap |= {k: _resolve(engine, swap.get(k), k) for k in ("replace", "with")}
        swap.setdefault("from", tomorrow)
        known = {t for t in workout_method.load(engine).templates if kind_of_template(t)}
        given_ids = given.get("workouts") or []
        if isinstance(given_ids, list) and (odd := [w for w in given_ids if w not in known]):
            raise AgreementError(f"workouts: no strength, core or mobility workout {odd[0]!r}")
        if swap.get("id"):
            if all(s["id"] != swap["id"] for s in swaps):
                raise AgreementError("that agreement is not there any more")
            swaps = [swap if s["id"] == swap["id"] else s for s in swaps]
        else:
            used = {s["id"] for s in swaps}
            swap["id"] = next(f"a{n}" for n in range(1, MOST + 2) if f"a{n}" not in used)
            swaps.append(swap)
    return validate({"swaps": swaps, "vary": vary})


def _named(engine: Engine, swap: dict[str, Any]) -> dict[str, Any]:
    said = names(engine, {swap["replace"], swap["with"]})
    return {**swap, "replace_name": said[swap["replace"]], "with_name": said[swap["with"]]}


def group_of(method: Any, one: str, two: str) -> dict[str, Any] | None:
    """The group both exercises are in, or None: then they are no equals."""
    for group in (method.settings.get(workout_method.VARIATION) or {}).get("groups") or []:
        if {one, two} <= {e["code"] for e in group["exercises"]}:
            return group
    return None


def page(engine: Engine, data_dir: Any) -> dict[str, Any]:
    """The list with what a form needs: the workouts and their exercises, what can take an
    exercise's place, and the groups that take turns."""
    from vibesynergy.query import exercise_library

    method = workout_method.load(engine)
    choice = chosen(data_dir)
    table = method.settings.get(workout_method.VARIATION) or {}
    workouts = []
    for tid, values in method.templates.items():
        kind = kind_of_template(tid)
        if kind is None or not values.get("exercises"):
            continue
        name = values.get("name") or {}
        workouts.append(
            {
                "id": tid,
                "kind": kind,
                "name": {
                    lang: re.sub(r"\s*\{\w+\}\s*(min\b|')?", "", workout_method.word(name, lang))
                    for lang in workout_method.LANGS
                },
                "exercises": [e["code"] for e in values["exercises"] if "/" in e["code"]],
            }
        )
    library = exercise_library.load(engine)
    exercises = [
        {"code": e["garmin"][0], "kind": e["category"], "name": dict(e["name"])}
        for e in library.entries.values()
        if e.get("garmin") and e["category"] in KINDS
    ]
    known = {e["code"] for e in exercises}
    more = {c for w in workouts for c in w["exercises"]} - known
    said = names(engine, more)
    exercises += [{"code": c, "kind": None, "name": said[c]} for c in sorted(more)]
    return {
        "swaps": [_named(engine, s) for s in choice.get("swaps") or []],
        "sided": sorted(
            e["code"] for g in table.get("groups") or [] for e in g["exercises"] if e.get("side")
        ),
        "vary": dict(choice.get("vary") or {}),
        "workouts": workouts,
        "exercises": exercises,
        "groups": [
            {
                "kind": g["kind"],
                "weeks": g["weeks"],
                "name": g["name"],
                "note": g["note"],
                "codes": [e["code"] for e in g["exercises"]],
            }
            for g in table.get("groups") or []
        ],
    }


def _considerations(
    engine: Engine, method: Any, change: dict[str, Any], choice: dict[str, Any]
) -> list[dict[str, Any]]:
    """What to weigh before a swap, for the athlete to decide: how the two differ, no equals,
    a heavy leg exercise that starts close to a race, and what keeps the new one out."""
    if "set" not in change:
        return []
    given = change["set"]
    ident = given.get("id") or choice["swaps"][-1]["id"]
    swap = next(s for s in choice["swaps"] if s["id"] == ident)
    out: list[dict[str, Any]] = []
    group = group_of(method, swap["replace"], swap["with"])
    out.append({"kind": "differs", "text": group["note"]} if group else {"kind": "no_equal"})
    first = date.fromisoformat(swap["from"])
    for start, end in _quiet(engine, method):
        if (group or {}).get("loaded") and start <= first <= end:
            out.append({"kind": "race", "date": end.isoformat()})
            break
    if _fits(method, _swapped(method, swap, "en"), first) is None:
        out.append({"kind": "kept_out"})
    return out


def preview(engine: Engine, data_dir: Any, change: dict[str, Any], today: date) -> dict[str, Any]:
    """What one change would do to the planned sessions. Nothing is written."""
    before = chosen(data_dir)
    choice = changed(engine, before, change, today)
    found = changes(engine, data_dir, today, choice, before)
    base = equipment.athlete(workout_method.load(engine), data_dir)
    method = with_choice(engine, base, choice)

    def label(line: str) -> str:
        return line.split('"')[1] if line.count('"') > 1 else _code(line)

    return {
        "changed": len(found),
        "sessions": [
            {
                "date": c["date"].isoformat(),
                "name": c["name"],
                "swaps": [{"was": label(a), "now": label(b)} for a, b in c["lines"]],
            }
            for c in found
        ],
        "considerations": _considerations(engine, method, change, choice),
        "per_exercise": dict(Counter(label(b) for c in found for _, b in c["lines"])),
    }


def save(rt: Any, change: dict[str, Any], today: date, author: str = "athlete") -> dict[str, Any]:
    """Store one change and let the plan follow, as one revision with one undo."""
    from vibesynergy.query import plan_changes

    data_dir = rt.settings.data_dir
    before = chosen(data_dir)
    choice = changed(rt.engine, before, change, today)
    plan_changes.save_settings(data_dir, {KEY: choice})
    done = plan_changes.follow(
        rt,
        settings=[KEY],
        author=author,
        today=today,
        agreements_before=before,
        agreements_after=choice,
    )
    return {
        "swaps": [_named(rt.engine, s) for s in choice["swaps"]],
        "vary": choice["vary"],
        "revision": done.get("revision"),
        "changed": (done.get(KEY) or {}).get("changed", 0),
        "waits": "behind" in done,
        "error": done.get("error"),
    }
