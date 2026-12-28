"""MCP tools: the route of a planned run or ride (#315) and routes without a workout (#1015),
whose id stands in the place of a session's. They never give a place: no coordinates and no GPX,
only the name of a saved place."""

from __future__ import annotations

from typing import Any, Literal

from vibesynergy.mcp.identity import current_connection
from vibesynergy.mcp.server import READ, WRITE, ToolKit
from vibesynergy.query import garmin_course, route_suggest, route_wind, routes

PAGE = "#/routes"  # where the athlete sees a route without a workout


def register(kit: ToolKit) -> None:
    engine = kit.engine
    settings = kit.settings
    tool = kit.tool
    today = kit.today
    envelope = kit.envelope

    def _seen(route: dict[str, Any]) -> dict[str, Any]:
        """A route without the id of its line, which no tool takes."""
        return {key: value for key, value in route.items() if key != "id"}

    def _own(route_id: str) -> dict[str, Any]:
        """A route without a workout, or an error that says what to do."""
        found = routes.holder(engine, route_id)
        if found is None and not route_id.startswith(routes.OWN):
            raise ValueError("no such route: take the id from vibesynergy_routes")
        if found is None:
            raise ValueError("this route is not there any more")
        if not found["own"]:
            raise ValueError(
                "this is the route of a workout: use vibesynergy_session_route_suggest for it"
            )
        return found

    @tool(READ, "read")
    def vibesynergy_routes(past: bool = False) -> dict[str, Any]:
        """The athlete's routes, the newest first: those of planned workouts from today on
        (own=false, id = the session; past=true adds those of earlier workouts) and all those
        without a workout (own=true, with a name of their own): name, sport, date of the workout,
        length, climb and the name of the place it starts. deleted: routes without a workout
        that vibesynergy_route_change can restore. Also
        can_suggest (routes can be made here) and the saved places by name (starts: to start
        from or to pass). vibesynergy_session_route with an id gives more about one route. No
        coordinates: the athlete sees the maps under Training, Routes."""
        return envelope(
            {
                "routes": routes.every(engine, since=None if past else today()),
                "deleted": routes.deleted(engine),
                "can_suggest": route_suggest.is_on(settings),
                "starts": routes.start_names(engine),
            }
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_route_make(
        name: str,
        sport: Literal["Run", "Ride"],
        distance_km: float,
        start_id: str | None = None,
        via_id: str | None = None,
        out_and_back: bool = False,
        surface: Literal["any", "paved", "unpaved"] = "any",
        hills: Literal["any", "flat", "hilly"] = "any",
        near_water: bool = False,
    ) -> dict[str, Any]:
        """Make a route without a workout, for any day; for a planned workout use
        vibesynergy_session_route_suggest. Give it a short name (max 60 characters) the athlete
        will know it by. The choices work as they do there (start_id and via_id from starts in
        vibesynergy_routes). It is saved at once under Training, Routes; route_id in the answer
        is its id. Another try for the same route: vibesynergy_session_route_suggest with
        session_id = route_id, not a second one here. It goes to Garmin only when the athlete
        taps Send to Garmin there. Takes up to a minute. Tell the length, climb and stops in
        plain words."""
        route_id = routes.add_own(engine, name=name, sport=sport)
        try:
            made = route_suggest.suggest(
                settings,
                engine,
                route_id,
                today=today(),
                author=current_connection().author,
                start_id=start_id,
                via_id=via_id,
                distance_m=distance_km * 1000,
                out_and_back=out_and_back,
                surface=surface,
                hills=hills,
                near_water=near_water,
            )
        except Exception:
            routes.change_own(engine, route_id, removed=True)  # no route: nothing to keep
            raise
        kept = {"route_id": route_id, "name": _own(route_id)["name"], "sport": sport}
        return envelope({**kept, "route": _seen(made), "link": PAGE})

    @tool(WRITE, "plan.write")
    def vibesynergy_route_change(
        route_id: str,
        name: str | None = None,
        delete: bool = False,
        restore: bool = False,
    ) -> dict[str, Any]:
        """Change a route without a workout (own=true in vibesynergy_routes): one of a new name,
        delete=true or restore=true, which brings a deleted one back within 30 days. Delete only
        when the athlete asked for it. A course of it in Garmin goes along some ten minutes
        later. For another line use vibesynergy_session_route_suggest with session_id =
        route_id; the route of a workout changes there too."""
        if [name is not None, delete, restore].count(True) != 1:
            raise ValueError("give one of name, delete or restore")
        if restore:
            if route_id not in {r["id"] for r in routes.deleted(engine)}:
                _own(route_id)  # says what it is instead
                raise ValueError("this route is not deleted")
            routes.change_own(engine, route_id, removed=False)
            now = before = _own(route_id)
        elif delete:
            now = before = _own(route_id)
            routes.change_own(engine, route_id, removed=True)
            garmin_course.changed(kit.rt, route_id)
        else:
            before = _own(route_id)
            routes.change_own(engine, route_id, name=name)
            now = _own(route_id)
        return envelope(
            {
                "route_id": route_id,
                "name": now["name"],
                "name_before": before["name"],
                "sport": now["sport"],
                "deleted": delete,
                "link": PAGE,
            }
        )

    @tool(READ, "read")
    def vibesynergy_session_route(session_id: str) -> dict[str, Any]:
        """The route of one planned session (id from vibesynergy_plan) or of a route without a
        workout (id from vibesynergy_routes), or null: length, climb,
        surface, metres from the start to each traffic signal (signals_at_m), the part of the
        way passed twice (repeated_share) and, in params, where the hard blocks fall
        (hard_blocks_m) and how many signals are in them; blocks_estimated=true means steps go by
        time, so say "probably" about them. params.crossings_at_m and crossings_in_blocks: busy
        roads crossed without lights. wind: the forecast for that day on this route (wind_ms;
        against, behind or mixed for blocks, out and back), null when unknown or light. Also
        can_suggest and the athlete's saved places by name (starts: to start from or to pass);
        params.via names the place this route passes, via_on_map=true a spot they tapped.
        There are no coordinates here: the athlete sees the map and downloads the GPX in the portal,
        at the session in Plan or under Training, Routes. The route of a workout goes to the
        athlete's own Garmin by itself as a private course, unless they switched that off or took
        it off; one without a workout only on their tap. garmin.sent: "this" (it is
        there), "earlier" (Garmin has an earlier route of this session) or null; garmin.pending:
        it is on its way; garmin.why: it does not go because the session is "skipped" or the route
        was made for another "sport". Else, when it is not there, the athlete taps Send to Garmin
        at the route.
        After a sync the watch has it: choose there first the course, then the workout, and
        then press start."""
        found = routes.current(engine, session_id)
        return envelope(
            {
                "route": found and _seen(found),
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
        route_id: str | None = None,
        undo: bool = False,
    ) -> dict[str, Any]:
        """Make a route for one planned run or ride outdoors and set it as its route; with the id
        of a route without a workout, a new line for that one (give distance_km then). It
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
        route_id (an id from vibesynergy_routes) takes that route the athlete has already, of the
        same sport, instead of making one; the other choices then do nothing.
        undo=true takes back the last change (route null: there was
        none before; the first line of a route without a workout cannot be undone, only deleted).
        The new route of a workout goes to the athlete's Garmin by itself, as the
        workout does; one without a workout only on their tap.
        Takes up to a minute. Tell the athlete the length, climb and stops in plain words."""
        link = {"link": PAGE} if session_id.startswith(routes.OWN) else {}
        if undo:
            back = routes.undo(engine, session_id)
            garmin_course.changed(kit.rt, session_id)
            return envelope({**(_seen(back) if back else {"route": None}), **link})
        author = current_connection().author
        if route_id:
            if routes.holder(engine, route_id) is None:
                _own(route_id)  # says why not
            made = route_suggest.use(engine, session_id, route_id, today=today(), author=author)
        else:
            made = route_suggest.suggest(
                settings,
                engine,
                session_id,
                today=today(),
                author=author,
                start_id=start_id,
                via_id=via_id,
                distance_m=distance_km * 1000 if distance_km else None,
                out_and_back=out_and_back,
                surface=surface,
                hills=hills,
                near_water=near_water,
            )
        garmin_course.changed(kit.rt, session_id)
        return envelope({**_seen(made), **link})
