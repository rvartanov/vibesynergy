"""Start points and the route of a planned session (#315). Made-up places only."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import func, insert, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import routes, sql
from vibesynergy.query.brouter import LoopRoute
from vibesynergy.store.schema import plan_session, route, route_start, session_route


def _loop(length: int = 10_000) -> LoopRoute:
    return LoopRoute(
        gpx=f"<gpx>{length}</gpx>",
        distance_m=length,
        ascent_m=40,
        surface_m={"asphalt": length},
        signals_at_m=(2500,),
        repeated_share=0.123,
        direction=90,
        out_and_back=False,
        radius_m=2000,
        attempts=1,
        within_tolerance=True,
    )


@pytest.fixture
def engine(runtime):
    with runtime.engine.begin() as conn:
        conn.execute(
            insert(plan_session).values(
                id="s1",
                plan_id="season",
                date=date(2026, 3, 16),
                sport="Run",
                workout={},
                status="planned",
                version=1,
            )
        )
    return runtime.engine


def _save(engine, start_id: str, length: int = 10_000):
    return routes.save(
        engine, "s1", start_id, _loop(length), params={"target_m": length}, author="user"
    )


def test_start_points(engine) -> None:
    home = routes.add_start(engine, name="  Home ", latitude=1.5, longitude=2.5)
    away = routes.add_start(engine, name="Away", latitude=-1.5, longitude=3)
    assert home["name"] == "Home" and home["default"] and not away["default"]
    with pytest.raises(ValueError, match="already"):
        routes.add_start(engine, name="home", latitude=1, longitude=1)

    moved = routes.change_start(engine, away["id"], latitude=4, longitude=5, default=True)
    assert (moved["latitude"], moved["default"]) == (4, True)
    assert [s["name"] for s in routes.starts(engine)] == ["Away", "Home"]

    routes.delete_start(engine, away["id"])
    assert [(s["name"], s["default"]) for s in routes.starts(engine)] == [("Home", True)]
    assert routes.restore_start(engine, away["id"])["default"] is False
    assert len(routes.starts(engine)) == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"name": " "},
        {"name": "x" * 61},
        {"latitude": 91},
        {"longitude": float("nan")},
    ],
)
def test_a_start_point_is_checked(engine, bad) -> None:
    with pytest.raises(ValueError):
        routes.add_start(engine, **{"name": "Home", "latitude": 1, "longitude": 1, **bad})


def test_a_route_is_replaced_removed_and_undone(engine) -> None:
    start = routes.add_start(engine, name="Home", latitude=1.5, longitude=2.5)["id"]
    assert routes.current(engine, "s1") is None
    with pytest.raises(ValueError, match="nothing to undo"):
        routes.undo(engine, "s1")
    _save(engine, start)
    _save(engine, start, 12_000)
    assert routes.gpx(engine, "s1") == "<gpx>12000</gpx>"
    assert routes.undo(engine, "s1")["distance_m"] == 10_000
    assert routes.undo(engine, "s1")["distance_m"] == 12_000

    routes.remove(engine, "s1")
    assert routes.current(engine, "s1") is None
    assert routes.undo(engine, "s1")["distance_m"] == 12_000

    routes.delete_start(engine, start)
    assert routes.current(engine, "s1")["start"] == "Home"


def test_undo_goes_back_one_change_and_not_to_a_removed_route(engine) -> None:
    start = routes.add_start(engine, name="Home", latitude=1.5, longitude=2.5)["id"]
    _save(engine, start)
    routes.remove(engine, "s1")
    _save(engine, start, 12_000)
    assert routes.undo(engine, "s1") is None and routes.current(engine, "s1") is None
    again = routes.undo(engine, "s1")
    assert again is not None and again["distance_m"] == 12_000


def test_places_that_cannot_come_back_are_deleted(engine) -> None:
    def count(table) -> int:
        with engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(table)).scalar_one()

    def age(table, column: str) -> None:
        with engine.begin() as conn:
            conn.execute(update(table).values({column: utc_now() - timedelta(days=100)}))

    start = routes.add_start(engine, name="Home", latitude=1.5, longitude=2.5)["id"]
    for metres in (10_000, 11_000, 12_000):
        _save(engine, start, metres)
    assert count(route) == 2  # the route and the one undo brings back

    routes.delete_start(engine, start)
    age(route_start, "removed_at")
    routes.add_start(engine, name="Away", latitude=1, longitude=1)
    assert count(route_start) == 1 and count(route) == 2  # the session is still in the plan
    with engine.begin() as conn:
        conn.execute(plan_session.delete())
    routes.add_start(engine, name="Hut", latitude=1, longitude=1)
    assert count(route) == 2  # the plan can still bring the session back
    age(session_route, "orphan_since")
    routes.add_start(engine, name="Barn", latitude=1, longitude=1)
    assert count(route) == 0 and count(session_route) == 0


def test_a_route_needs_its_session_and_start_point(engine) -> None:
    start = routes.add_start(engine, name="Home", latitude=1.5, longitude=2.5)["id"]
    with pytest.raises(ValueError, match="no place"):
        _save(engine, "start_x")
    with pytest.raises(ValueError, match="no planned session"):
        routes.save(engine, "s2", start, _loop(), params={}, author="user")


def test_an_ai_gets_no_places(runtime, engine) -> None:
    start = routes.add_start(engine, name="Home", latitude=1.234, longitude=2.345)["id"]
    seen = json.dumps([_save(engine, start), routes.start_names(engine)])
    assert "1.234" not in seen and "2.345" not in seen and "gpx" not in seen
    for table in ("route", "route_start", "session_route", "garmin_course"):
        assert table not in sql.TABLES


def test_a_replaced_route_shows_in_the_list(engine) -> None:
    """Same length, climb and start: the page still has to see that it is another line."""
    start = routes.add_start(engine, name="Home", latitude=1.5, longitude=2.5)["id"]
    seen = []
    for _ in range(2):
        _save(engine, start)
        seen.append(routes.every(engine)[0])
    assert seen[0] != seen[1]
