"""A place where many runs and rides start and that is no start point yet (#315). It holds a
place: for the athlete's own screen only, never for an AI."""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any

from sqlalchemy import select

from vibesynergy.query import publication_plugins, routes
from vibesynergy.query.activity_analysis import _metres
from vibesynergy.query.route_suggest import outdoor_family
from vibesynergy.store.schema import activity_unified

DAYS = 90
MIN_STARTS = 5
SAME_PLACE_M = 200
KNOWN_M = 400  # this close to a start point, it is that start point


def suggested_start(rt: Any, today: date) -> dict[str, Any] | None:
    """The place most runs and rides of the last 90 days started from, when there are at least
    five and no start point is near: latitude, longitude and how many."""
    t = activity_unified
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(t.c.group_id, t.c.sport)
            .where(t.c.local_date >= today - timedelta(days=DAYS), t.c.local_date <= today)
            .order_by(t.c.start_utc.desc())
        ).all()
    known = [(s["latitude"], s["longitude"]) for s in routes.starts(rt.engine)]
    groups: list[list[tuple[float, float]]] = []
    for group_id, sport in rows:
        if outdoor_family(sport) is None:
            continue
        found = publication_plugins._location(rt, group_id)
        if found is None:
            continue
        point = (found[0], found[1])
        if any(_metres(point, place) <= KNOWN_M for place in known):
            continue
        for group in groups:
            if _metres(point, group[0]) <= SAME_PLACE_M:
                group.append(point)
                break
        else:
            groups.append([point])
    most = max(groups, key=len, default=[])
    if len(most) < MIN_STARTS:
        return None
    return {
        "latitude": round(median(p[0] for p in most), 5),
        "longitude": round(median(p[1] for p in most), 5),
        "times": len(most),
    }
