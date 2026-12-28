"""Suggest a route for a planned run or ride (#315).

The planned length (or the planned time at the athlete's usual speed) is the length asked of
the router. ``brouter.suggest_routes`` gives one candidate per direction and
``brouter.suggest_past`` a few that pass a chosen place; the order here is a
measure of what was asked, not advice: the right length, no traffic signal or busy road to
cross in the hard blocks, the wanted surface, water and little or much climb when asked for,
little repeated way, few stops.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.config import Settings
from vibesynergy.query import brouter, routes
from vibesynergy.query.sport_family import classify
from vibesynergy.store.schema import activity_unified, plan_session

SURFACES = ("any", "paved", "unpaved")
HILLS = ("any", "flat", "hilly")
_PROFILES = {
    "run": dict.fromkeys(SURFACES, "hiking-mountain"),
    "ride": {"any": "trekking", "paved": "fastbike", "unpaved": "gravel"},
}
_PAVED = ("asphalt", "concrete", "paved", "paving_stones", "sett", "cobblestone", "metal")
_INDOOR = ("virtual", "indoor", "treadmill")
_MIN_ACTIVITIES = 3
_AHEAD_DAYS = 14
_HARD_ZONE = 4
_HARD_PCT = 90  # of the threshold


def is_on(settings: Settings) -> bool:
    return bool(settings.routing.get("url"))


def outdoor_family(sport: str | None) -> str | None:
    """``run`` or ``ride`` for a sport done on a route outdoors, else None."""
    if any(word in (sport or "").lower() for word in _INDOOR):
        return None
    family = classify(sport)
    return family if family in _PROFILES else None


def made_for(found: dict[str, Any]) -> str | None:
    """``run`` or ``ride``: what a route (``routes.summary``) was made for, from the routing
    profile it keeps; None when it does not say."""
    profile = (found["params"] or {}).get("profile")
    return next((f for f, by in _PROFILES.items() if profile in by.values()), None)


def _session(engine: Engine, session_id: str) -> dict[str, Any]:
    found = routes.holder(engine, session_id)
    if found is None and session_id.startswith(routes.OWN):
        raise ValueError("this route is not there any more")
    if found is None:
        raise ValueError(f"no planned session {session_id!r}")
    return found


def fits(engine: Engine, session_id: str) -> bool:
    """Whether the session is a run or ride outdoors."""
    return outdoor_family(_session(engine, session_id)["sport"]) is not None


def usual_speed(engine: Engine, family: str, today: date) -> float | None:
    """The athlete's median speed (m/s) in this sport over the last 90 days."""
    t = activity_unified
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.sport, t.c.distance_m, t.c.moving_s).where(
                t.c.local_date >= today - timedelta(days=90),
                t.c.local_date <= today,
                t.c.distance_m > 0,
                t.c.moving_s > 0,
            )
        ).all()
    speeds = [
        metres / seconds for sport, metres, seconds in rows if outdoor_family(sport) == family
    ]
    return median(speeds) if len(speeds) >= _MIN_ACTIVITIES else None


def _is_hard(step: dict[str, Any]) -> bool:
    target = step.get("target") or {}
    low = float(target.get("low") or 0)
    high = float(target.get("high") or low)
    if target.get("type") in ("hr_zone", "pace_zone"):
        return high >= _HARD_ZONE
    if str(target.get("type") or "").startswith("pct_"):
        return (low + high) / 2 >= _HARD_PCT
    return False


def hard_blocks(steps: list[dict[str, Any]], speed: float | None) -> list[tuple[int, int]]:
    """From and to (metres from the start) of the hard steps; empty when one step's length is
    unknown, because every place after it would be a guess."""
    blocks: list[tuple[int, int]] = []
    at = 0.0

    def walk(items: list[dict[str, Any]]) -> bool:
        nonlocal at
        for step in items:
            if step.get("kind") == "repeat":
                for _ in range(int(step.get("times") or 1)):
                    if not walk(step.get("steps") or []):
                        return False
                continue
            metres = float(step.get("distance_m") or 0)
            if not metres and speed:
                metres = float(step.get("duration_s") or 0) * speed
            if not metres:
                return False
            if _is_hard(step):
                blocks.append((round(at), round(at + metres)))
            at += metres
        return True

    return blocks if walk(steps) else []


def by_time(steps: list[dict[str, Any]]) -> bool:
    """Whether a step up to the last hard one has a time and no distance: then the places of the
    hard blocks are an estimate at the athlete's usual speed."""

    def flat(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for step in items:
            if step.get("kind") == "repeat":
                out += flat(step.get("steps") or []) * int(step.get("times") or 1)
            else:
                out.append(step)
        return out

    every = flat(steps)
    last = max((i for i, step in enumerate(every) if _is_hard(step)), default=-1)
    return any(not step.get("distance_m") for step in every[: last + 1])


def stops_in(signals_at_m: list[int] | tuple[int, ...], blocks: list[tuple[int, int]]) -> int:
    return sum(any(start <= at <= end for start, end in blocks) for at in signals_at_m)


def surface_split(surface_m: dict[str, int]) -> dict[str, float]:
    """The shares paved, unpaved and unknown."""
    split = {"paved": 0, "unpaved": 0, "unknown": 0}
    for name, metres in surface_m.items():
        if name == "unknown":
            split["unknown"] += metres
        else:
            split["paved" if name.split(":")[0] in _PAVED else "unpaved"] += metres
    total = sum(split.values())
    return {k: round(v / total, 2) if total else 0.0 for k, v in split.items()}


def _in_blocks(steps: list, blocks: list, signals: Any, crossings: Any) -> dict[str, Any]:
    return {
        "hard_blocks_m": [list(b) for b in blocks],
        "blocks_estimated": bool(blocks) and by_time(steps),
        "stops_in_blocks": stops_in(signals, blocks) if blocks else None,
        "crossings_in_blocks": stops_in(crossings, blocks) if blocks else None,
    }


def use(
    engine: Engine, session_id: str, source_id: str, *, today: date, author: str
) -> dict[str, Any]:
    """Make a route the athlete has already the route of this session: the same line, with the
    hard blocks of this session measured on it."""
    session, source = _session(engine, session_id), routes.current(engine, source_id)
    family = outdoor_family(session["sport"])
    if source is None:
        raise ValueError("this route is not there any more")
    if family is None or family != outdoor_family(_session(engine, source_id)["sport"]):
        raise ValueError("this route is for another sport")
    if session_id == source_id:  # its own route: nothing changes, and undo keeps its version
        return source
    steps = (session["workout"] or {}).get("steps") or []
    blocks = hard_blocks(steps, usual_speed(engine, family, today))
    crossings = source["params"].get("crossings_at_m") or []
    measured = _in_blocks(steps, blocks, source["signals_at_m"], crossings)
    return routes.copy(engine, session_id, source_id, params=measured, author=author)


def last_asked(engine: Engine, sport: str) -> dict[str, Any] | None:
    """What was asked for the athlete's newest route in this sport, to start a new one from."""
    family = outdoor_family(sport)
    for row in routes.every(engine):
        if outdoor_family(row["sport"]) == family:
            found = routes.current(engine, row["id"])
            return found and {"start": found["start"], "params": found["params"]}
    return None


def sessions_for(engine: Engine, own_id: str, today: date) -> list[dict[str, Any]]:
    """The planned sessions of the next 14 days in the sport of this route."""
    family = outdoor_family(_session(engine, own_id)["sport"])
    t = plan_session
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.id, t.c.date, t.c.name, t.c.sport)
            .where(
                t.c.date >= today,
                t.c.date <= today + timedelta(days=_AHEAD_DAYS),
                t.c.status == "planned",
            )
            .order_by(t.c.date)
        ).all()
    return [
        {
            "id": r.id,
            "date": r.date.isoformat(),
            "name": r.name,
            "has_route": routes.current(engine, r.id) is not None,
        }
        for r in rows
        if outdoor_family(r.sport) == family
    ]


def suggest(
    settings: Settings,
    engine: Engine,
    session_id: str,
    *,
    today: date,
    author: str,
    start_id: str | None = None,
    via_id: str | None = None,
    via: tuple[float, float] | None = None,
    distance_m: float | None = None,
    out_and_back: bool = False,
    surface: str = "any",
    hills: str = "any",
    near_water: bool = False,
) -> dict[str, Any]:
    """Make a route for the session and store it as its route; ``routes.undo`` takes it back.

    ``via_id`` is a saved place to pass, ``via`` a spot for this once (latitude, longitude). An
    AI reads ``params``: they name a saved place and never say where the spot is."""
    if surface not in SURFACES:
        raise ValueError(f"surface is one of {', '.join(SURFACES)}")
    if hills not in HILLS:
        raise ValueError(f"hills is one of {', '.join(HILLS)}")
    session = _session(engine, session_id)
    family = outdoor_family(session["sport"])
    if family is None:
        raise ValueError("a route is for a run or ride outdoors")
    places = {s["id"]: s for s in routes.starts(engine)}
    if not places:
        raise ValueError("there is no place to start from yet")
    start = places.get(start_id) if start_id else next(iter(places.values()))
    if start is None:
        raise ValueError(f"no place {start_id!r}")
    past = places.get(via_id) if via_id else None
    if via_id and past is None:
        raise ValueError(f"no place {via_id!r}")
    if past:
        via = (past["latitude"], past["longitude"])
    speed = usual_speed(engine, family, today)
    target = distance_m or session["distance_m"]
    if not target and session["duration_s"] and speed:
        target = session["duration_s"] * speed
    if not target or target <= 0:
        raise ValueError("the length is not known: give a distance")
    steps = (session["workout"] or {}).get("steps") or []
    blocks = hard_blocks(steps, speed)
    profile = _PROFILES[family][surface]
    here = (start["latitude"], start["longitude"])
    asked: dict[str, Any] = {
        "profile": profile,
        "out_and_back": out_and_back,
        "hills": hills,
        "near_water": near_water,
    }
    try:
        if via:
            found = brouter.suggest_past(settings, here, via, target, **asked)
        else:
            found = brouter.suggest_routes(settings, *here, target, **asked)
    except brouter.RoutingError as exc:
        raise ValueError(str(exc)) from None

    def order(r: brouter.LoopRoute) -> tuple[float, ...]:
        climb = round(r.ascent_m / max(r.distance_m, 1) * 200)  # steps of 5 m per km
        wanted = 0.0 if surface == "any" else -surface_split(r.surface_m)[surface]
        return (
            not r.within_tolerance,
            stops_in(r.signals_at_m, blocks) + stops_in(r.crossings_at_m, blocks),
            round(wanted, 1),
            -round(r.water_share or 0, 1),
            climb if hills == "flat" else -climb if hills == "hilly" else 0,
            round(r.repeated_share, 1),
            len(r.signals_at_m) + len(r.crossings_at_m),
        )

    best = min(found, key=order)
    return routes.save(
        engine,
        session_id,
        start["id"],
        best,
        params={
            "target_m": round(target),
            "surface": surface,
            "profile": profile,
            "hills": hills,
            "near_water": near_water,
            "via": past["name"] if past else None,
            "via_on_map": bool(via) and past is None,
            "water_share": None if best.water_share is None else round(best.water_share, 2),
            "crossings_at_m": list(best.crossings_at_m),
            **_in_blocks(steps, blocks, best.signals_at_m, best.crossings_at_m),
            "within_tolerance": best.within_tolerance,
        },
        author=author,
    )
