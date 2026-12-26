"""Quick add's manual entries: a weigh-in, a blood pressure reading and a done activity."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_chat import FakeModel, enable, said, send, tool_use

from vibesynergy.coach_runner import chat_tools
from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import activity_unified, daily_unified

HOST = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{HOST}:8447"}


@pytest.fixture
def portal(runtime):
    settings = replace(runtime.settings, server={"public_url": f"https://{HOST}"})
    rt = Runtime.open(settings)
    client = TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447")
    yield rt, client, today_in(settings.timezone)
    rt.close()


def _post(client, path, body):
    return client.post(f"/api/manual/{path}", json=body, headers=WRITE)


def _daily(rt, metric, day):
    with rt.engine.connect() as conn:
        return conn.execute(
            select(daily_unified.c.value, daily_unified.c.source).where(
                daily_unified.c.metric == metric, daily_unified.c.date == day
            )
        ).first()


def test_weight_lands_in_the_daily_value_and_can_be_undone(portal) -> None:
    rt, client, today = portal
    first = _post(client, "weight", {"kg": "81,5"}).json()["data"]
    assert first["kg"] == 81.5 and first["date"] == str(today)
    assert tuple(_daily(rt, "body.weight", today)) == (81.5, "manual")
    second = _post(client, "weight", {"kg": 80.2, "time": "23:30"}).json()["data"]
    assert _daily(rt, "body.weight", today).value == 80.2
    assert _post(client, "undo", {"id": second["id"]}).json()["data"] == {"removed": True}
    assert _daily(rt, "body.weight", today).value == 81.5
    _post(client, "undo", {"id": first["id"]})
    assert _daily(rt, "body.weight", today) is None


def test_blood_pressure_and_checks(portal) -> None:
    rt, client, today = portal
    ok = _post(client, "blood-pressure", {"systolic": 121, "diastolic": 79, "pulse": 58})
    assert ok.status_code == 200
    assert _daily(rt, "bp.systolic", today).value == 121
    assert _daily(rt, "bp.pulse", today).value == 58
    assert _post(client, "blood-pressure", {"systolic": 70, "diastolic": 90}).status_code == 400
    assert _post(client, "weight", {"kg": 5}).status_code == 400
    tomorrow = str(today + timedelta(days=1))
    assert _post(client, "weight", {"kg": 80, "date": tomorrow}).status_code == 400
    assert _post(client, "undo", {"id": "garmin-1"}).status_code == 400


def test_manual_activity_shows_in_the_unified_activities(portal) -> None:
    rt, client, today = portal
    day = str(today - timedelta(days=1))
    body = {"date": day, "time": "07:30", "sport": "run", "name": "Easy run", "minutes": 45}
    made = _post(client, "activity", body).json()["data"]
    with rt.engine.connect() as conn:
        rows = conn.execute(select(activity_unified)).mappings().all()
    assert [(r["name"], r["sport"], r["elapsed_s"]) for r in rows] == [("Easy run", "Run", 2700.0)]
    assert _post(client, "activity", {"sport": "run", "minutes": 0}).status_code == 400
    assert _post(client, "undo", {"id": made["id"]}).json()["data"] == {"removed": True}
    with rt.engine.connect() as conn:
        assert conn.execute(select(activity_unified)).first() is None


def test_backdated_reading_does_not_replace_the_latest_of_the_day(portal) -> None:
    rt, client, today = portal
    late = _post(client, "weight", {"kg": 80.0, "time": "21:00"}).json()["data"]
    early = _post(client, "weight", {"kg": 82.0, "time": "07:00"}).json()["data"]
    assert _daily(rt, "body.weight", today).value == 80.0
    assert _post(client, "undo", {"id": late["id"]}).json()["data"] == {"removed": True}
    assert _daily(rt, "body.weight", today).value == 82.0
    assert early["kg"] == 82.0
    _post(client, "blood-pressure", {"systolic": 130, "diastolic": 85, "time": "20:00"})
    _post(client, "blood-pressure", {"systolic": 118, "diastolic": 76, "time": "06:00"})
    assert _daily(rt, "bp.systolic", today).value == 130


def test_activity_without_a_time_today_is_not_in_the_future(portal, monkeypatch) -> None:
    _rt, client, today = portal
    from datetime import datetime as real

    from vibesynergy.query import manual_entries

    class Morning(real):
        @classmethod
        def now(cls, tz=None):
            return real(today.year, today.month, today.day, 8, 15, 42, tzinfo=tz)

    monkeypatch.setattr(manual_entries, "datetime", Morning)
    made = _post(client, "activity", {"sport": "run", "name": "Early", "minutes": 20})
    assert made.status_code == 200
    # a time the athlete typed that lies ahead is still refused
    ahead = _post(client, "activity", {"sport": "run", "minutes": 20, "time": "09:30"})
    assert ahead.status_code == 400


@pytest.mark.parametrize(
    ("args", "fields"),
    [
        ({"kind": "weight", "weight_kg": 75.2}, {"weight_kg": 75.2}),
        (
            {"kind": "blood_pressure", "systolic": 122, "diastolic": 78},
            {"blood_pressure": "122/78"},
        ),
        (
            {"kind": "sizes", "sizes": {"waist": 81.5, "triceps": 9}},
            {"body.girth.waist": 81.5, "body.skinfold.triceps": 9.0},
        ),
        (
            {"kind": "activity", "sport": "walk", "minutes": 40, "distance_km": 3},
            {"minutes": 40, "distance_m": 3000.0},
        ),
    ],
)
def test_the_ai_coach_saves_what_he_says_and_the_chat_undoes_it(portal, args, fields):
    rt, client, _ = portal
    enable(rt)
    call = {"name": "vibesynergy_manual_add", "arguments": args}
    model = FakeModel(tool_use(chat_tools.CALL_TOOL, call), said("Opgeslagen."))
    send(rt, model, "Sla op")

    def shown():
        found = chat_q.page(rt.engine, chat_q.main_session(rt.engine)["id"])
        return found["messages"][-1]["changes"]["entries"][0]

    entry = shown()
    assert {f["field"]: f["to"] for f in entry["fields"]} == fields
    (ident,) = entry["undo"]["changes"]
    assert ident.startswith("manual-") and not entry["undone"]
    assert _post(client, "undo", {"id": ident}).status_code == 200
    assert shown()["undone"]


@pytest.mark.parametrize(
    "args",
    [
        {"kind": "mood"},
        {"kind": "weight"},
        {"kind": "weight", "weight_kg": 7520},
        {"kind": "weight", "weight_kg": 75, "date": "2999-01-01"},
        {"kind": "sizes", "sizes": {"nose": 5}},
        {"kind": "sizes"},
        {"kind": "activity", "sport": "chess", "minutes": 40},
    ],
)
def test_what_cannot_be_right_is_not_saved(portal, args):
    rt, _, _ = portal
    enable(rt)
    call = {"name": "vibesynergy_manual_add", "arguments": args}
    model = FakeModel(tool_use(chat_tools.CALL_TOOL, call), said("Dat lukt niet."))
    _, answer = send(rt, model, "Sla op")
    assert not answer["tools"][-1]["ok"]
    with rt.engine.connect() as conn:
        assert not conn.execute(select(daily_unified)).all()
