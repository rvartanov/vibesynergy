"""One calendar-item model (#424 phase d2): ``query.calendar_items`` gives every item of a
window in one shape, the portal reads it at /api/calendar-items and AI apps with the MCP tool
vibesynergy_calendar_items. A planned session that an item links shows once, as that item's
workout; one no item links is an item of its own (origin plan, id ``plan:<session id>``). A
plan item moved or skipped from the item sheet goes through the plan model: a new plan
version, the coach feed and the mirror, as before. All data is made up."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import func, select
from tests_helpers import add_race

from vibesynergy.core.timeutil import today_in
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import calendar_items, plan_model
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import plan_session, plan_version

HOST = "https://server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": HOST}
RUN = "- 10m Z1 HR\n- 30m Z2 HR\n- 5m Z1 HR"


def _today(rt) -> date:
    return today_in(rt.settings.timezone)


def _plan(rt) -> tuple[date, str, str]:
    """A plan with two sessions in this week's coming days: an easy run and a ride."""
    today = _today(rt)
    monday = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        rt.engine,
        name="Synthetic season",
        start=monday,
        end=monday + timedelta(days=27),
        reason="new season",
        author="athlete",
    )
    day = today + timedelta(days=1)
    run = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Synthetic easy run",
        sport="Run",
        description=RUN,
        reason="plan",
        author="athlete",
    )["session_id"]
    ride = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=day,
        name="Synthetic group ride",
        sport="Ride",
        description="- 60m Z2 HR",
        reason="plan",
        author="athlete",
    )["session_id"]
    return day, run, ride


def test_rows_and_plan_sessions_merge_without_duplicates(runtime) -> None:
    day, run, ride = _plan(runtime)
    today = _today(runtime)
    # A group training that carries the ride as its workout, a note, a race.
    group = add_race(
        runtime.engine,
        "Synthetic group ride",
        day,
        kind="group_training",
        sport="ride",
        start_time="09:00",
        duration_min=60,
        session={"sport": "ride", "duration_min": 60},
        workout_id=ride,
        id="ev-group",
    )
    add_race(runtime.engine, "Synthetic note", day, kind="other", id="ev-note")
    add_race(
        runtime.engine, "Synthetic 10K", day + timedelta(days=2), "B", kind="race", sport="run"
    )

    found = calendar_items.items(runtime.engine, today, today + timedelta(days=6), today)
    ids = [i["id"] for i in found]
    assert len(ids) == len(set(ids))
    # The ride shows once: as the group training's workout, never as a plan item too.
    assert f"plan:{ride}" not in ids
    shown = next(i for i in found if i["id"] == group)
    assert shown["kind"] == "group_training" and shown["origin"] == "own"
    assert shown["workout"]["state"] == "filled"
    assert shown["workout"]["session_id"] == ride
    assert "Z2" in shown["workout"]["description"]
    sessions = [i["workout"]["session_id"] for i in found if i["workout"]]
    assert sessions.count(ride) == 1
    # The run no item links is a plan item with its workout part.
    plan = next(i for i in found if i["id"] == f"plan:{run}")
    assert plan["origin"] == "plan" and plan["kind"] == "workout"
    assert plan["sport"] == "run" and plan["date"] == day.isoformat()
    monday = today - timedelta(days=today.weekday())
    assert plan["plan_week"] == (day - monday).days // 7 + 1
    assert plan["workout"]["name"] == "Synthetic easy run"
    assert plan["workout"]["duration_s"] == 45 * 60
    assert plan["can"] == {"move": True, "skip": True, "delete": False}
    # Every item has the same keys of the calendar part.
    keys = {"id", "kind", "origin", "title", "date", "start_time", "sport", "can", "workout"}
    assert all(keys <= set(i) for i in found)
    note = next(i for i in found if i["id"] == "ev-note")
    assert note["workout"] is None
    assert any(i["kind"] == "race" for i in found)

    # One item by id: a plan item, and a linked session points to its owner instead.
    assert calendar_items.item(runtime.engine, f"plan:{run}", today)["title"] == (
        "Synthetic easy run"
    )
    assert calendar_items.item(runtime.engine, f"plan:{ride}", today) is None
    assert calendar_items.owner_of(runtime.engine, ride) == group
    assert calendar_items.item(runtime.engine, group, today)["workout"]["session_id"] == ride
    assert calendar_items.item(runtime.engine, "plan:missing", today) is None


def test_a_series_date_links_its_workout_once(runtime) -> None:
    day, run, _ride = _plan(runtime)
    today = _today(runtime)
    code = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")[day.weekday()]
    series = add_race(
        runtime.engine,
        "Synthetic weekly run",
        day,
        kind="workout",
        sport="run",
        repeat={"freq": "WEEKLY", "interval": 1, "byday": [code]},
        session={"sport": "run", "duration_min": 45},
        links={"workouts": {day.isoformat(): run}},
        id="ev-weekly",
    )
    found = calendar_items.items(runtime.engine, today, today + timedelta(days=13), today)
    assert f"plan:{run}" not in [i["id"] for i in found]
    first = next(i for i in found if i["id"] == f"{series}@{day.isoformat()}")
    assert first["workout"]["session_id"] == run
    later = next(i for i in found if i["id"] == f"{series}@{(day + timedelta(days=7)).isoformat()}")
    assert later["workout"]["state"] == "empty"
    assert calendar_items.owner_of(runtime.engine, run) == f"{series}@{day.isoformat()}"


def test_without_a_leading_plan_there_are_no_plan_items(runtime) -> None:
    today = _today(runtime)
    add_race(runtime.engine, "Synthetic camp", today, kind="camp", id="ev-camp")
    found = calendar_items.items(runtime.engine, today, today, today)
    assert [i["id"] for i in found] == ["ev-camp"]
    with pytest.raises(ValueError):
        calendar_items.items(runtime.engine, today, today - timedelta(days=1), today)


def _versions(rt) -> int:
    with rt.engine.connect() as conn:
        return conn.scalar(select(func.count()).select_from(plan_version)) or 0


def test_the_portal_reads_items_and_a_plan_item_changes_through_the_plan(runtime) -> None:
    day, run, _ride = _plan(runtime)
    today = _today(runtime)
    portal_rt = Runtime.open(replace(runtime.settings, server={"public_url": HOST}))
    try:
        client = TestClient(create_portal_app(portal_rt), base_url=HOST)
        reply = client.get(
            "/api/calendar-items",
            params={"start": today.isoformat(), "end": (today + timedelta(days=6)).isoformat()},
        )
        assert reply.status_code == 200
        ids = [i["id"] for i in reply.json()["data"]["items"]]
        assert f"plan:{run}" in ids
        one = client.get(f"/api/calendar-items/plan:{run}").json()["data"]
        assert one["origin"] == "plan" and one["workout"]["session_id"] == run
        assert client.get("/api/calendar-items/plan:nothing").status_code == 404

        # The sheet moves a plan item with the plan's own endpoint: a new plan version.
        before = _versions(runtime)
        later = day + timedelta(days=1)
        moved = client.post(
            "/api/plan/session/move",
            json={"session_id": run, "date": later.isoformat()},
            headers=WRITE,
        )
        assert moved.status_code == 200, moved.text
        assert _versions(runtime) == before + 1
        assert client.get(f"/api/calendar-items/plan:{run}").json()["data"]["date"] == (
            later.isoformat()
        )
        # Skipped: out of the plan, so no longer an item; Put back brings it again.
        skipped = client.post("/api/plan/session/skip", json={"session_id": run}, headers=WRITE)
        assert skipped.status_code == 200, skipped.text
        assert _versions(runtime) == before + 2
        with runtime.engine.connect() as conn:
            status = conn.scalar(select(plan_session.c.status).where(plan_session.c.id == run))
        assert status == "skipped"
        assert client.get(f"/api/calendar-items/plan:{run}").status_code == 404
        back = client.post("/api/plan/session/put-back", json={"session_id": run}, headers=WRITE)
        assert back.status_code == 200, back.text
        assert client.get(f"/api/calendar-items/plan:{run}").status_code == 200
    finally:
        portal_rt.close()


def test_the_mcp_tool_returns_the_same_items(runtime) -> None:
    day, run, ride = _plan(runtime)
    add_race(
        runtime.engine,
        "Synthetic group ride",
        day,
        kind="group_training",
        sport="ride",
        session={"sport": "ride", "duration_min": 60},
        workout_id=ride,
        id="ev-group",
    )

    async def go():
        async with Client(build_server(runtime)) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            result = await client.call_tool("vibesynergy_calendar_items", {"period": "next_7d"})
            return tools, result

    tools, result = anyio.run(go)
    assert tools["vibesynergy_calendar_items"].annotations.read_only_hint is True
    items = result.structured_content["data"]["items"]
    ids = [i["id"] for i in items]
    assert f"plan:{run}" in ids and "ev-group" in ids and f"plan:{ride}" not in ids
    today = _today(runtime)
    assert items == calendar_items.items(runtime.engine, today, today + timedelta(days=6), today)
