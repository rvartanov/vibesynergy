"""Plan templates: a whole season from a method and a goal (docs/design/plan-templates.md).

:func:`season` puts the weeks together from the knowledge-base article ``plan-templates``,
counting back from the race; :func:`card` adds each week up from the steps of its workouts;
:func:`faults` names what breaks a rule. A template with a fault is not used.

A template fixes the effort of every step. :func:`measured` gives the workout method in which
an effort is a target in pace, heart rate or power, so one season exists in every measure. The
load comes from the effort, so a workout counts the same in each.

Nothing here reads or writes an athlete's plan: the plan builder does not use it yet.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from dataclasses import replace
from itertools import pairwise
from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import season_method, workout_library, workout_method
from vibesynergy.query.workout_method import EFFORT, Method

SLUG = "plan-templates"
MEASURES = ("pace", "heart_rate", "power")
FEEL = "feel"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
#: The threshold a measure needs per sport, and the target of a step in it.
THRESHOLD = {
    ("run", "pace"): "threshold_pace",
    ("run", "heart_rate"): "lthr",
    ("run", "power"): "threshold_power",
    ("ride", "heart_rate"): "lthr",
    ("ride", "power"): "ftp",
    ("swim", "pace"): "css",
}
TARGET = {"pace": "pct_pace", "heart_rate": "pct_lthr", "power": "pct_ftp"}
STRENGTH = "strength"


class Unknown(LookupError):
    """There is no template for this method, goal and size."""


def load(engine: Engine | None = None) -> dict[str, Any]:
    """The article's tables: from the knowledge base, else as shipped with the app."""
    from sqlalchemy import select

    from vibesynergy.query import kb_seeds
    from vibesynergy.store.schema import kb_article

    if engine is not None:
        with engine.connect() as conn:
            row = conn.execute(
                select(kb_article.c.body_md, kb_article.c.status).where(kb_article.c.slug == SLUG)
            ).first()
        if row is not None and row.status == "active":
            found = season_method.parse(row.body_md)
            if found:
                return found
    text = next(s.body_md for s in kb_seeds.load() if s.slug == SLUG)
    block = text.split("```toml\n", 1)[1].split("```", 1)[0]
    return tomllib.loads(block)


# --- effort and measure ----------------------------------------------------------------------


def choose(kb: dict[str, Any], method: str, sport: str, thresholds: Any, wanted: str = "") -> str:
    """The measure for a sport: the athlete's wish, else the method's own order, and in both
    cases only one there is a threshold for. Without any of them the workouts go by feel."""
    order = [wanted, *kb["methods"][method]["basis"], *MEASURES]
    for measure in order:
        if THRESHOLD.get((sport, measure)) in thresholds:
            return measure
    return FEEL


def targets(kb: dict[str, Any], sport: str, measure: str, race: str) -> dict[str, dict[str, Any]]:
    """Per effort its target in ``measure``, or how it should feel when it has none."""
    out: dict[str, dict[str, Any]] = {}
    for effort, found in kb["measures"][sport].items():
        values = found.get(race) or {} if effort == "race" else found
        if bounds := values.get(measure):
            target = {"type": TARGET[measure], "low": bounds[0], "high": bounds[1]}
            out[effort] = {"target": target}
        else:
            out[effort] = {"rpe": values.get("rpe")}
    return out


def measured(kb: dict[str, Any], base: Method, sport: str, measure: str, race: str) -> Method:
    """The workout method with the templates' workouts, every step in ``measure``."""
    templates = {**base.templates, **kb["workouts"]}
    for ident, efforts in kb["steps"].items():
        values = templates[ident]
        steps = {
            name: {**step, EFFORT: efforts[name]} if name in efforts else step
            for name, step in {**{key: {} for key in efforts}, **values["steps"]}.items()
        }
        templates[ident] = {**values, "steps": steps}
    settings = {**base.settings, EFFORT: targets(kb, sport, measure, race)}
    return replace(base, templates=templates, settings=settings)


# --- the season ------------------------------------------------------------------------------


def _round(value: float, to: int) -> int:
    return int(value / to + 0.5) * to


def _kinds(m: dict[str, Any], taper_weeks: int, weeks: int) -> list[tuple[int, str, str]]:
    """(weeks to the race, kind, phase) from the first week to the race week."""
    peak_from = taper_weeks + m["peak_weeks"]
    build_from = peak_from + m["build_weeks"]
    out = []
    for left in range(weeks - 1, -1, -1):
        phase = "base" if left >= build_from else "build" if left >= peak_from else "peak"
        if left == 0:
            out.append((left, "race", "race"))
        elif left < taper_weeks:
            out.append((left, "taper", "taper"))
        elif phase == "peak":
            out.append((left, "peak", "peak"))
        else:
            rest = left % m["recovery_every"] == 0 and left != weeks - 1
            out.append((left, "recovery" if rest else "load", phase))
    return out


def _long(rules: dict[str, Any], size: dict[str, Any], goal: dict[str, Any], m: Any, kinds: Any):
    """The minutes of the long session per week: even growth over the load weeks."""
    n = sum(kind == "load" for _, kind, _ in kinds)
    start, top = size["long_from"], size["long_to"]
    grow = min((top / start) ** (1 / max(n, 1)), 1 + rules["long_growth"])
    step, done, last = rules["round_minutes"], 0, float(start)
    out = []
    for _, kind, _ in kinds:
        if kind == "load":
            done += 1
            last = min(start * grow**done, top)
            out.append(_round(last, step))
        elif kind == "recovery":
            out.append(_round(last * m["recovery_long_share"], step))
        elif kind == "race":
            out.append(0)
        else:
            out.append(_round(last * goal["long"][f"{kind}_share"], step))
    return out


def _key(entry: list[Any]) -> tuple[str, dict[str, Any]]:
    return entry[0], {"reps": entry[1], "work_min": entry[2]}


def _at(ladder: list[Any], n: int) -> Any:
    """Step ``n`` of a ladder; past its end the last step stays."""
    return ladder[min(n, len(ladder) - 1)]


def _minutes(method: Method, template: str, params: dict[str, Any]) -> int:
    return round(sum(s * n for _, s, n in _pieces(build(method, template, params))) / 60)


def season(
    kb: dict[str, Any],
    base: Method,
    method: str,
    goal: str,
    size: str,
    *,
    weeks: int | None = None,
) -> dict[str, Any]:
    """The template: its weeks with their sessions, the first week first. Each session has
    its day, role, rank (1 matters most), workout and parameters."""
    try:
        m, g = kb["methods"][method], kb["goals"][goal]
        z, keys = g["sizes"][size], m["keys"][g["sport"]][size]
    except KeyError as exc:
        raise Unknown(f"no template for {method}, {goal}, {size}: {exc}") from exc
    rules, day = kb["rules"], m["week"]
    any_measure = measured(kb, base, g["sport"], FEEL, g["race"])
    kinds = _kinds(m, g["taper_weeks"], weeks or m["weeks"])
    longs = _long(rules, z, g, m, kinds)
    work = [left for left, kind, _ in kinds if kind in ("load", "peak")][-len(g["long_race"]) :]
    loads = sum(kind == "load" for _, kind, _ in kinds)
    done, in_phase, seconds = 0, {"base": 0, "build": 0}, 0
    target = float(z["week_minutes"][0])
    out = []
    for (left, kind, phase), long in zip(kinds, longs, strict=True):
        sessions: list[dict[str, Any]] = []

        def add(role: str, on: str, ident: str, params: Any, rank: int, to: Any = sessions) -> None:
            to.append({"day": on, "role": role, "rank": rank, "template": ident, "params": params})

        if kind == "load":
            low, high = z["week_minutes"]
            target = low + (high - low) * done / max(loads - 1, 1)
            wanted = target
            done += 1
        else:
            wanted = target * m["week_shares"][kind]
        blocks = g["long_race"][work.index(left)] if left in work else None
        if blocks:
            params = {"minutes": long, "reps": blocks[0], "work_min": blocks[1]}
            add("long", day["long"], "run_long_race", params, 1)
        elif long:
            add("long", day["long"], "run_long", {"minutes": long}, 1)
        if kind == "load":
            add("key", day["key"], *_key(_at(keys[phase], in_phase[phase])), 2)
            in_phase[phase] += 1
            if phase == "build" and not blocks and seconds < len(keys["second"]):
                add("key", day["second"], *_key(keys["second"][seconds]), 4)
                seconds += 1
        elif kind == "peak":
            add("key", day["key"], *_key(keys["peak"]), 2)
        elif kind == "recovery":
            if left in m["tests"]:
                add("test", day["second"], "run_test", {}, 2)
            else:
                low = m["easy_minutes"]["recovery"][1]
                add("easy", day["key"], "run_strides", {"minutes": low}, 2)
        else:
            add("key", day["key"], *_key(g["taper_keys"][g["taper_weeks"] - 1 - left]), 2)
        used = sum(_minutes(any_measure, s["template"], s["params"]) for s in sessions)
        n = m["sessions"][kind] - len(sessions)
        low, high = m["easy_minutes"][kind]
        each = min(max(_round((wanted - used) / n, rules["round_minutes"]), low), high)
        taken = {s["day"] for s in sessions}
        free = [d for d in day["easy"] if d not in taken][:n]
        for i, on in enumerate(free):
            add("easy", on, "run_easy", {"minutes": each}, 3 if i == 0 else 6)
        starts = phase == "base" and len(out) < m["strength_start_weeks"]
        names = m["strength_templates"].get("start" if starts else phase) or []
        for i in range(m["strength"][f"load_{phase}" if kind == "load" else kind]):
            add(STRENGTH, day["strength"][i], names[i % len(names)], {}, 5 if i == 0 else 7)
        sessions.sort(key=lambda s: (DAYS.index(s["day"]), s["role"] == STRENGTH))
        out.append({"to_race": left, "kind": kind, "phase": phase, "sessions": sessions})
    return {
        "method": method,
        "goal": goal,
        "size": size,
        "sport": g["sport"],
        "race": g["race"],
        "weeks": out,
    }


# --- the card --------------------------------------------------------------------------------


def build(method: Method, template: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """The steps of a template's workout, each with its effort."""
    found = workout_library.template(template, method)
    if found is None:
        raise Unknown(f"no workout {template!r}")
    data = method.values(template)
    values = workout_method.Values(template, data, method.lang, method.settings)
    return found.build(values, **{**(data.get("params") or {}), **params})


def _pieces(steps: list[dict[str, Any]], times: int = 1) -> Iterator[tuple[dict, float, int]]:
    """Every step with its seconds and how often it comes."""
    for step in steps:
        if step.get("kind") == "repeat":
            yield from _pieces(step["steps"], times * int(step["times"]))
        else:
            yield step, float(step["duration_s"]), times


def _session(kb: dict[str, Any], method: Method, s: dict[str, Any]) -> dict[str, float]:
    total = work = load = 0.0
    counts = {"threshold": 0.0, "race": 0.0}
    for step, seconds, times in _pieces(build(method, s["template"], s["params"])):
        minutes = seconds * times / 60
        total += minutes
        effort = kb["efforts"].get(step.get(EFFORT))
        if effort is None:
            raise ValueError(f"{s['template']}: a step without an effort")
        load += minutes / 60 * effort["load"]
        if effort["above_easy"]:
            work += minutes
            counts[effort["counts"]] += minutes
    return {"minutes": total, "work": work, "load": load, **counts}


def card(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[dict[str, Any]]:
    """The season in numbers, a row per week, added up from the steps of the workouts."""
    rules = kb["rules"]
    method = measured(kb, base, template["sport"], FEEL, template["race"])
    rows = []
    longs: list[float] = [kb["goals"][template["goal"]]["sizes"][template["size"]]["long_from"]]
    before = None
    for week in template["weeks"]:
        runs = [s for s in week["sessions"] if s["role"] != STRENGTH]
        found = [(s, _session(kb, method, s)) for s in runs]
        minutes, work, load = (sum(x[key] for _, x in found) for key in ("minutes", "work", "load"))
        hard = [
            DAYS.index(s["day"])
            for s, x in found
            if x["threshold"] >= rules["hard_threshold_minutes"]
            or x["threshold"] + x["race"] >= rules["hard_race_minutes"]
        ]
        long = max((x["minutes"] for s, x in found if s["role"] == "long"), default=0.0)
        recent = max(longs[-rules["long_window_weeks"] :])
        row = {
            "to_race": week["to_race"],
            "kind": week["kind"],
            "phase": week["phase"],
            "minutes": minutes,
            "work": work,
            "load": load,
            "easy_share": 100 * (1 - work / minutes),
            "hard_days": hard,
            "sessions": len(runs),
            "long": long,
            "long_growth": long / recent - 1,
            "week_growth": minutes / before - 1 if before and week["kind"] == "load" else None,
            "strength": sum(s["role"] == STRENGTH for s in week["sessions"]),
        }
        rows.append(row)
        longs.append(long)
        before = minutes if week["kind"] == "load" else before
    return rows


def faults(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[str]:
    """What breaks a rule, in words; empty for a template that can be used."""
    rules, m = kb["rules"], kb["methods"][template["method"]]
    size = kb["goals"][template["goal"]]["sizes"][template["size"]]
    rows, out = card(kb, base, template), []
    for week, row in zip(template["weeks"], rows, strict=True):
        name = f"{row['to_race']} weeks to go"
        if row["easy_share"] < m["easy_share_week"]:
            out.append(f"{name}: only {row['easy_share']:.0f}% easy")
        if len(row["hard_days"]) > m["hard_days_max"]:
            out.append(f"{name}: {len(row['hard_days'])} hard days")
        if row["long_growth"] > rules["long_growth"] + 1e-9:
            out.append(f"{name}: the long session grows {100 * row['long_growth']:.0f}%")
        if (row["week_growth"] or 0) > rules["week_growth"] + 1e-9:
            out.append(f"{name}: the week grows {100 * row['week_growth']:.0f}%")
        if row["sessions"] != m["sessions"][row["kind"]]:
            out.append(f"{name}: {row['sessions']} sessions")
        if row["kind"] == "load" and "key" not in {s["role"] for s in week["sessions"]}:
            out.append(f"{name}: no key session")
        days = [s["day"] for s in week["sessions"] if s["role"] != STRENGTH]
        if len(set(days)) != len(days):
            out.append(f"{name}: two sessions on one day")
    hard = [7 * n + d for n, row in enumerate(rows) for d in row["hard_days"]]
    for a, b in pairwise(hard):
        if 24 * (b - a) < rules["hours_between"]:
            out.append(f"hard days {24 * (b - a)} hours apart in week {b // 7 + 1}")
    for phase in ("base", "build"):
        found = [r for r in rows if r["phase"] == phase]
        minutes = sum(r["minutes"] for r in found)
        share = 100 * (1 - sum(r["work"] for r in found) / minutes) if minutes else 100
        if share < m["easy_share_phase"]:
            out.append(f"{phase}: only {share:.0f}% easy")
    if max(r["long"] for r in rows) < size["long_to"]:
        out.append(f"the longest session is not {size['long_to']} minutes")
    race = [r for r in rows if r["work"] and r["kind"] == "race"]
    if not race:
        out.append("no race pace in the race week")
    return out
