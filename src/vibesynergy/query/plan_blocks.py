"""A plan without a race (#1226, docs/design/plan-templates.md, "A block without a race").

A block is a template's base alone: twelve weeks in the method's own rhythm, a test in its last
week, and no build, peak, taper or race pace. The knowledge base says which blocks there are and
which methods can serve them (``[blocks]`` in the article ``plan-templates``); :func:`into` lends
one to the templates as a goal, so there is no second engine.
"""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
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


def kept(kb: dict[str, Any], goal: str) -> dict[str, Any]:
    """What the record of a block holds of the athlete's hours."""
    from vibesynergy.query.plan_templates import LESS_STRENGTH, MOST_WEEK, NO_LIGHT

    own = kb["goals"][goal]
    return {k: own[k] for k in (MOST_WEEK, NO_LIGHT, LESS_STRENGTH) if k in own}


LIGHT = ("core", "mobility")
TRIES = 6  # how often a block is made smaller to fit the hours, the last time to its least
CLOSE = 1.0  # minutes: a block that fits is made larger again until it is this near to what did not
BELOW = 0.65  # of the athlete's most hours: no block for less than that has more training
LITTLE = 240  # minutes a week: so much can still give less than nothing when the hours are few
QUARTER = 15  # minutes: the steps in which fewer hours are tried
FILLED = 0.95  # of its hours: no block has more training than this, for its easier weeks
ROUNDING = 0.01  # of an hour: a week's hours are kept in two decimals


def _own_light(maker: Any) -> list[str]:
    """The light work the method adds by itself, when the hours cover all training. What the
    athlete switched on follows what the hours cover (``plan_week_hours.counts``)."""
    from vibesynergy.query import plan_week_hours

    now = maker.asked.current
    if plan_week_hours.covers_of(now) != plan_week_hours.COVERS_ALL:
        return []
    return [k for k in LIGHT if (now.get(k) or {}).get("on") and k not in maker.asked.chosen]


def light_of(maker: Any) -> dict[str, Any]:
    """The settings with the light work of this block: without what its hours left no room for."""
    from vibesynergy.query.plan_templates import NO_LIGHT

    out = maker.kb["goals"][maker.asked.goal].get(NO_LIGHT) or ()
    return {**maker.asked.current, **{k: {"on": False} for k in out}}


def full(maker: Any, week: dict[str, Any]) -> float:
    """The hours of a week of a block next to the athlete's most: what counts in them, and the
    light work the method adds by itself."""
    own = _own_light(maker)
    light = sum(s["minutes"] for s in week["sessions"] if s["sport"] in own)
    return float(week["hours"]) + light / 60


def on_top(maker: Any, weeks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What comes on top of the athlete's hours, when a week is longer than those with it: the
    most minutes a week, and of what. A reason of the outlook, so the preview says it."""
    from vibesynergy.query import plan_week_hours

    given = maker.asked.current.get("hours_max")
    if not given:
        return []
    covers, most, what = plan_week_hours.covers_of(maker.asked.current), 0.0, set[str]()
    for week in weeks:
        beside = [s for s in week["sessions"] if not plan_week_hours.counts(s, (), covers, True)]
        minutes = sum(s["minutes"] for s in beside)
        if week["hours"] + minutes / 60 > float(given) + ROUNDING:
            most = max(most, minutes)
            what |= {s["sport"] if s["sport"] in (*LIGHT, "strength") else "fixed" for s in beside}
    if not most:
        return []
    return [{"code": "on_top", "minutes": round(most), "hours": float(given), "what": sorted(what)}]


def make(maker: Any) -> list[str]:
    """Make the block of a ``template_season`` maker, within the athlete's hours. Who does a
    little gets no less than who does nothing (``_Maker._never_less``, here for a whole block,
    after its hours): else it begins more calmly, when that brings no less than either and the
    same strength and light work are beside it."""
    from vibesynergy.query import plan_templates as pt
    from vibesynergy.query import template_season as ts

    before = maker.kb, maker.strength
    why, own = within_hours(maker), maker._athlete()
    if why or maker.origin is not None or maker.over_hours or not ts.does_little(own, LITTLE):
        return why

    def brings() -> tuple[Any, float, tuple[Any, ...]]:
        block = maker.kb["goals"][maker.asked.goal]
        beside = block.get(pt.NO_LIGHT), block.get(pt.LESS_STRENGTH), maker.over_hours
        return maker._brings(maker.laid), _trained(maker)[1], beside

    def begun(start: Any) -> tuple[Any, float, tuple[Any, ...]] | None:
        (maker.kb, maker.strength), maker.over_hours = before, False
        maker.begins = start
        return None if within_hours(maker) else brings()

    has, kept = brings(), dict(vars(maker))
    none = begun(ts.from_zero(own))
    worse = none and has[0][0] <= none[0][0] and ts.less(has[0], none[0])
    if none and worse and none[2] == has[2]:
        first = float(pt.rules_of(before[0], maker.asked.goal)["first_long_minutes"])
        for start in ts.calmer(own, first):
            maker.starts = {maker.asked.sports[0]: own}
            now = begun(start)
            if (
                now
                and now[2] == has[2]
                and not ts.less(now[0], none[0])
                and now[0][0] >= has[0][0]
                and now[1] >= has[1]
            ):
                return []
    vars(maker).update(kept)
    return []


def within_hours(maker: Any) -> list[str]:
    """Make the block of a ``template_season`` maker so that no week is above the athlete's most
    hours. What else counts in them (strength, fixed moments, the core and mobility the method
    adds by itself) is known once the weeks are there, so what there is gets less until all of it
    fits: first that core and mobility go, then strength goes from two to one session (FIT-5: one
    keeps what there is), and then the sport itself is less than is useful or than the athlete
    does now. Strength goes altogether when the first steps of the sport would not fit otherwise.
    Few hours are never refused: the smallest block is then made, and it says which weeks are
    over them."""
    from vibesynergy.query import plan_templates as pt

    goal, whole, origin = maker.asked.goal, maker.kb, maker.origin or {}
    given = maker.asked.current.get("hours_max")
    limit = 60 * float(given) if given else math.inf
    begin = min(float(origin.get(pt.MOST_WEEK) or math.inf), limit)
    if begin == math.inf:
        return list(maker._make())
    rules = pt.rules_of(whole, goal)
    first, grid = float(rules["first_week_minutes"]), float(rules["round_minutes"])
    useful = whole["goals"][goal]["enough"].get("minutes") or min(
        z["week_minutes"][0] for z in whole["goals"][goal]["sizes"].values()
    )
    useful = max(useful, maker._athlete().week or 0)
    usual = pt.method_of(whole, maker.asked.method, whole["goals"][goal]["sport"])["strength"]
    own = _own_light(maker)
    steps: list[tuple[list[str], int | None]] = [([], None)]
    if own:
        steps = [(own, None)] if origin.get(pt.NO_LIGHT) else [*steps, (own, None)]
    if maker.strength is None:  # of the athlete's own choice; else there is none to take out
        steps += [(own, n) for n in (1, 0) if n < max(usual.values())]
    if (was := origin.get(pt.LESS_STRENGTH)) is not None:
        steps = [s for s in steps if s[1] is not None and s[1] <= was] or steps

    def made(most: float, light: list[str], strength: int | None) -> list[str]:
        block = {**whole["goals"][goal], pt.MOST_WEEK: most}
        if light:
            block[pt.NO_LIGHT] = light
        if strength is not None:
            block[pt.LESS_STRENGTH] = maker.strength = strength
        maker.kb = {**whole, "goals": {**whole["goals"], goal: block}}
        return list(maker._make())

    def fit(
        light: list[str],
        strength: int | None,
        begin: float = begin,
        limit: float = limit,
        best: tuple[int, float] | None = None,
    ) -> tuple[list[str], float] | None:
        """The largest block with this beside it, with its most minutes; None when none fits.
        ``best``: what another one brings, so one that is far from it is not made larger."""
        last = strength is not None or (light, strength) == steps[-1]
        most, least, over = begin, first if last else useful, None
        why, above = list[str](), 0.0
        for n in range(1, TRIES + 1):
            why = made(most, light, strength)
            above = 60 * maker.fullest - limit  # also of a plan under way, which is always made
            less = min(most, maker.in_sport) - above
            if above <= 60 * ROUNDING or most <= least:
                break
            over = most  # this much is too much
            # A few minutes less make the same rounded workouts: each step is larger than the one
            # before, and nothing else is taken out before the smallest block was tried.
            most = max(min(less, most - n * grid), least) if n < TRIES - 1 else least
        if not set(why) - {"hours"} and above <= 60 * ROUNDING and over is not None:
            if best and not why:
                state, minutes = _trained(maker)
                more = (over - most + QUARTER) * len(maker.season["weeks"])
                if state <= best[0] and minutes + more < best[1]:
                    return why, most
            return _larger(maker, partial(made, light=light, strength=strength), most, over, limit)
        return (why, most) if set(why) - {"hours"} or above <= 60 * ROUNDING else None

    for light, strength in steps:
        if (found := fit(light, strength)) is None:
            continue
        why = found[0]
        if why or maker.origin is not None or limit == math.inf:
            return why  # a plan under way stays as it was laid out
        again = partial(made, light=light, strength=strength)
        small = first if (light, strength) == steps[-1] else None
        return _fullest(maker, partial(fit, light, strength), again, limit, small)
    maker.over_hours = True
    return made(min(first, begin), *steps[-1])


def _trained(maker: Any) -> tuple[int, float]:
    """What the block that was just made brings: how its outlook reads, and the minutes of its
    sport."""
    season, sport = maker.season, maker.asked.sports[0]
    weeks = season["weeks"]
    minutes = sum(s["minutes"] for w in weeks for s in w["sessions"] if s["sport"] == sport)
    return ("not_enough", "tight", "on_course").index(season["outlook"]["state"]), minutes


def _fullest(maker: Any, fit: Any, made: Any, limit: float, small: float | None) -> list[str]:
    """The block that was just made, or the one for fewer hours whose outlook is better, or that
    has more training with the same outlook: so more hours never give less. It can be there
    since a smaller size is taken as soon as it fits, while with fewer hours a larger one was
    made to fit, and since whole workouts can fill a smaller week better. ``small``: the minutes
    of the smallest block, which is made when nothing fits the hours, and can fit these."""
    asked, best, kept = maker.asked, _trained(maker), dict(vars(maker))
    own, name = maker._athlete(), maker.season["builder"]["size"]
    same = math.inf  # from so many minutes on the largest size comes out as it did
    if name == maker._sizes(own)[0]:
        high = maker.kb["goals"][asked.goal]["sizes"][name]["week_minutes"][1]
        same = max(own.week or 0, high, 60 * maker.fullest)
    begin = math.ceil(limit / QUARTER) * QUARTER - QUARTER
    for less in range(begin, int(BELOW * limit), -QUARTER):
        if best[0] == 2 and best[1] >= FILLED * less * len(kept["season"]["weeks"]):
            break
        if less >= same:
            continue
        maker.asked = replace(asked, current={**asked.current, "hours_max": less / 60})
        if now := fit(less, less, best):
            fits = not now[0] and _trained(maker) > best
            other = (maker.season["builder"]["size"], now[1]) if fits else None
        else:
            other = (maker._sizes(maker._athlete())[-1], min(small, less)) if small else None
        maker.asked = asked
        if other is None:
            continue
        maker.size = other[0]  # it is judged as a block for the athlete's own hours
        fits = not made(other[1]) and 60 * maker.fullest - limit <= 60 * ROUNDING
        maker.size = None
        if fits and (brings := _trained(maker)) > best:
            best, kept = brings, dict(vars(maker))
    vars(maker).update(kept)
    return []


def _larger(
    maker: Any, made: Any, fits: float, over: float, limit: float
) -> tuple[list[str], float]:
    """The largest block that fits between one that does (``fits``, its minutes of the sport) and
    one that does not (``over``): the steps down are large, so they can go past it."""
    while over - fits > CLOSE:
        middle = (fits + over) / 2
        why = made(middle)
        if not set(why) - {"hours"} and 60 * maker.fullest - limit <= 60 * ROUNDING:
            fits = middle
        else:
            over = middle
    return list(made(fits)), fits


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


RACE_ONLY = ("distance", "type", "custom", "taper_weeks")  # settings that say how to race


def told(settings: dict[str, Any], given: Any = ()) -> dict[str, Any]:
    """Builder settings as an AI coach may read them: a plan without a race has no distance, kind
    of course or taper. Those are defaults, or left over from a race before. In a plan without a
    race that is no block, what the athlete chose (``given``) still counts."""
    goal = settings.get("goal") or {}
    if not goal.get("none"):
        return settings
    given = () if goal.get(BLOCK) else given
    return {k: v for k, v in settings.items() if k not in RACE_ONLY or k in given}


def told_now(
    engine: Engine, chosen: dict[str, Any], today: date, lang: str = "nl"
) -> dict[str, Any]:
    """The settings as the plan is made from them: what the athlete did not choose is what the
    method adds by itself, without what the hours of a block left no room for."""
    from vibesynergy.query import plan_builder, plan_custom_distance, plan_methods, plan_model
    from vibesynergy.query import plan_next_block as pn
    from vibesynergy.query import template_season as ts
    from vibesynergy.query.plan_templates import LESS_STRENGTH, NO_LIGHT

    current = {**plan_builder.defaults(engine, today), **chosen}
    defn = plan_methods.get(engine, current.get("method"))
    if defn is not None:
        judged = plan_custom_distance.shown(engine, current)
        about = plan_methods.card_info(defn, judged.get("sport"), judged.get("distance"), lang)
        plan_builder.complete_options(current, chosen, about)
    plan_id = plan_model.current_plan_id(engine)
    record = ts.stored(engine, plan_id) or {}
    if asked(current):  # a block ends with a test, also of a method that has none in a season
        current["tests"] = bool(chosen.get("tests", True))
    elif "taper_weeks" not in chosen and (taper := ts.taper_of(engine, plan_id, record, current)):
        current["taper_weeks"] = taper
    if asked(current) and record.get("key") == key(
        current, until := date.fromisoformat(current["goal"][UNTIL])
    ):
        first = date.fromisoformat(record["first"])
        found = pn.tests_in(engine, current["sport"], first, until)
        current["tests"] = any((s["status"] or "planned") != "skipped" for s in found)
        for light in record.get(NO_LIGHT) or ():
            if light not in chosen:
                current[light] = {"on": False, "left_out": "no room in the hours"}
        if record.get(LESS_STRENGTH) is not None:
            current["strength_a_week"] = record[LESS_STRENGTH]
    return told(current, chosen)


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
