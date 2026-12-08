"""The portal's working weights per strength exercise (#448): the API routes behind the form.

Synthetic data only: made-up weights, dates and notes."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_strength_load import BACK, _session

from vibesynergy.portal.app import create_portal_app
from vibesynergy.portal.share import Share
from vibesynergy.query import strength_load as sl
from vibesynergy.store.schema import strength_baseline

WRITE = {"x-vibesynergy": "portal"}


@pytest.fixture
def client(runtime) -> TestClient:
    return TestClient(create_portal_app(runtime), base_url="http://localhost")


def _entry(data: dict, key: str) -> dict:
    return next(e for e in data["exercises"] if e["id"] == key)


def test_the_list_has_loaded_exercises_first_and_the_basics_text(client) -> None:
    data = client.get("/api/strength/baselines").json()["data"]
    loaded = [e["loaded"] for e in data["exercises"]]
    assert loaded == sorted(loaded, reverse=True) and loaded[0] and not loaded[-1]
    assert data["basic"]
    nl = client.get("/api/strength/baselines", params={"lang": "nl"}).json()["data"]
    assert nl["basic"] != data["basic"]
    # no history: the suggestion is the basics, and it asks for a baseline or the test
    squat = _entry(data, "back_squat")
    assert squat["entries"] == []
    assert squat["suggestion"]["source"] == "basic"
    assert squat["suggestion"]["weight_kg"] is None
    assert squat["suggestion"]["ask"] == "baseline_or_test"


def test_saving_a_working_weight_stores_it_as_the_portal_and_uses_it(client, runtime) -> None:
    today = date.today()
    body = {
        "exercise": "back_squat",
        "weight_kg": 60,
        "reps": 8,
        "rpe": 8,
        "lifted_on": today.isoformat(),
        "note": "example note",
    }
    reply = client.post("/api/strength/baselines", json=body, headers=WRITE)
    assert reply.status_code == 200, reply.text
    squat = _entry(reply.json()["data"], "back_squat")
    assert [(e["weight_kg"], e["reps"], e["basis"], e["note"]) for e in squat["entries"]] == [
        (60.0, 8, "baseline", "example note")
    ]
    assert squat["suggestion"]["source"] == "baseline"
    assert squat["suggestion"]["weight_kg"] > 0
    with runtime.engine.connect() as conn:
        (row,) = conn.execute(strength_baseline.select()).mappings().all()
    assert row["author"] == "portal"
    # the read route gives the same
    again = _entry(client.get("/api/strength/baselines").json()["data"], "back_squat")
    assert again["entries"] == squat["entries"]


def test_earlier_entries_come_newest_first_and_bodyweight_is_none(client) -> None:
    today = date.today()
    for days, kg in ((9, 50), (2, 55), (5, 52.5)):
        client.post(
            "/api/strength/baselines",
            json={
                "exercise": "back_squat",
                "weight_kg": kg,
                "reps": 8,
                "rir": 2,
                "lifted_on": (today - timedelta(days=days)).isoformat(),
            },
            headers=WRITE,
        )
    reply = client.post(
        "/api/strength/baselines",
        json={"exercise": "plank", "weight_kg": None, "reps": 10, "lifted_on": today.isoformat()},
        headers=WRITE,
    )
    data = reply.json()["data"]
    assert [e["weight_kg"] for e in _entry(data, "back_squat")["entries"]] == [
        55.0,
        52.5,
        50.0,
    ]
    assert _entry(data, "plank")["entries"][0]["weight_kg"] is None


def test_a_wrong_entry_is_refused_with_its_reason_and_stores_nothing(client, runtime) -> None:
    today = date.today()
    cases = [
        {"exercise": "no such exercise", "weight_kg": 40, "reps": 8},
        {"exercise": "back_squat", "weight_kg": 0, "reps": 8},
        {"exercise": "back_squat", "weight_kg": 40, "reps": 0},
        {"exercise": "back_squat", "weight_kg": 40, "reps": 8, "rpe": 11},
        {"exercise": "back_squat", "weight_kg": 40, "reps": 8, "rpe": 7, "rir": 2},
        {
            "exercise": "back_squat",
            "weight_kg": 40,
            "reps": 8,
            "lifted_on": (today + timedelta(days=3)).isoformat(),
        },
    ]
    for body in cases:
        reply = client.post("/api/strength/baselines", json=body, headers=WRITE)
        assert reply.status_code == 400, body
        assert reply.json()["error"], body
    with runtime.engine.connect() as conn:
        assert conn.execute(strength_baseline.select()).all() == []


def test_a_write_needs_the_portal_header(client) -> None:
    body = {"exercise": "back_squat", "weight_kg": 40, "reps": 8}
    assert client.post("/api/strength/baselines", json=body).status_code in (400, 403)


def test_the_suggestion_follows_a_recent_session(client, runtime) -> None:
    today = date.today()
    _session(runtime, "s1", today - timedelta(days=7), [(BACK, 70.0, 8)], rpe=8)
    data = client.get("/api/strength/baselines").json()["data"]
    squat = _entry(data, "back_squat")
    assert squat["suggestion"]["source"] == "recent"
    assert squat["suggestion"]["from_date"] == (today - timedelta(days=7)).isoformat()
    assert squat["entries"] == []  # a session is not an entry the athlete gave


def test_a_share_link_never_reaches_the_working_weights() -> None:
    share = Share(id="s", title="Example", pages=("*",), can_write=True)
    assert not share.allows("GET", "/strength/baselines")
    assert not share.allows("POST", "/strength/baselines")


def test_the_module_function_matches_the_route(runtime) -> None:
    data = sl.baselines(runtime.engine, "en", date(2030, 1, 2))
    assert data["date"] == "2030-01-02"
