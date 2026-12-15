# ruff: noqa: F811
"""The AI coach's draft of a diary entry from Today's say-it box (#463).

The model is a scripted fake; every word and date is synthetic."""

from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_chat import WRITE, FakeModel, enable, rt, said  # noqa: F401

from vibesynergy.coach_runner import diary_draft, runner
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import diary_draft as draft_q
from vibesynergy.store.schema import coach_run

DAY = date(2030, 3, 4)


EMPTY_CALENDAR = dict.fromkeys(("title", "day", "time", "sport", "minutes", "distance_km"), None)


def answer(**fields):
    return said(json.dumps(fields))


def test_clean_keeps_only_known_values_and_never_a_score():
    raw = json.dumps(
        {
            "kind": "pain",
            "tags": ["travel"],
            "body_part": "calf",
            "side": "left",
            "timing": "during",
            "affects_movement": True,
            "pain": 7,
            "severity": 9,
            "since": "2030-03-03",
        }
    )
    got = draft_q.clean("```json\n" + raw + "\n```", DAY)
    assert got == {
        "kind": "pain",
        "tags": [],
        "body_part": "calf",
        "side": "left",
        "timing": "during",
        "affects_movement": True,
        "illness": None,
        "since": "2030-03-03",
        **EMPTY_CALENDAR,
    }
    assert "pain" not in got and "severity" not in got


def test_clean_drops_unknown_future_and_own_tags():
    got = draft_q.clean(
        json.dumps({"kind": "note", "tags": ["travel", "pain", "sick", "nope", "travel"]}), DAY
    )
    assert got is not None and got["tags"] == ["travel"]
    pain = draft_q.clean(
        json.dumps({"kind": "pain", "body_part": "wing", "since": "2030-03-09"}), DAY
    )
    assert pain is not None and pain["body_part"] is None and pain["since"] is None
    assert draft_q.clean("no json here", DAY) is None
    assert draft_q.clean(json.dumps({"kind": "diagnosis"}), DAY) is None


def test_hint_wins_over_the_models_reading():
    got = draft_q.clean(json.dumps({"kind": "note", "body_part": "knee"}), DAY, "pain")
    assert got is not None and got["kind"] == "pain" and got["body_part"] == "knee"


def test_draft_without_an_ai_coach_says_off(rt):
    assert diary_draft.draft(rt, "Synthetic words", DAY) == {"state": "off", "draft": None}


def test_draft_from_the_model_is_one_logged_call(rt):
    enable(rt)
    model = FakeModel(answer(kind="note", tags=["travel", "bad_sleep"]))
    got = diary_draft.draft(rt, "Synthetic words about a late flight", DAY, client=model)
    assert got["state"] == "ok"
    assert got["draft"]["tags"] == ["travel", "bad_sleep"]
    request = model.requests[0]
    assert "tools" not in request
    assert request["messages"][0]["content"] == "Synthetic words about a late flight"
    with rt.engine.connect() as conn:
        rows = conn.execute(select(coach_run)).mappings().all()
    assert [r["status"] for r in rows] == ["done"]
    assert rows[0]["harness"]["task"] == "diary_draft"


@pytest.mark.parametrize(
    "script", [ModelError("down", retry=True), said("not json at all")], ids=["error", "useless"]
)
def test_a_failing_or_useless_answer_is_failed_and_closed(rt, script):
    enable(rt)
    got = diary_draft.draft(rt, "Synthetic words", DAY, client=FakeModel(script))
    assert got == {"state": "failed", "draft": None}
    with rt.engine.connect() as conn:
        statuses = [r["status"] for r in conn.execute(select(coach_run)).mappings()]
    assert statuses == ["failed"]


def test_the_route_answers_in_every_state_and_stores_nothing(rt, monkeypatch):
    client = TestClient(create_portal_app(rt), base_url="https://server.example.ts.net:8447")
    off = client.post("/api/diary/draft", json={"text": "Synthetic words"}, headers=WRITE)
    assert off.status_code == 200 and off.json()["data"] == {"state": "off", "draft": None}
    enable(rt)
    fake = FakeModel(answer(kind="illness", illness="cold", since="2030-03-03"))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    on = client.post(
        "/api/diary/draft", json={"text": "Synthetic cold since Sunday"}, headers=WRITE
    )
    data = on.json()["data"]
    assert data["state"] == "ok" and data["draft"]["illness"] == "cold"
    bad = client.post("/api/diary/draft", json={"text": "x", "hint": "diagnosis"}, headers=WRITE)
    assert bad.status_code == 422


def calendar(**fields):
    got = draft_q.clean(json.dumps(fields), DAY)
    assert got is not None
    return got


def test_a_calendar_item_keeps_only_values_the_calendar_accepts():
    got = calendar(
        kind="activity",
        title="  Easy run  ",
        day="2030-03-03",
        time="7:05",
        sport="run",
        minutes="45",
        distance_km="7,5",
        body_part="knee",
        pain=5,
    )
    assert got["kind"] == "activity" and got["title"] == "Easy run"
    assert (got["day"], got["time"], got["sport"]) == ("2030-03-03", "07:05", "run")
    assert (got["minutes"], got["distance_km"]) == (45, 7.5)
    assert got["body_part"] is None and "pain" not in got
    junk = calendar(
        kind="workout", day="soon", time="25:00", sport="curling", minutes=-3, distance_km=5000
    )
    for key in ("day", "time", "sport", "minutes", "distance_km"):
        assert junk[key] is None
    assert calendar(kind="calendar_note", sport="run", minutes=30)["sport"] is None


def test_a_past_date_wins_over_the_models_tense_and_today_keeps_it():
    assert calendar(kind="workout", day="2030-03-02")["kind"] == "activity"
    assert calendar(kind="activity", day="2030-03-05")["kind"] == "workout"
    assert calendar(kind="activity", day="2030-03-04")["kind"] == "activity"
    assert calendar(kind="workout")["kind"] == "workout"
    assert calendar(kind="race", day="2030-03-02")["kind"] == "race"


def test_the_instruction_names_the_weekday_and_the_day_on_screen():
    plain = draft_q.instruction(DAY)
    assert "Monday 2030-03-04" in plain and "looking at" not in plain
    on_screen = draft_q.instruction(DAY, date(2030, 3, 9))
    assert "looking at Saturday 2030-03-09" in on_screen
    assert "workout" in plain and "calendar_note" in plain and "run" in plain


def test_the_route_passes_the_day_on_screen(rt, monkeypatch):
    client = TestClient(create_portal_app(rt), base_url="https://server.example.ts.net:8447")
    enable(rt)
    fake = FakeModel(answer(kind="workout", title="Long ride", day="2030-03-09", sport="ride"))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    reply = client.post(
        "/api/diary/draft",
        json={"text": "Synthetic long ride", "day": "2030-03-09"},
        headers=WRITE,
    )
    data = reply.json()["data"]
    assert data["state"] == "ok" and data["draft"]["sport"] == "ride"
    assert "looking at" in fake.requests[0]["system"][0]["text"]
