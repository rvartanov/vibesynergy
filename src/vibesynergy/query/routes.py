"""Start points and the route of a planned session (#315): store, replace, remove and undo.

Places are personal: they live only in ``route_start`` and ``route``. The SQL tool cannot read
these tables, and nothing publishes them. ``start_names`` and ``summary`` are the views for an
AI: they hold no coordinates and no GPX.
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import Engine, insert, select, update

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query.brouter import LoopRoute
from vibesynergy.store.schema import plan_session, route, route_start

SUBJECT = 1
NAME_LIMIT = 60


def _name(value: str) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise ValueError("give the start point a name")
    if len(name) > NAME_LIMIT:
        raise ValueError(f"the name is at most {NAME_LIMIT} characters")
    return name


def _place(latitude: float, longitude: float) -> tuple[float, float]:
    if not (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and abs(latitude) <= 90
        and abs(longitude) <= 180
    ):
        raise ValueError("the start point is not a place on the map")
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
    raise ValueError(f"no start point {start_id!r}")


def _free_name(conn: Any, name: str, but: str | None = None) -> None:
    if any(r["name"].casefold() == name.casefold() and r["id"] != but for r in _live_starts(conn)):
        raise ValueError("there is a start point with this name already")


def _make_default(conn: Any, start_id: str) -> None:
    conn.execute(update(route_start).values(is_default=route_start.c.id == start_id))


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
    """Delete a start point; ``restore_start`` brings it back. Routes made from it stay."""
    with engine.begin() as conn:
        row = _start(conn, start_id)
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
            raise ValueError(f"no start point {start_id!r}")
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


def _rows(conn: Any, session_id: str, *, removed: bool) -> list[dict[str, Any]]:
    """The live route of a session, or its removed ones with the last removed first."""
    state = route.c.removed_at.is_not(None) if removed else route.c.removed_at.is_(None)
    found = conn.execute(
        select(route, route_start.c.name.label("start_name"))
        .join(route_start, route_start.c.id == route.c.start_id)
        .where(route.c.session_id == session_id, state)
        .order_by(route.c.removed_at.desc(), route.c.created_at.desc())
    ).mappings()
    return [dict(r) for r in found]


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
        rows = _rows(conn, session_id, removed=False)
    return summary(rows[0]) if rows else None


def gpx(engine: Engine, session_id: str) -> str:
    """The GPX of the session's route: places, for the athlete's own screen and download."""
    with engine.connect() as conn:
        rows = _rows(conn, session_id, removed=False)
    if not rows:
        raise ValueError("this session has no route")
    return rows[0]["gpx"]


def save(
    engine: Engine,
    session_id: str,
    start_id: str,
    found: LoopRoute,
    *,
    params: dict[str, Any],
    author: str,
) -> dict[str, Any]:
    """Make ``found`` the route of a planned session; the one before it can come back."""
    with engine.begin() as conn:
        _start(conn, start_id)
        known = select(plan_session.c.id).where(plan_session.c.id == session_id)
        if conn.execute(known).first() is None:
            raise ValueError(f"no planned session {session_id!r}")
        now = utc_now()
        conn.execute(
            update(route)
            .where(route.c.session_id == session_id, route.c.removed_at.is_(None))
            .values(removed_at=now)
        )
        conn.execute(
            insert(route).values(
                id=new_id("route"),
                subject_id=SUBJECT,
                session_id=session_id,
                start_id=start_id,
                engine="brouter",
                gpx=found.gpx,
                distance_m=found.distance_m,
                ascent_m=found.ascent_m,
                surface_m=found.surface_m,
                signals_at_m=list(found.signals_at_m),
                repeated_share=found.repeated_share,
                params={
                    **params,
                    "direction": found.direction,
                    "out_and_back": found.out_and_back,
                },
                author=author,
                created_at=now,
            )
        )
        return summary(_rows(conn, session_id, removed=False)[0])


def remove(engine: Engine, session_id: str) -> None:
    """Take the route off a session; ``undo`` brings it back."""
    with engine.begin() as conn:
        done = conn.execute(
            update(route)
            .where(route.c.session_id == session_id, route.c.removed_at.is_(None))
            .values(removed_at=utc_now())
        )
        if not done.rowcount:
            raise ValueError("this session has no route")


def undo(engine: Engine, session_id: str) -> dict[str, Any]:
    """Bring back the route from before the last change. Undoing twice puts the change back."""
    with engine.begin() as conn:
        before = _rows(conn, session_id, removed=True)
        if not before:
            raise ValueError("nothing to undo")
        conn.execute(
            update(route)
            .where(route.c.session_id == session_id, route.c.removed_at.is_(None))
            .values(removed_at=utc_now())
        )
        conn.execute(update(route).where(route.c.id == before[0]["id"]).values(removed_at=None))
        return summary(_rows(conn, session_id, removed=False)[0])
