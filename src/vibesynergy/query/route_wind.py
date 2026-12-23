"""How the wind of the day lies on a planned session's route (#944), in words and without a place.

It uses the forecast the calendar shows, so no new place leaves the install: only when the route
starts near the place that forecast is for.
"""

from __future__ import annotations

import itertools
import math
from typing import Any

from sqlalchemy import select

from vibesynergy.query import activity_weather, routes
from vibesynergy.query.activity_analysis import _metres
from vibesynergy.store.schema import plan_session

FELT_MS = 5.0  # below this (3 Beaufort and less) the wind is not worth a line
NEAR_M = 50_000
_MOSTLY = 0.4  # mean share of the wind along the way: 1 straight against, -1 straight behind


def _against(
    line: list[tuple[float, float]], wind_from: float, parts: list[tuple[float, float]]
) -> float | None:
    """The mean share of the wind against the direction of travel over ``parts`` (metres from the
    start, from and to)."""
    at = total = against = 0.0
    for (lon_a, lat_a), (lon_b, lat_b) in itertools.pairwise(line):
        metres = _metres((lat_a, lon_a), (lat_b, lon_b))
        middle = at + metres / 2
        at += metres
        if not metres or not any(start <= middle <= end for start, end in parts):
            continue
        east = (lon_b - lon_a) * math.cos(math.radians((lat_a + lat_b) / 2))
        heading = math.atan2(east, lat_b - lat_a)
        against += metres * math.cos(heading - math.radians(wind_from))
        total += metres
    return against / total if total else None


def _word(share: float | None) -> str | None:
    if share is None:
        return None
    return "against" if share >= _MOSTLY else "behind" if share <= -_MOSTLY else "mixed"


def on_route(rt: Any, session_id: str) -> dict[str, Any] | None:
    """``wind_ms`` (the day's strongest) with, as against, behind or mixed, the wind in the hard
    blocks (``blocks``) and in the first and second half (``out``, ``back``). None without a
    route, a forecast for that day and place, or wind worth telling."""
    found = routes.current(rt.engine, session_id)
    if found is None:
        return None
    with rt.engine.connect() as conn:
        day = conn.scalar(select(plan_session.c.date).where(plan_session.c.id == session_id))
    line = routes.line(rt.engine, session_id)
    if day is None or len(line) < 2:
        return None
    forecast = activity_weather.forecast(rt)
    where = forecast.get("location") or {}
    if "latitude" not in where:
        return None
    if _metres((where["latitude"], where["longitude"]), (line[0][1], line[0][0])) > NEAR_M:
        return None
    weather = next((d for d in forecast["days"] if d["date"] == day.isoformat()), None) or {}
    wind, wind_from = weather.get("wind_ms"), weather.get("wind_from_deg")
    if wind is None or wind_from is None or wind < FELT_MS:
        return None
    blocks = [(a, b) for a, b in found["params"].get("hard_blocks_m") or []]
    half = found["distance_m"] / 2
    return {
        "wind_ms": wind,
        "blocks": _word(_against(line, wind_from, blocks)),
        "out": _word(_against(line, wind_from, [(0, half)])),
        "back": _word(_against(line, wind_from, [(half, math.inf)])),
    }
