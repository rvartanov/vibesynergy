"""Portal API routes: saved places and the route of a planned session (#315). They hold places,
for the owner only: no share link lists these routes (``portal/share.py``)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import Response
from pydantic import BaseModel

from vibesynergy.portal.api import PortalKit
from vibesynergy.query import garmin_course, route_frequent, route_suggest, route_wind, routes

AUTHOR = "portal"


class StartRequest(BaseModel):
    name: str
    latitude: float
    longitude: float


class StartChange(BaseModel):
    name: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    default: bool = False


class Spot(BaseModel):
    latitude: float
    longitude: float


class SuggestRequest(BaseModel):
    start_id: str | None = None
    via_id: str | None = None
    via: Spot | None = None  # a spot tapped on the map, for this route only
    distance_m: float | None = None
    out_and_back: bool = False
    surface: Literal["any", "paved", "unpaved"] = "any"
    hills: Literal["any", "flat", "hilly"] = "any"
    near_water: bool = False


def register(kit: PortalKit) -> None:
    router = kit.router
    rt = kit.rt
    engine = kit.engine
    settings = kit.settings
    today = kit.today
    envelope = kit.envelope

    def _state(session_id: str) -> dict[str, Any]:
        """What the session's Route line shows. ``available`` False: no line at all."""
        found = routes.current(engine, session_id)
        on_garmin = garmin_course.state(engine, session_id)
        available = route_suggest.is_on(settings) and route_suggest.fits(engine, session_id)
        return envelope(
            {
                "available": available or found is not None or on_garmin["sent"] is not None,
                "can_suggest": available,
                "garmin": {
                    **on_garmin,
                    "connected": garmin_course.connected(rt),
                    "by_itself": garmin_course.by_itself(rt),
                },
                "starts": routes.start_names(engine),
                "route": found
                and {
                    **found,
                    "surface": route_suggest.surface_split(found["surface_m"]),
                    "line": routes.line(engine, session_id),
                },
            }
        )

    @router.get("/route-starts")
    def route_starts() -> dict[str, Any]:
        return envelope({"starts": routes.starts(engine), "on": route_suggest.is_on(settings)})

    @router.get("/route-starts/suggested")
    def route_start_suggested() -> dict[str, Any]:
        """A place where many runs and rides start and that is no start point yet, or null."""
        on = route_suggest.is_on(settings)
        return envelope({"suggested": route_frequent.suggested_start(rt, today()) if on else None})

    @router.post("/route-starts")
    def route_start_add(request: StartRequest) -> dict[str, Any]:
        return envelope(
            routes.add_start(
                engine,
                name=request.name,
                latitude=request.latitude,
                longitude=request.longitude,
            )
        )

    @router.post("/route-starts/{start_id}")
    def route_start_change(start_id: str, request: StartChange) -> dict[str, Any]:
        return envelope(routes.change_start(engine, start_id, **request.model_dump()))

    @router.post("/route-starts/{start_id}/delete")
    def route_start_delete(start_id: str) -> dict[str, Any]:
        return envelope(routes.delete_start(engine, start_id))

    @router.post("/route-starts/{start_id}/restore")
    def route_start_restore(start_id: str) -> dict[str, Any]:
        return envelope(routes.restore_start(engine, start_id))

    @router.get("/plan/session/{session_id}/route")
    def session_route(session_id: str) -> dict[str, Any]:
        return _state(session_id)

    @router.get("/plan/session/{session_id}/route/wind")
    def session_route_wind(session_id: str) -> dict[str, Any]:
        return envelope({"wind": route_wind.on_route(rt, session_id)})

    @router.post("/plan/session/{session_id}/route")
    def session_route_suggest(session_id: str, request: SuggestRequest) -> dict[str, Any]:
        asked = request.model_dump(exclude={"via"})
        if request.via:
            asked["via"] = (request.via.latitude, request.via.longitude)
        route_suggest.suggest(settings, engine, session_id, today=today(), author=AUTHOR, **asked)
        garmin_course.changed(rt, session_id)
        return _state(session_id)

    @router.post("/plan/session/{session_id}/route/delete")
    def session_route_delete(session_id: str) -> dict[str, Any]:
        routes.remove(engine, session_id)
        garmin_course.changed(rt, session_id)
        return _state(session_id)

    @router.post("/plan/session/{session_id}/route/undo")
    def session_route_undo(session_id: str) -> dict[str, Any]:
        routes.undo(engine, session_id)
        garmin_course.changed(rt, session_id)
        return _state(session_id)

    @router.post("/plan/session/{session_id}/route/garmin")
    def session_route_to_garmin(session_id: str) -> dict[str, Any]:
        garmin_course.send(rt, session_id)
        return _state(session_id)

    @router.post("/plan/session/{session_id}/route/garmin/delete")
    def session_route_off_garmin(session_id: str) -> dict[str, Any]:
        garmin_course.take_off(rt, session_id)
        return _state(session_id)

    @router.get("/plan/session/{session_id}/route.gpx")
    def session_route_gpx(session_id: str) -> Response:
        return Response(
            routes.gpx(engine, session_id),
            media_type="application/gpx+xml",
            headers={"Content-Disposition": 'attachment; filename="route.gpx"'},
        )
