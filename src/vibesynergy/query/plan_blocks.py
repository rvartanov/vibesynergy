"""A plan without a race (#1226, docs/design/plan-templates.md, "A block without a race").

A block is a template's base alone: twelve weeks in the method's own rhythm, a test in its last
week, and no build, peak, taper or race pace. The knowledge base says which blocks there are and
which methods can serve them (``[blocks]`` in the article ``plan-templates``); :func:`into` lends
one to the templates as a goal, so there is no second engine.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine

FIT, BASE = "fit", "base"
KINDS = (FIT, BASE)
SPORTS = ("run", "ride", "swim")


def goals(kb: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The blocks of the knowledge base by their goal (``fit_run``). An article of the
    athlete's own from before this has none."""
    return dict(kb.get("blocks", {}).get("goals", {}))


def ident(kind: str, sport: str) -> str:
    return f"{kind}_{sport}"


def into(kb: dict[str, Any], goal: str) -> dict[str, Any]:
    """``kb`` with this block as one of its goals, and with the methods that can serve it, as
    they train in it. Any other goal: ``kb`` as it is."""
    block = goals(kb).get(goal)
    if block is None or goal in kb["goals"]:
        return kb
    table, sport = kb["blocks"], block["sport"]
    like = kb["goals"][block["of"]]
    sizes = block.get("sizes") or list(like["sizes"])
    lent = {
        "block": True,
        "level": False,
        "race": like["race"],
        "in_metres": like.get("in_metres", False),
        "weeks": table["weeks"],
        "taper_weeks": 0,
        "long_race": [],
        "taper_keys": [],
        "long": {},
        "tight_share": 0.0,  # less than is useful is said, and never refused
        **{k: v for k, v in block.items() if k != "methods"},
        "sizes": {
            s: {k: v for k, v in like["sizes"][s].items() if k != "long_race"} for s in sizes
        },
    }
    methods = {name: _method(kb, name, sport, own, table) for name, own in block["methods"].items()}
    return {**kb, "goals": {**kb["goals"], goal: lent}, "methods": methods}


def kept(kb: dict[str, Any], goal: str) -> dict[str, float]:
    """What the record of a block holds of the athlete's hours."""
    from vibesynergy.query.plan_templates import LESS_STRENGTH, MOST_WEEK

    return {k: kb["goals"][goal][k] for k in (MOST_WEEK, LESS_STRENGTH) if k in kb["goals"][goal]}


TRIES = 6  # how often a block is made smaller to fit the hours


def within_hours(maker: Any) -> list[str]:
    """Make the block of a ``template_season`` maker so that no week is above the athlete's most
    hours. What else counts in them (strength, fixed moments) is known once the weeks are
    there, so what there is gets less until all of it fits. Strength goes from two to one
    session before the sport itself is less than is useful (FIT-5: one keeps what there is), and
    goes altogether when the first steps of the sport would not fit otherwise. Few hours are
    never refused: the smallest block is then made, and it says which weeks are over them."""
    from vibesynergy.query import plan_templates as pt
    from vibesynergy.query.plan_builder import HOURS_TOLERANCE

    goal, whole, origin = maker.asked.goal, maker.kb, maker.origin or {}
    given = maker.asked.current.get("hours_max")
    limit = 60 * float(given) if given else math.inf
    begin = min(float(origin.get(pt.MOST_WEEK) or math.inf), limit)
    if begin == math.inf:
        return list(maker._make())
    first = float(pt.rules_of(whole, goal)["first_week_minutes"])
    useful = whole["goals"][goal]["enough"].get("minutes") or min(
        z["week_minutes"][0] for z in whole["goals"][goal]["sizes"].values()
    )
    usual = pt.method_of(whole, maker.asked.method, whole["goals"][goal]["sport"])["strength"]
    fewer: list[int | None] = [None]
    if maker.strength is None:  # of the athlete's own choice; else there is none to take out
        fewer += [n for n in (1, 0) if n < max(usual.values())]
    if origin.get(pt.LESS_STRENGTH) in fewer:
        fewer = fewer[fewer.index(origin.get(pt.LESS_STRENGTH)) :]

    def made(most: float, strength: int | None) -> list[str]:
        block = {**whole["goals"][goal], pt.MOST_WEEK: most}
        if strength is not None:
            block[pt.LESS_STRENGTH] = maker.strength = strength
        maker.kb = {**whole, "goals": {**whole["goals"], goal: block}}
        return list(maker._make())

    for strength in fewer:
        why, above = list[str](), 0.0
        most, least = begin, first if strength is not None or len(fewer) == 1 else useful
        for _ in range(TRIES):
            why = made(most, strength)
            above = 60 * maker.fullest - limit  # also of a plan under way, which is always made
            less = min(most, maker.in_sport) - above
            if above <= 0 or most <= least:
                break
            most = max(less, least)
        if set(why) - {"hours"} or above <= 60 * HOURS_TOLERANCE:
            return why
    maker.over_hours = True
    return made(min(first, begin), fewer[-1])


def _method(
    kb: dict[str, Any], name: str, sport: str, own: dict[str, Any], table: dict[str, Any]
) -> dict[str, Any]:
    from vibesynergy.query import plan_templates

    m = plan_templates.method_of(kb, own.get("like", name), sport)
    keys = own.get("keys") or m["keys"][own["keys_of"]]
    m = {k: v for k, v in m.items() if k not in ("by_sport", "by_goal", "goal_tests", "long_race")}
    merged = {k: {**m[k], **own[k]} for k in ("week_shares", "strength") if k in own}
    ladder = {
        size: {"build": [], "peak": None, "second": [], **rungs} for size, rungs in keys.items()
    }
    return {
        **m,
        **merged,
        "weeks": table["weeks"],
        "build_weeks": 0,
        "peak_weeks": 0,
        "tests": table["tests"],
        "test_share_max": max(table["test_share_max"], m["test_share_max"]),
        "test_easy_share": min(table["test_easy_share"], m["easy_share_week"]),
        "keys": {sport: ladder},
    }


# --- the builder's settings -------------------------------------------------------------------

BLOCK, UNTIL = "block", "until"  # in the goal without a race: which block, and its last day
MARK = ":block:"  # in the key of a plan (``template_season``)
ANSWER = "block"  # the plan form's goal: ``block:fit:run``


def stored(goal: dict[str, Any]) -> dict[str, str]:
    """What a goal without a race keeps of a block, checked; nothing when it asks none."""
    if not goal.get(BLOCK):
        return {}
    if goal[BLOCK] not in KINDS:
        raise ValueError(f"plan_builder.goal.block: one of {', '.join(KINDS)}")
    until = date.fromisoformat(str(goal.get(UNTIL)))
    if until.weekday() != 6:
        raise ValueError("plan_builder.goal.until: a block ends on a Sunday")
    return {BLOCK: goal[BLOCK], UNTIL: until.isoformat()}


def asked(current: dict[str, Any]) -> str | None:
    """The block the settings ask (``fit_run``), None for any other goal."""
    goal, sport = current.get("goal") or {}, current.get("sport")
    return ident(goal[BLOCK], sport) if goal.get(BLOCK) and sport in SPORTS else None


def load(engine: Engine | None, current: dict[str, Any]) -> dict[str, Any]:
    """The templates' article, with the block the settings ask as one of its goals."""
    from vibesynergy.query import plan_templates

    return into(plan_templates.load(engine), asked(current) or "")


def serves(engine: Engine | None, block: str, method: str) -> bool:
    """Whether this method has a base without a race: with plan templates only."""
    from vibesynergy.query import plan_templates, template_season

    found = goals(plan_templates.load(engine)).get(block) or {}
    return template_season.enabled() and method in found.get("methods", {})


def key(current: dict[str, Any], until: date) -> str | None:
    """What a block is for, as the key of its plan; None for a goal with a race."""
    if asked(current) is None:
        return None
    parts = (current["sport"], BLOCK, current["goal"][BLOCK], current.get("method") or "", until)
    return ":".join(str(p) for p in parts)


def is_key(text: str) -> bool:
    return MARK in text


def answered(value: Any) -> tuple[str, str] | None:
    """The kind and the sport of a block chosen in the plan form; None for another goal."""
    parts = str(value or "").split(":")
    fits = len(parts) == 3 and parts[0] == ANSWER and parts[1] in KINDS and parts[2] in SPORTS
    return (parts[1], parts[2]) if fits else None


def last_day(engine: Engine | None, first: date) -> date:
    """The Sunday on which a block that begins on the Monday ``first`` ends."""
    from vibesynergy.query import plan_templates

    weeks = int(plan_templates.load(engine)["blocks"]["weeks"])
    return first + timedelta(days=7 * weeks - 1)


def chosen(
    engine: Engine | None,
    value: Any,
    now: dict[str, Any],
    today: date | None,
    again: str | None = None,
) -> dict[str, Any] | None:
    """The settings of a block chosen in the plan form; None for another goal. A block that is
    under way keeps its last day, unless the athlete starts it again (``again``: its Monday)."""
    from vibesynergy.core.timeutil import user_today
    from vibesynergy.query import template_season

    found = answered(value)
    if found is None:
        return None
    kind, sport = found
    first = template_season.next_start(today or user_today())
    was = (now.get("goal") or {}).get(UNTIL)
    same = asked(now) == ident(kind, sport) and was and date.fromisoformat(was) >= first
    until = was if same and not again else last_day(engine, first).isoformat()
    return {"goal": {"none": True, BLOCK: kind, UNTIL: until}, "sport": sport}


def form(
    engine: Engine, info: dict[str, Any], today: date, language: str, known: dict[str, Any]
) -> list[dict[str, Any]]:
    """The goals without a race of the plan form, each with its sports as ``kinds``: the last
    day, the methods (one that cannot serve it has a reason), and the one to begin with.
    ``known``: the methods of the knowledge base."""
    from vibesynergy import i18n
    from vibesynergy.query import plan_methods, plan_templates, plan_texts, workout_method
    from vibesynergy.query import template_season as ts

    article, workout = plan_templates.load(engine), workout_method.load(engine)
    now, tr = info["settings"], i18n.translator(language)
    offered = {s: plan_methods.offered(engine, s, None, workout, known, language) for s in SPORTS}

    def row(kind: str, sport: str) -> dict[str, Any]:
        goal = ident(kind, sport)
        kb = into(article, goal)
        setting = chosen(engine, f"{ANSWER}:{kind}:{sport}", now, today)
        current = {**now, **(setting or {})}
        until = date.fromisoformat(current["goal"][UNTIL])
        methods = []
        for m in offered[sport]:
            if not m["season"]:
                continue
            fits = m["id"] in article["blocks"]["goals"][goal]["methods"]
            asks = {**current, "method": m["id"]}
            running = ts.under_way(engine, today, asks, until) if fits else None
            methods.append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "reason": None if fits else f"no_{kind}",
                    "under_way": running and {"since": running["first"], "template": True},
                }
            )
        fits = [m["id"] for m in methods if m["reason"] is None]
        best = article["blocks"]["goals"][goal]["first_choice"]
        first = best if best in fits else next(iter(fits), None)
        codes = ts.unfit(engine, kb, {**info, "settings": {**current, "method": first}}, today)
        return {
            "id": sport,
            "sport": sport,
            "name": title(kind, sport, tr),
            "date": until.isoformat(),
            "method": first,
            "methods": methods,
            "reason": None if first else ts.METHOD,
            "lacks": plan_texts.unfit(codes, language, alone=True) if codes else None,
        }

    out: list[dict[str, Any]] = []
    mine = asked(now)
    for kind in KINDS:
        rows = [row(kind, s) for s in SPORTS if ident(kind, s) in goals(article)]
        if rows:
            own = next((r["id"] for r in rows if ident(kind, r["id"]) == mine), None)
            sport = now.get("sport") if now.get("sport") in SPORTS else None
            at = own or sport or rows[0]["id"]
            first = next((r for r in rows if r["id"] == at), rows[0])
            out.append(
                {
                    **first,
                    "id": f"{ANSWER}:{kind}",
                    "block": kind,
                    "kind": at,
                    "kinds": rows,
                    "weeks": article["blocks"]["weeks"],
                }
            )
    return out


def form_goal(current: dict[str, Any]) -> str | None:
    """The goal of the settings as the form names it, when it is a block."""
    return f"{ANSWER}:{current['goal'][BLOCK]}" if asked(current) else None


def no_weeks(current: dict[str, Any]) -> Exception | None:
    """Why the plan without a race of these settings is not made again; None when another
    builder can answer for it."""
    from vibesynergy.query import plan_builder, template_season

    if asked(current) is None:
        return None
    if not template_season.enabled():
        return plan_builder.InputError(
            "Your plan without a race stays as it is until its last day: making it again is "
            "switched off here. You can still change single workouts in the calendar."
        )
    if current.get(template_season.SETTING) != template_season.TEMPLATE:
        return None
    return plan_builder.InputError(
        "No full week is left in your block. Make your next block in the plan form: your change "
        "counts from there."
    )


def last_day_of(engine: Engine, plan_id: str | None) -> date | None:
    """The day a plan that was made without a race ends; None for any other plan."""
    from vibesynergy.query import template_season

    record = template_season.stored(engine, plan_id) or {}
    found = str(record.get("key") or "")
    return date.fromisoformat(found.rpartition(":")[2]) if is_key(found) else None


# --- words ------------------------------------------------------------------------------------


def name(current: dict[str, Any], language: str) -> str:
    """What a plan without a race is called; empty for a goal with one."""
    from vibesynergy import i18n

    goal, tr = current.get("goal") or {}, i18n.translator(language)
    return title(goal[BLOCK], str(current.get("sport")), tr) if asked(current) else ""


def title(kind: str, sport: str, tr: Any) -> str:
    names = {
        (FIT, "run"): tr("Stay fit: running"),
        (FIT, "ride"): tr("Stay fit: cycling"),
        (FIT, "swim"): tr("Stay fit: swimming"),
        (BASE, "run"): tr("A base: running"),
        (BASE, "ride"): tr("A base: cycling"),
        (BASE, "swim"): tr("A base: swimming"),
    }
    return str(names[kind, sport])


def noted(current: dict[str, Any]) -> dict[str, str]:
    """What the note on the goal of a plan says more for a block."""
    goal = current.get("goal") or {}
    return {BLOCK: goal[BLOCK], UNTIL: goal[UNTIL]} if asked(current) else {}
