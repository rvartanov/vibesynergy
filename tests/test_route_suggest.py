"""Suggesting a route for a planned session (#315), and its portal API. A fake router and
made-up places; no network."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import func, insert, select, update

from vibesynergy.coach_runner import context
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal import share
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import (
    activity_weather,
    brouter,
    publication_plugins,
    route_frequent,
    route_suggest,
    route_wind,
    routes,
)
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import activity_unified, own_route, plan_session, route

DAY = date(2026, 3, 16)
WRITE = {"x-vibesynergy": "portal"}
HARD = {"type": "pace_zone", "low": 4, "high": 4}
STEPS = [
    {"kind": "warmup", "distance_m": 2000},
    {
        "kind": "repeat",
        "times": 2,
        "steps": [
            {"kind": "work", "distance_m": 1000, "target": HARD},
            {"kind": "recovery", "duration_s": 100},
        ],
    },
]


def _found(direction: int, **changes) -> brouter.LoopRoute:
    base = brouter.LoopRoute(
        gpx=f'<gpx><trkpt lon="2.5" lat="1.{direction}"></trkpt></gpx>',
        distance_m=10_000,
        ascent_m=40,
        surface_m={"asphalt": 6000, "gravel": 3000, "unknown": 1000},
        signals_at_m=(),
        repeated_share=0.0,
        direction=direction,
        out_and_back=False,
        radius_m=2000,
        attempts=1,
        within_tolerance=True,
    )
    return replace(base, **changes)


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, routing={"url": "https://brouter.example.test"})
    opened = Runtime.open(settings)
    with opened.engine.begin() as conn:
        for session_id, sport, metres in (
            ("run", "Run", 10_000),
            ("timed", "Run", None),
            ("swim", "Swim", 2000),
            ("indoor", "VirtualRide", 30_000),
        ):
            conn.execute(
                insert(plan_session).values(
                    id=session_id,
                    plan_id="season",
                    date=DAY,
                    sport=sport,
                    duration_s=3600,
                    distance_m=metres,
                    workout={"steps": STEPS},
                    status="planned",
                    version=1,
                )
            )
    yield opened
    opened.close()


@pytest.fixture
def asked(monkeypatch):
    """The candidates the fake router gives, and what it was asked."""
    state = {"found": [_found(0)], "calls": []}

    def fake(settings, latitude, longitude, target_m, **kwargs):
        state["calls"].append((latitude, longitude, target_m, kwargs))
        return state["found"]

    def fake_past(settings, start, place, target_m, **kwargs):
        return fake(settings, *start, target_m, place=place, **kwargs)

    monkeypatch.setattr(brouter, "suggest_routes", fake)
    monkeypatch.setattr(brouter, "suggest_past", fake_past)
    monkeypatch.setattr(route_suggest, "usual_speed", lambda *a: 3.0)
    return state


def _suggest(rt, session_id: str = "run", **kwargs):
    return route_suggest.suggest(
        rt.settings, rt.engine, session_id, today=DAY, author="user", **kwargs
    )


def test_hard_blocks_follow_the_steps() -> None:
    assert route_suggest.hard_blocks(STEPS, 3.0) == [(2000, 3000), (3300, 4300)]
    assert route_suggest.hard_blocks(STEPS, None) == []  # a recovery of unknown length
    assert route_suggest.by_time(STEPS) and not route_suggest.by_time(STEPS[:1])
    cooldown = {"kind": "cooldown", "duration_s": 600}
    work = {"kind": "work", "distance_m": 1000, "target": HARD}
    assert not route_suggest.by_time([STEPS[0], work, cooldown])
    easy = [{"kind": "work", "distance_m": 5000, "target": {"type": "pct_ftp", "low": 60}}]
    assert route_suggest.hard_blocks(easy, 3.0) == []


def test_the_route_without_stops_in_the_blocks_wins(rt, asked) -> None:
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    asked["found"] = [
        _found(0, signals_at_m=(2500,)),
        _found(90, signals_at_m=(100, 200), repeated_share=0.3),
        _found(180, within_tolerance=False),
    ]
    made = _suggest(rt)
    assert made["params"]["direction"] == 90 and made["params"]["stops_in_blocks"] == 0
    assert asked["calls"][0][:3] == (1.5, 2.5, 10_000)


def test_length_from_time_and_the_wanted_surface(rt, asked) -> None:
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    asked["found"] = [_found(0), _found(90, surface_m={"gravel": 9000, "asphalt": 1000})]
    made = _suggest(rt, "timed", surface="unpaved")
    assert asked["calls"][0][2] == 10_800
    assert made["params"]["direction"] == 90


def test_flat_and_along_the_water(rt, asked) -> None:
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    asked["found"] = [_found(0, ascent_m=150), _found(90, ascent_m=20)]
    assert _suggest(rt, hills="flat")["params"]["direction"] == 90
    asked["found"] = [_found(0, water_share=0.1), _found(90, water_share=0.4, ascent_m=150)]
    made = _suggest(rt, hills="flat", near_water=True)
    assert made["params"]["direction"] == 90 and made["params"]["water_share"] == 0.4
    assert asked["calls"][-1][3]["hills"] == "flat" and asked["calls"][-1][3]["near_water"]


def test_hilly_and_busy_crossings(rt, asked) -> None:
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    asked["found"] = [_found(0, ascent_m=20), _found(90, ascent_m=150)]
    assert _suggest(rt, hills="hilly")["params"]["direction"] == 90
    asked["found"] = [_found(0, crossings_at_m=(2500, 5000)), _found(90, signals_at_m=(100,))]
    assert _suggest(rt)["params"]["direction"] == 90
    asked["found"] = asked["found"][:1]
    params = _suggest(rt)["params"]
    assert params["crossings_in_blocks"] == 1 and params["stops_in_blocks"] == 0
    with pytest.raises(ValueError, match="hills is one of"):
        _suggest(rt, hills="steep")


# East 10 km, then back.
OUT_AND_BACK = "".join(
    f'<trkpt lon="{lon}" lat="0.0"></trkpt>' for lon in (0.0, 0.045, 0.09, 0.045, 0.0)
)


def _forecast(monkeypatch, *, latitude: float = 0.1, wind: float = 8.0, wind_from: int = 90):
    value = {
        "location": {"kind": "chosen", "latitude": latitude, "longitude": 0.0},
        "days": [{"date": DAY.isoformat(), "wind_ms": wind, "wind_from_deg": wind_from}],
    }
    monkeypatch.setattr(activity_weather, "forecast", lambda rt: value)


def test_the_wind_on_the_route(rt, asked, monkeypatch) -> None:
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    asked["found"] = [_found(0, gpx=OUT_AND_BACK, distance_m=20_000)]
    _forecast(monkeypatch)
    assert route_wind.on_route(rt, "run") is None  # no route yet
    _suggest(rt)
    told = {"wind_ms": 8.0, "blocks": "against", "out": "against", "back": "behind"}
    assert route_wind.on_route(rt, "run") == told
    client = TestClient(create_portal_app(rt), base_url="http://127.0.0.1")
    reply = client.get("/api/plan/session/run/route/wind").json()
    assert reply["data"]["wind"] == told
    _forecast(monkeypatch, wind_from=0)
    assert route_wind.on_route(rt, "run")["blocks"] == "mixed"
    _forecast(monkeypatch, wind=3.0)
    assert route_wind.on_route(rt, "run") is None
    _forecast(monkeypatch, latitude=2.0)  # a forecast for somewhere else
    assert route_wind.on_route(rt, "run") is None


def test_what_cannot_have_a_route(rt, asked) -> None:
    with pytest.raises(ValueError, match="no place to start from yet"):
        _suggest(rt)
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    for session_id in ("swim", "indoor"):
        with pytest.raises(ValueError, match="outdoors"):
            _suggest(rt, session_id)


def test_portal_flow(rt, asked) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://127.0.0.1")
    base = "/api/plan/session/run/route"
    before = client.get(base).json()["data"]
    assert before["can_suggest"] and before["route"] is None and before["starts"] == []
    assert client.get("/api/plan/session/swim/route").json()["data"]["available"] is False

    place = {"name": "Home", "latitude": 1.5, "longitude": 2.5}
    start = client.post("/api/route-starts", json=place, headers=WRITE).json()["data"]
    assert client.post(base, json={}).status_code == 403  # no header
    made = client.post(base, json={"start_id": start["id"]}, headers=WRITE)
    assert made.status_code == 200, made.text
    shown = made.json()["data"]["route"]
    assert shown["line"] == [[2.5, 1.0]]
    assert shown["surface"] == {"paved": 0.6, "unpaved": 0.3, "unknown": 0.1}

    download = client.get(f"{base}.gpx")
    assert download.headers["content-type"] == "application/gpx+xml"
    assert "attachment" in download.headers["content-disposition"]
    gone = client.post(f"{base}/delete", json={}, headers=WRITE).json()["data"]
    assert gone["route"] is None
    assert client.post(f"{base}/undo", json={}, headers=WRITE).json()["data"]["route"]

    one = f"/api/route-starts/{start['id']}"
    changed = client.post(one, json={"name": "Hut"}, headers=WRITE).json()["data"]
    assert changed["name"] == "Hut" and changed["latitude"] == 1.5
    client.post(f"{one}/delete", json={}, headers=WRITE)
    assert client.get("/api/route-starts").json()["data"]["starts"] == []
    client.post(f"{one}/restore", json={}, headers=WRITE)
    assert len(client.get("/api/route-starts").json()["data"]["starts"]) == 1


def test_a_route_without_a_workout(rt, asked) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://127.0.0.1")

    def post(path, **body):
        reply = client.post(f"/api/{path}", json=body, headers=WRITE)
        assert reply.status_code == 200, reply.text
        return reply.json()["data"]

    def listed():
        return client.get("/api/routes").json()["data"]["routes"]

    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    own = post("routes", name="Sunday", sport="Run")["id"]
    assert listed() == []  # nothing to show before it has a line
    path = f"plan/session/{own}/route"
    empty = client.get(f"/api/{path}").json()["data"]
    assert empty["own"] and empty["can_suggest"] and empty["last"] is None
    made = post(path, distance_m=9000, hills="flat")["route"]
    assert asked["calls"][-1][2] == 9000 and made["params"]["hard_blocks_m"] == []
    (row,) = listed()
    assert row["name"] == "Sunday" and row["own"] and row["date"] is None
    assert client.get(f"/api/{path}.gpx").status_code == 200
    post(f"routes/{own}", name="Monday")
    assert listed()[0]["name"] == "Monday"
    # The next new route starts from what was chosen last.
    second = post("routes", name="Other", sport="Run")["id"]
    last = client.get(f"/api/plan/session/{second}/route").json()["data"]["last"]
    assert last["params"]["hills"] == "flat"

    # Taken for a workout: a copy of its own, with that workout's hard blocks.
    taken = post("plan/session/run/route/use", source_id=own)["route"]
    assert taken["session_id"] == "run" and taken["params"]["hard_blocks_m"]
    assert {r["id"] for r in listed()} == {own, "run"}
    # Taking its own route changes nothing, so undo still has the version before it.
    before = client.get("/api/plan/session/run/route").json()["data"]
    post("plan/session/run/route/use", source_id="run")
    assert client.get("/api/plan/session/run/route").json()["data"] == before
    ride = post("routes", name="Ride", sport="Ride")["id"]
    wrong = client.post(
        f"/api/plan/session/{ride}/route/use", json={"source_id": own}, headers=WRITE
    )
    assert wrong.status_code >= 400 and "another sport" in wrong.text

    post(f"routes/{own}/delete")
    assert [r["id"] for r in listed()] == ["run"]
    post(f"routes/{own}/restore")
    assert len(listed()) == 2
    post(f"routes/{own}/delete")
    with rt.engine.begin() as conn:
        long_ago = datetime(2020, 1, 1, tzinfo=UTC)
        conn.execute(update(own_route).values(created_at=long_ago))
        conn.execute(update(own_route).where(own_route.c.id == own).values(removed_at=long_ago))
        conn.execute(update(plan_session).values(date=DAY))
    ahead = client.get(f"/api/routes/{second}/sessions").json()["data"]["sessions"]
    assert "swim" not in {s["id"] for s in ahead}
    routes.remove(rt.engine, "run")  # any change tidies up
    with rt.engine.connect() as conn:
        assert conn.execute(select(own_route.c.id)).all() == []
        assert len(conn.execute(select(route.c.id)).all()) == 1  # the one undo needs


def test_mcp_tools_give_no_place(rt, asked) -> None:
    routes.add_start(rt.engine, name="Home", latitude=1.234, longitude=2.345)

    async def go():
        tokens = set_connection("pat:own", scopes=frozenset({"read", "plan.write"}), label="App")
        try:
            async with Client(build_server(rt)) as client:
                made = await client.call_tool(
                    "vibesynergy_session_route_suggest", {"session_id": "run", "distance_km": 8}
                )
                read = await client.call_tool("vibesynergy_session_route", {"session_id": "run"})
                return made, read
        finally:
            reset_connection(tokens)

    made, read = anyio.run(go)
    text = made.content[0].text + read.content[0].text
    assert not made.is_error and not read.is_error, text
    assert asked["calls"][0][2] == 8000
    assert json.loads(read.content[0].text)["data"]["starts"][0]["name"] == "Home"
    for hidden in ("1.234", "2.345", "trkpt"):
        assert hidden not in text


def test_an_ai_makes_a_route_without_a_workout(rt, asked, monkeypatch) -> None:
    from vibesynergy.query import chat_changes, garmin_course

    told: list[str] = []
    monkeypatch.setattr(garmin_course, "changed", lambda rt, held: told.append(held))
    routes.add_start(rt.engine, name="Home", latitude=1.234, longitude=2.345)

    def calls(*wanted):
        async def go():
            tokens = set_connection(
                "pat:own", scopes=frozenset({"read", "plan.write"}), label="App"
            )
            try:
                async with Client(build_server(rt)) as client:
                    return [
                        await client.call_tool(f"vibesynergy_{name}", args) for name, args in wanted
                    ]
            finally:
                reset_connection(tokens)

        out = anyio.run(go)
        for reply in out:
            for hidden in ("1.234", "2.345", "trkpt"):
                assert hidden not in reply.content[0].text
        return out

    def data(reply):
        assert not reply.is_error, reply.content[0].text
        return json.loads(reply.content[0].text)["data"]

    def one(tool, **args):
        return data(calls((tool, args))[0])

    make = {"name": "Sunday", "sport": "Run", "distance_km": 9, "hills": "flat"}
    made = one("route_make", **make)
    own = made["route_id"]
    assert asked["calls"][-1][2] == 9000 and made["route"]["params"]["hills"] == "flat"
    assert told == []  # to Garmin only on the athlete's own tap
    (row,) = one("routes")["routes"]
    assert (row["id"], row["own"], row["name"], row["start"]) == (own, True, "Sunday", "Home")
    assert one("session_route", session_id=own)["route"]["distance_m"] == row["distance_m"]

    # Another line for it, and the route of a workout.
    again = one("session_route_suggest", session_id=own, distance_km=7)
    assert asked["calls"][-1][2] == 7000 and again["link"] == "#/routes"
    taken = one("session_route_suggest", session_id="run", route_id=own)
    assert taken["params"]["hard_blocks_m"] and "link" not in taken
    assert len(asked["calls"]) == 2 and told[-1] == "run"
    assert len(one("routes", past=True)["routes"]) == 2

    assert "id" not in again and "id" not in made["route"]  # no second id to confuse it with

    # The first line of a route without a workout stays: without it nobody would see the route.
    other = one("route_make", **{**make, "name": "Other"})["route_id"]
    first = calls(("session_route_suggest", {"session_id": other, "undo": True}))[0]
    assert first.is_error and "nothing to undo" in first.content[0].text
    one("route_change", route_id=other, delete=True)

    assert [r["id"] for r in one("routes")["routes"]] == [own]  # this workout is long ago
    with rt.engine.begin() as conn:
        conn.execute(update(plan_session).values(date=date.today() + timedelta(days=30)))
    assert len(one("routes")["routes"]) == 2

    renamed = one("route_change", route_id=own, name="Monday")
    assert (renamed["name_before"], renamed["name"]) == ("Sunday", "Monday")
    gone = one("route_change", route_id=own, delete=True)
    assert gone["deleted"] and told[-1] == own
    left = one("routes")
    assert [r["id"] for r in left["routes"]] == ["run"]
    assert [r["name"] for r in left["deleted"]] == ["Monday", "Other"]
    refused = calls(
        ("route_change", {"route_id": "run", "restore": True}),
        ("route_change", {"route_id": "route_1", "delete": True}),
        ("session_route_suggest", {"session_id": own, "undo": True}),
        ("route_change", {"route_id": own, "name": "Tuesday"}),
        ("route_change", {"route_id": "run", "delete": True}),
        ("route_change", {"route_id": own}),
        ("route_change", {"route_id": own, "name": "x", "delete": True}),
        ("route_make", {**make, "distance_km": 0}),
        ("route_make", {**make, "via_id": "start_x"}),
    )
    assert all(reply.is_error for reply in refused)
    assert "vibesynergy_session_route_suggest" in refused[0].content[0].text
    assert "vibesynergy_routes" in refused[1].content[0].text
    back = one("route_change", route_id=own, restore=True)
    again = calls(("route_change", {"route_id": own, "restore": True}))[0]
    assert again.is_error and "not deleted" in again.content[0].text
    assert back["name"] == "Monday" and len(one("routes")["routes"]) == 2
    with rt.engine.connect() as conn:  # what failed left nothing the athlete sees
        assert conn.scalar(select(func.count()).where(own_route.c.removed_at.is_(None))) == 1

    # What the chat says about each; a delete and a restore in one answer: it is back.
    assert (
        chat_changes.group(
            [
                {"ok": True, "write": True, "what": {"kind": "route", "key": "r", "action": action}}
                for action in ("remove", "put_back")
            ]
        )["entries"][0]["action"]
        == "put_back"
    )

    def said(name, args, result):
        return chat_changes.describe(rt.engine, f"vibesynergy_{name}", args, result)

    added = said("route_make", make, made)
    assert added == {"kind": "route", "name": "Sunday", "action": "add", "key": f"route:{own}"}
    changed = said("route_change", {"route_id": own, "name": "Monday"}, renamed)
    assert changed["fields"] == [{"field": "name", "from": "Sunday", "to": "Monday"}]
    assert said("route_change", {"route_id": own, "delete": True}, gone)["action"] == "remove"
    assert said("route_change", {"route_id": own, "restore": True}, back)["action"] == "put_back"
    workout = said("session_route_suggest", {"session_id": "run"}, taken)
    assert workout["key"] == "route:run" and workout["date"]


def test_a_router_error_is_told(rt, monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise brouter.NoRouteFound("the router found no route here")

    monkeypatch.setattr(brouter, "suggest_routes", fail)
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    with pytest.raises(ValueError, match="no route here"):
        _suggest(rt)


def test_no_share_link_sees_routes(rt) -> None:
    code, _ = share.create(rt.engine, "Synthetic reader", [share.ALL], can_write=True)
    link = share.resolve(rt.engine, code)
    assert link is not None
    for path in (
        "/route-starts",
        "/routes",
        "/routes/own_1/delete",
        "/plan/session/run/route",
        "/plan/session/run/route.gpx",
    ):
        assert not link.allows("GET", path) and not link.allows("POST", path)


def _activity(group: str, sport: str) -> dict:
    now = datetime(DAY.year, DAY.month, DAY.day, 8, tzinfo=UTC)
    return {
        "group_id": group,
        "subject_id": 1,
        "start_utc": now,
        "local_date": DAY,
        "sport": sport,
        "primary_source": "garmin",
        "sources": [f"garmin:{group}"],
        "updated_at": now,
    }


def test_a_place_with_many_starts_is_offered(rt, monkeypatch) -> None:
    places = {f"a{i}": (1.5 + i / 100_000, 2.5) for i in range(5)}  # a metre apart
    places |= {f"b{i}": (3.0, 4.0) for i in range(4)}
    places |= {f"c{i}": (6.0, 7.0) for i in range(6)}  # swims do not count
    with rt.engine.begin() as conn:
        for group in places:
            conn.execute(
                insert(activity_unified).values(
                    **_activity(group, "Swim" if group.startswith("c") else "Run")
                )
            )
    monkeypatch.setattr(publication_plugins, "_location", lambda rt, group: (*places[group], None))
    offered = route_frequent.suggested_start(rt, DAY)
    assert offered == {"latitude": 1.50002, "longitude": 2.5, "times": 5}
    assert route_frequent.suggested_start(rt, date(2026, 9, 1)) is None  # long ago
    client = TestClient(create_portal_app(rt), base_url="http://127.0.0.1")
    assert client.get("/api/route-starts/suggested").status_code == 200

    routes.add_start(rt.engine, name="Home", latitude=1.501, longitude=2.5)
    assert route_frequent.suggested_start(rt, DAY) is None


def test_a_coach_run_leaves_the_cached_forecast_whole(rt, monkeypatch) -> None:
    value = {"location": {"kind": "none"}, "days": [{"date": str(i)} for i in range(14)]}
    monkeypatch.setattr(activity_weather, "forecast", lambda rt: value)
    assert len(context._weather(rt, DAY, {})["days"]) < 14
    assert len(value["days"]) == 14


def test_a_route_past_a_place(rt, asked) -> None:
    routes.add_start(rt.engine, name="Home", latitude=1.5, longitude=2.5)
    park = routes.add_start(rt.engine, name="Park", latitude=1.52, longitude=2.51)["id"]
    made = _suggest(rt, via_id=park)
    assert asked["calls"][-1][3]["place"] == (1.52, 2.51)
    assert made["start"] == "Home"
    assert made["params"]["via"] == "Park" and made["params"]["via_on_map"] is False
    with pytest.raises(ValueError, match="no place"):
        _suggest(rt, via_id="start_x")

    # A spot tapped on the map goes to the router and is kept nowhere but in the GPX.
    with TestClient(create_portal_app(rt), base_url="http://127.0.0.1") as client:
        spot = {"latitude": 1.5123, "longitude": 2.5321}
        reply = client.post("/api/plan/session/run/route", json={"via": spot}, headers=WRITE)
    assert reply.status_code == 200
    assert asked["calls"][-1][3]["place"] == (1.5123, 2.5321)
    # A time such as 12:00:32.532100 holds the same digits by chance.
    told = reply.text.replace(reply.json()["data"]["route"]["created_at"], "")
    assert "1.5123" not in told and "2.5321" not in told
    now = routes.current(rt.engine, "run")
    assert now["params"]["via"] is None and now["params"]["via_on_map"] is True
