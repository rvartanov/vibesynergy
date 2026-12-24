"""MCP tools: the route of a planned run or ride (#315). They never give a place: no
coordinates and no GPX, only the name of a saved place."""

from __future__ import annotations

from typing import Any, Literal

from vibesynergy.mcp.identity import current_connection
from vibesynergy.mcp.server import READ, WRITE, ToolKit
from vibesynergy.query import garmin_course, route_suggest, route_wind, routes


def register(kit: ToolKit) -> None:
    engine = kit.engine
    settings = kit.settings
    tool = kit.tool
    today = kit.today
    envelope = kit.envelope

    @tool(READ, "read")
    def vibesynergy_session_route(session_id: str) -> dict[str, Any]:
        """The route of one planned session (id from vibesynergy_plan), or null: length, climb,
        surface, metres from the start to each traffic signal (signals_at_m), the part of the
        way passed twice (repeated_share) and, in params, where the hard blocks fall
        (hard_blocks_m) and how many signals are in them; blocks_estimated=true means steps go by
        time, so say "probably" about them. params.crossings_at_m and crossings_in_blocks: busy
        roads crossed without lights. wind: the forecast for that day on this route (wind_ms;
        against, behind or mixed for blocks, out and back), null when unknown or light. Also
        can_suggest and the athlete's saved places by name (starts: to start from or to pass);
        params.via names the place this route passes, via_on_map=true a spot they tapped.
        There are no coordinates here: the athlete sees the map and downloads the GPX in the portal,
        at the session in Plan. A route goes to the athlete's own Garmin by itself as a
        private course, unless they switched that off or took it off. garmin.sent: "this" (it is
        there), "earlier" (Garmin has an earlier route of this session) or null; garmin.pending:
        it is on its way. When it is not there, the athlete taps Send to Garmin at the route.
        After a sync the watch has it: choose there first the course, then the workout, and
        then press start."""
        return envelope(
            {
                "route": routes.current(engine, session_id),
                "can_suggest": route_suggest.is_on(settings)
                and route_suggest.fits(engine, session_id),
                "garmin": garmin_course.state(engine, session_id),
                "wind": route_wind.on_route(kit.rt, session_id),
                "starts": routes.start_names(engine),
            }
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_session_route_suggest(
        session_id: str,
        start_id: str | None = None,
        via_id: str | None = None,
        distance_km: float | None = None,
        out_and_back: bool = False,
        surface: Literal["any", "paved", "unpaved"] = "any",
        hills: Literal["any", "flat", "hilly"] = "any",
        near_water: bool = False,
        undo: bool = False,
    ) -> dict[str, Any]:
        """Make a route for one planned run or ride outdoors and set it as its route. It
        compares four directions from the start point (start_id from vibesynergy_session_route,
        else the default one) and keeps the one that fits best: the planned length, no
        traffic signals or busy roads to cross in the hard blocks, the wanted surface,
        little way passed twice.
        Choose distance_km only when the planned length is not right for this route, and
        out_and_back where loops repeat much of their way or for long blocks. hills
        and near_water are preferences: read ascent_m and params.water_share (part along water)
        in the answer and say honestly what came out. via_id (an id from
        starts) makes a route past that saved place and back; when it is too far away for the
        length the answer says so. Another named place cannot be passed: the athlete adds it under
        Places or taps it on the map in the portal. The session itself does not change.
        undo=true takes back the last change (route null: there was
        none before). The new route goes to the athlete's Garmin by itself, as the workout does.
        Takes up to a minute. Tell the athlete the length, climb and stops in plain words."""
        if undo:
            back = routes.undo(engine, session_id)
            garmin_course.changed(kit.rt, session_id)
            return envelope(back or {"route": None})
        made = route_suggest.suggest(
            settings,
            engine,
            session_id,
            today=today(),
            author=current_connection().author,
            start_id=start_id,
            via_id=via_id,
            distance_m=distance_km * 1000 if distance_km else None,
            out_and_back=out_and_back,
            surface=surface,
            hills=hills,
            near_water=near_water,
        )
        garmin_course.changed(kit.rt, session_id)
        return envelope(made)
