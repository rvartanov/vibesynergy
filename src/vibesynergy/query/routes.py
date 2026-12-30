"""Places (to start from or to pass) and routes (#315): store, replace, remove and undo.

A route belongs to a planned session or, since #1000, to an ``own_route`` of the athlete. Both are
called ``session_id`` here; ``holder`` tells what the id stands for.

Places are personal: they live only in ``route_start`` and ``route``. The SQL tool cannot read
these tables, and nothing publishes them. What can no longer come back is deleted (``_tidy``).
``start_names`` and ``summary`` are the views for an AI: they hold no coordinates and no GPX.
"""

from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, delete, insert, or_, select, update

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import utc_now
from vibesynergy.i18n import Refusal
from vibesynergy.query.brouter import LoopRoute
from vibesynergy.store.schema import (
    own_route,
    plan_session,
    route,
    route_start,
    session_route,
)

SUBJECT = 1
OWN = "own_"  # how the id of an own route starts
NAME_LIMIT = 60
_POINT = re.compile(r'<trkpt lon="(-?[\d.]+)" lat="(-?[\d.]+)"')
_KEEP_START = timedelta(days=30)  # a deleted start point, for undo
_KEEP_EMPTY = timedelta(days=7)  # an own route that never got its route
OWN_SPORTS = ("Run", "Ride")
_KEEP_ORPHAN = timedelta(days=90)  # a route whose session left the plan


def _name(value: str, of: str = "place") -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise ValueError("give the route a name" if of == "route" else "give the place a name")
    if len(name) > NAME_LIMIT:
        raise Refusal("the name is at most {n} characters", n=NAME_LIMIT)
    return name


def _place(latitude: float, longitude: float) -> tuple[float, float]:
    if not (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and abs(latitude) <= 90
        and abs(longitude) <= 180
    ):
        raise ValueError("this is not a place on the map")
    return round(latitude, 6), round(longitude, 6)


def _start_view(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "default": row["is_default"],
    }


def _live_starts(conn: Any) -> list[dict[str, Any]]:
    """The start points, the default first, then by name."""
    rows = conn.execute(select(route_start).where(route_start.c.removed_at.is_(None))).mappings()
    return sorted(
        (dict(r) for r in rows), key=lambda r: (not r["is_default"], r["name"].casefold())
    )


def _start(conn: Any, start_id: str) -> dict[str, Any]:
    for row in _live_starts(conn):
        if row["id"] == start_id:
            return row
    raise ValueError(f"no place {start_id!r}")


def _free_name(conn: Any, name: str, but: str | None = None) -> None:
    if any(r["name"].casefold() == name.casefold() and r["id"] != but for r in _live_starts(conn)):
        raise ValueError("there is a place with this name already")


def _make_default(conn: Any, start_id: str) -> None:
    conn.execute(update(route_start).values(is_default=route_start.c.id == start_id))


def _holder(conn: Any, session_id: str) -> dict[str, Any] | None:
    if session_id.startswith(OWN):
        t = own_route
        found = conn.execute(select(t).where(t.c.id == session_id, t.c.removed_at.is_(None)))
        row = found.mappings().first()
        plan = dict.fromkeys(("date", "distance_m", "duration_s", "workout"))
        return {**plan, **row, "own": True} if row else None
    found = conn.execute(select(plan_session).where(plan_session.c.id == session_id))
    row = found.mappings().first()
    return {**row, "own": False} if row else None


def holder(engine: Engine, session_id: str) -> dict[str, Any] | None:
    """The planned session or own route with this id, in the columns of a session; ``own`` says
    which. None: it is not (any more) in the plan or among the athlete's routes."""
    with engine.connect() as conn:
        return _holder(conn, session_id)


def add_own(engine: Engine, *, name: str, sport: str) -> str:
    """A route without a session; it gets its line like a session does. Returns its id."""
    if sport not in OWN_SPORTS:
        raise ValueError(f"sport is one of {', '.join(OWN_SPORTS)}")
    row = {"id": new_id("own"), "subject_id": SUBJECT, "name": _name(name, "route"), "sport": sport}
    with engine.begin() as conn:
        conn.execute(insert(own_route).values(**row, created_at=utc_now()))
    return row["id"]


def change_own(engine: Engine, own_id: str, **values: Any) -> None:
    """``name``, or ``removed`` True (delete) or False (restore)."""
    if "name" in values:
        values["name"] = _name(values["name"], "route")
    if "removed" in values:
        values["removed_at"] = utc_now() if values.pop("removed") else None
    with engine.begin() as conn:
        done = conn.execute(update(own_route).where(own_route.c.id == own_id).values(**values))
        if not done.rowcount:
            raise ValueError("this route is not there any more")


def every(engine: Engine, since: date | None = None) -> list[dict[str, Any]]:
    """All routes, the athlete's own and those of planned sessions (from ``since`` on), the newest
    first; no places."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(route, session_route.c.session_id.label("held_by"))
            .join(session_route, session_route.c.route_id == route.c.id)
            .order_by(route.c.created_at.desc())
        ).mappings()
        found = [(dict(row), _holder(conn, row["held_by"])) for row in rows.all()]
    return [
        {
            "id": of["id"],
            "own": of["own"],
            "name": of["name"],
            "sport": of["sport"],
            "date": of["date"].isoformat() if of["date"] else None,
            "distance_m": row["distance_m"],
            "ascent_m": row["ascent_m"],
            "start": row["start_name"],
            "route_id": row["id"],  # another line, however much it looks like the one before
        }
        for row, of in found
        if of and (of["own"] or since is None or of["date"] >= since)
    ]


def deleted(engine: Engine) -> list[dict[str, Any]]:
    """The own routes that were deleted and can still come back, the last deleted first."""
    t = own_route
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.id, t.c.name, t.c.sport)
            .join(session_route, session_route.c.session_id == t.c.id)
            .where(t.c.removed_at >= utc_now() - _KEEP_START, session_route.c.route_id.is_not(None))
            .order_by(t.c.removed_at.desc())
        ).mappings()
        return [dict(row) for row in rows]


def starts(engine: Engine) -> list[dict[str, Any]]:
    """The start points with their places: for the athlete's own screen only."""
    with engine.connect() as conn:
        return [_start_view(r) for r in _live_starts(conn)]


def start_names(engine: Engine) -> list[dict[str, Any]]:
    """The start points without their places, for an AI."""
    return [{k: s[k] for k in ("id", "name", "default")} for s in starts(engine)]


def add_start(engine: Engine, *, name: str, latitude: float, longitude: float) -> dict[str, Any]:
    """Store a start point; the first one is the default."""
    name, (latitude, longitude) = _name(name), _place(latitude, longitude)
    with engine.begin() as conn:
        _tidy(conn)
        _free_name(conn, name)
        start_id, now = new_id("start"), utc_now()
        first = not _live_starts(conn)
        conn.execute(
            insert(route_start).values(
                id=start_id,
                subject_id=SUBJECT,
                name=name,
                latitude=latitude,
                longitude=longitude,
                is_default=first,
                created_at=now,
                updated_at=now,
            )
        )
        return _start_view(_start(conn, start_id))


def change_start(
    engine: Engine,
    start_id: str,
    *,
    name: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    default: bool = False,
) -> dict[str, Any]:
    """Change the given fields; ``default`` makes this the start point new routes use."""
    if (latitude is None) != (longitude is None):
        raise ValueError("give latitude and longitude together")
    with engine.begin() as conn:
        _start(conn, start_id)
        values: dict[str, Any] = {"updated_at": utc_now()}
        if name is not None:
            values["name"] = _name(name)
            _free_name(conn, values["name"], but=start_id)
        if latitude is not None and longitude is not None:
            values["latitude"], values["longitude"] = _place(latitude, longitude)
        conn.execute(update(route_start).where(route_start.c.id == start_id).values(**values))
        if default:
            _make_default(conn, start_id)
        return _start_view(_start(conn, start_id))


def delete_start(engine: Engine, start_id: str) -> dict[str, Any]:
    """Delete a start point; ``restore_start`` brings it back for 30 days. Routes made from it
    stay."""
    with engine.begin() as conn:
        row = _start(conn, start_id)
        _tidy(conn)
        now = utc_now()
        conn.execute(
            update(route_start)
            .where(route_start.c.id == start_id)
            .values(removed_at=now, updated_at=now, is_default=False)
        )
        left = _live_starts(conn)
        if row["is_default"] and left:
            _make_default(conn, left[0]["id"])
    return {"id": start_id, "deleted": True}


def restore_start(engine: Engine, start_id: str) -> dict[str, Any]:
    with engine.begin() as conn:
        row = conn.execute(select(route_start).where(route_start.c.id == start_id)).mappings()
        found = row.first()
        if found is None:
            raise ValueError(f"no place {start_id!r}")
        if found["removed_at"] is None:
            return _start_view(found)
        _free_name(conn, found["name"])
        first = not _live_starts(conn)
        conn.execute(
            update(route_start)
            .where(route_start.c.id == start_id)
            .values(removed_at=None, updated_at=utc_now(), is_default=first)
        )
        return _start_view(_start(conn, start_id))


def _tidy(conn: Any) -> None:
    """Delete the places nothing can bring back: start points deleted more than 30 days ago,
    routes of sessions seen to be out of the plan for 90 days (a reverted plan revision can bring
    a session back), and routes older than the last change."""
    now = utc_now()
    conn.execute(delete(route_start).where(route_start.c.removed_at < now - _KEEP_START))
    t = session_route
    own = own_route
    conn.execute(delete(own).where(own.c.removed_at < now - _KEEP_START))
    made = select(t.c.session_id).where(t.c.session_id == own.c.id)
    conn.execute(delete(own).where(own.c.created_at < now - _KEEP_EMPTY, ~made.exists()))
    gone_own = (
        t.c.session_id.startswith(OWN, autoescape=True),
        ~t.c.session_id.in_(select(own.c.id)),
    )
    conn.execute(delete(t).where(*gone_own))
    planned = or_(
        t.c.session_id.in_(select(plan_session.c.id)), t.c.session_id.in_(select(own.c.id))
    )
    conn.execute(update(t).where(planned).values(orphan_since=None))
    conn.execute(update(t).where(~planned, t.c.orphan_since.is_(None)).values(orphan_since=now))
    conn.execute(delete(t).where(t.c.orphan_since < now - _KEEP_ORPHAN))
    kept = select(session_route.c.session_id).where(
        or_(session_route.c.route_id == route.c.id, session_route.c.before_id == route.c.id)
    )
    conn.execute(delete(route).where(~kept.exists()))


def _state(conn: Any, session_id: str) -> tuple[str | None, str | None] | None:
    """The ids of the session's route now and before the last change; None: never had one."""
    t = session_route
    found = conn.execute(select(t.c.route_id, t.c.before_id).where(t.c.session_id == session_id))
    row = found.first()
    return (row[0], row[1]) if row else None


def _set(conn: Any, session_id: str, route_id: str | None, before_id: str | None) -> None:
    """Make ``route_id`` the session's route (None: no route)."""
    conn.execute(delete(session_route).where(session_route.c.session_id == session_id))
    conn.execute(
        insert(session_route).values(
            session_id=session_id,
            subject_id=SUBJECT,
            route_id=route_id,
            before_id=before_id,
        )
    )
    _tidy(conn)


def _live(conn: Any, session_id: str) -> dict[str, Any] | None:
    found = conn.execute(
        select(route)
        .join(session_route, session_route.c.route_id == route.c.id)
        .where(session_route.c.session_id == session_id)
    )
    row = found.mappings().first()
    return dict(row) if row else None


def summary(row: dict[str, Any]) -> dict[str, Any]:
    """A route without its places: what an AI may read."""
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "start": row["start_name"],
        "distance_m": row["distance_m"],
        "ascent_m": row["ascent_m"],
        "surface_m": row["surface_m"],
        "signals_at_m": row["signals_at_m"],
        "repeated_share": round(row["repeated_share"], 2),
        "params": row["params"],
        "created_at": row["created_at"].isoformat(),
    }


def current(engine: Engine, session_id: str) -> dict[str, Any] | None:
    """The route of a session as ``summary``, or None."""
    with engine.connect() as conn:
        row = _live(conn, session_id)
    return summary(row) if row else None


def gpx_of(engine: Engine, route_id: str) -> str | None:
    """The GPX of exactly this route, whatever its session has by now; None when it is gone."""
    with engine.connect() as conn:
        return conn.execute(select(route.c.gpx).where(route.c.id == route_id)).scalar()


def gpx(engine: Engine, session_id: str) -> str:
    """The GPX of the session's route: places, for the athlete's own screen and download."""
    with engine.connect() as conn:
        row = _live(conn, session_id)
    if row is None:
        raise ValueError("this session has no route")
    return row["gpx"]


def line(engine: Engine, session_id: str) -> list[tuple[float, float]]:
    """The points of the session's route as (longitude, latitude); places, as in ``gpx``."""
    return [(float(lon), float(lat)) for lon, lat in _POINT.findall(gpx(engine, session_id))]


def _add(conn: Any, session_id: str, values: dict[str, Any]) -> dict[str, Any]:
    if _holder(conn, session_id) is None:
        raise ValueError(f"no planned session {session_id!r}")
    made = {"subject_id": SUBJECT, "session_id": session_id, "created_at": utc_now()}
    row = {**values, **made, "id": new_id("route")}
    conn.execute(insert(route).values(**row))
    state = _state(conn, session_id)
    _set(conn, session_id, row["id"], state[0] if state else None)
    return summary(row)


def save(
    engine: Engine,
    session_id: str,
    start_id: str,
    found: LoopRoute,
    *,
    params: dict[str, Any],
    author: str,
) -> dict[str, Any]:
    """Make ``found`` the route of a planned session; ``undo`` takes it back."""
    with engine.begin() as conn:
        start = _start(conn, start_id)
        return _add(
            conn,
            session_id,
            {
                "start_name": start["name"],
                "engine": "brouter",
                "gpx": found.gpx,
                "distance_m": found.distance_m,
                "ascent_m": found.ascent_m,
                "surface_m": found.surface_m,
                "signals_at_m": list(found.signals_at_m),
                "repeated_share": found.repeated_share,
                "params": {
                    **params,
                    "direction": found.direction,
                    "out_and_back": found.out_and_back,
                },
                "author": author,
            },
        )


def copy(
    engine: Engine, session_id: str, source_id: str, *, params: dict[str, Any], author: str
) -> dict[str, Any]:
    """Make the route of ``source_id`` also the route of ``session_id``, with ``params`` of its
    own on top; ``undo`` takes it back. Each keeps its own copy."""
    with engine.begin() as conn:
        found = _live(conn, source_id)
        if found is None:
            raise ValueError("this route is not there any more")
        return _add(
            conn,
            session_id,
            {**found, "params": {**found["params"], **params}, "author": author},
        )


def remove(engine: Engine, session_id: str) -> None:
    """Take the route off a session; ``undo`` brings it back."""
    with engine.begin() as conn:
        state = _state(conn, session_id)
        if state is None or state[0] is None:
            raise ValueError("this session has no route")
        _set(conn, session_id, None, state[0])


def undo(engine: Engine, session_id: str) -> dict[str, Any] | None:
    """Take back the last change; returns the route there was before it, or None when there was
    no route. Undoing twice puts the change back."""
    with engine.begin() as conn:
        state = _state(conn, session_id)
        own = session_id.startswith(OWN)
        if own and _holder(conn, session_id) is None:
            raise ValueError("this route is not there any more")
        # An own route without a line would be nowhere to be seen: that one is deleted instead.
        if state is None or (own and state[1] is None):
            raise ValueError("nothing to undo")
        _set(conn, session_id, state[1], state[0])
        row = _live(conn, session_id)
        return summary(row) if row else None
