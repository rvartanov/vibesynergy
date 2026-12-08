"""The workout of an event, made by hand from the portal (#424): one date of a repeating
event is read with its values, its empty workout is filled by a planned session on that day,
and the series itself, an event without a workout or a missing plan are refused. Synthetic
data only."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_coach_roles import rt as rt
from test_race_events import HEADERS
from test_race_series import TUESDAY, _next, _series, _today

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model, races
from vibesynergy.store.schema import plan_session

STEPS = "Warm up\n- 15m Z2 HR\n\nMain set\n- 30m Z2 HR\n\nCool down\n- 15m Z1 HR"


def _plan(rt) -> None:
    today = _today(rt)
    start = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=55),
        reason="new",
        author="athlete",
    )


def test_one_date_is_read_and_its_empty_workout_is_made(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    today = _today(rt)
    tuesday = _next(today + timedelta(days=1), 1)
    ident = _series(
        rt, start=tuesday, rule={"byday": TUESDAY}, session={"sport": "run", "duration_min": 60}
    )
    date_id = f"{ident}@{tuesday.isoformat()}"

    shown = client.get(f"/api/races/{date_id}").json()["data"]
    assert shown["date"] == tuesday.isoformat() and shown["series_id"] == ident
    assert shown["session"]["state"] == "empty"
    assert client.get("/api/races/nope").status_code == 404

    # No plan yet: refused, and nothing is planned.
    body = {"name": "Run group session", "description": STEPS}
    refused = client.post(f"/api/races/{date_id}/workout", json=body, headers=HEADERS)
    assert refused.status_code == 400 and refused.json()["code"] == "no_plan"
    _plan(rt)
    # The series itself gets its workouts per date.
    whole = client.post(f"/api/races/{ident}/workout", json=body, headers=HEADERS)
    assert whole.status_code == 400
    empty = client.post(
        f"/api/races/{date_id}/workout", json={**body, "description": " "}, headers=HEADERS
    )
    assert empty.status_code == 400
    with rt.engine.connect() as conn:
        assert conn.execute(select(plan_session)).first() is None

    made = client.post(f"/api/races/{date_id}/workout", json=body, headers=HEADERS)
    assert made.status_code == 200, made.text
    with rt.engine.connect() as conn:
        (row,) = conn.execute(select(plan_session)).mappings()
    assert row["date"] == tuesday and row["sport"] == "Run" and row["slot"] == "event"
    (event,) = races.event_rows(rt.engine, tuesday, tuesday, today=today)
    assert event["session"]["state"] == "filled"
    assert client.get(f"/api/races/{date_id}").json()["data"]["session"]["state"] == "filled"
    nxt = tuesday + timedelta(weeks=1)
    (later,) = races.event_rows(rt.engine, nxt, nxt, today=today)
    assert later["session"]["state"] == "empty"


def test_an_event_without_a_workout_is_refused(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url="http://localhost")
    _plan(rt)
    tuesday = _next(_today(rt) + timedelta(days=1), 1)
    ident = _series(rt, start=tuesday, rule={"byday": TUESDAY})
    refused = client.post(
        f"/api/races/{ident}@{tuesday.isoformat()}/workout",
        json={"name": "Run", "description": STEPS},
        headers=HEADERS,
    )
    assert refused.status_code == 400
