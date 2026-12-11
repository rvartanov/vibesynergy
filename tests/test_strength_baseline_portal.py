"""The portal's Starting weights (#448, #457): the API routes behind the card on Training ->
Zones & thresholds.

Synthetic data only: made-up weights, dates and notes."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_strength_load import BACK, GOBLET, _session

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.portal.share import Share
from vibesynergy.query import plan_model
from vibesynergy.query import strength_load as sl
from vibesynergy.store.schema import strength_baseline

WRITE = {"x-vibesynergy": "portal"}
PLANNED = """Example session.

[garmin]
SQUAT/GOBLET_SQUAT sets=3 reps=10 rest=90s "Goblet squat"
PLANK/PLANK sets=3 time=30s rest=30s "Plank"
"""


@pytest.fixture
def client(runtime) -> TestClient:
    return TestClient(create_portal_app(runtime), base_url="http://localhost")


def _plan(runtime, text: str = PLANNED, days_ahead: int = 5) -> None:
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=date.today() - timedelta(days=2),
        end=date.today() + timedelta(days=90),
        reason="new season",
        author="athlete",
    )
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=date.today() + timedelta(days=days_ahead),
        name="Strength",
        sport="WeightTraining",
        slot="strength",
        description=text,
        reason="r",
        author="athlete",
    )


def _rows(data: dict) -> dict[str, dict]:
    return {e["id"]: e for e in data["exercises"]}


def _get(client, **params) -> dict:
    return client.get("/api/strength/baselines", params=params).json()["data"]


def test_nothing_is_listed_without_a_session_or_a_lift(client) -> None:
    data = _get(client)
    assert data["exercises"] == [] and data["waiting"] == 0
    assert data["test"]["exercises"] and data["test"]["block"].startswith("[garmin]")


def test_only_loaded_exercises_of_coming_or_done_sessions_are_listed(client, runtime) -> None:
    _plan(runtime)
    _session(runtime, "s9", date.today() - timedelta(days=20), [(BACK, 60.0, 8)], rpe=8)
    # a lift older than the window and a bodyweight entry do not count
    _session(
        runtime,
        "s8",
        date.today() - timedelta(weeks=20),
        [(("DEADLIFT", "ROMANIAN_DEADLIFT"), 80.0, 5)],
        rpe=8,
    )
    sl.set_baseline(
        runtime.engine, "plank", weight_kg=None, reps=10, lifted_on=date.today(),
        author="test", today=date.today(),
    )  # fmt: skip
    rows = _rows(_get(client))
    assert set(rows) == {"goblet_squat", "back_squat"}  # no plank, no old deadlift
    assert rows["goblet_squat"]["reps"] == 10  # the planned reps


def test_a_row_with_history_is_known_and_one_without_waits_with_an_estimate(
    client, runtime
) -> None:
    _plan(runtime)
    _session(runtime, "s1", date.today() - timedelta(days=7), [(BACK, 60.0, 5)], rpe=8)
    data = _get(client)
    goblet, squat = _rows(data)["goblet_squat"], _rows(data)["back_squat"]
    assert (squat["source"], squat["waiting"]) == ("recent", False)
    assert squat["max"]["source"] == "estimate" and squat["max"]["kg"] == pytest.approx(72.5)
    assert (goblet["source"], goblet["waiting"], goblet["from_exercise"]) == (
        "related",
        True,
        "Back squat",
    )
    assert goblet["weight_kg"] > 0
    assert data["waiting"] == 1 and data["exercises"][0]["id"] == "goblet_squat"  # waiting first


def test_without_history_a_row_waits_with_the_basics(client, runtime) -> None:
    _plan(runtime)
    row = _rows(_get(client))["goblet_squat"]
    assert (row["source"], row["weight_kg"], row["waiting"]) == ("basic", None, True)
    assert row["max"] is None and row["ask"] == "baseline_or_test"
    nl = _get(client, lang="nl")
    assert nl["basic"] != _get(client)["basic"]


def test_saving_a_working_weight_stores_it_as_the_portal_and_uses_it(client, runtime) -> None:
    today = date.today()
    _plan(runtime)
    body = {
        "exercise": "goblet_squat",
        "weight_kg": 16,
        "reps": 10,
        "rir": 2.5,
        "lifted_on": today.isoformat(),
        "note": "example note",
    }
    reply = client.post("/api/strength/baselines", json=body, headers=WRITE)
    assert reply.status_code == 200, reply.text
    row = _rows(reply.json()["data"])["goblet_squat"]
    assert (row["source"], row["waiting"]) == ("baseline", False)
    assert row["history"][0]["weight_kg"] == 16.0 and row["history"][0]["note"] == "example note"
    with runtime.engine.connect() as conn:
        (stored,) = conn.execute(strength_baseline.select()).mappings().all()
    assert stored["author"] == "portal" and stored["basis"] == "baseline"
    assert _rows(_get(client))["goblet_squat"]["history"] == row["history"]


def test_a_max_the_athlete_gives_drives_the_weight_and_the_chip(client, runtime) -> None:
    _plan(runtime)
    reply = client.post(
        "/api/strength/baselines",
        json={"exercise": "goblet_squat", "weight_kg": 40, "basis": "max"},
        headers=WRITE,
    )
    row = _rows(reply.json()["data"])["goblet_squat"]
    assert (row["source"], row["waiting"]) == ("max", False)
    # The portal's "today" follows the configured timezone, not the host clock.
    on = today_in(runtime.settings.timezone).isoformat()
    assert row["max"] == {"kg": 40.0, "source": "max", "date": on}
    # 10 reps with 2 in reserve: 12 to failure, 70 % of 40 kg = 28 kg, rounded down
    assert row["weight_kg"] == 27.5
    with runtime.engine.connect() as conn:
        (stored,) = conn.execute(strength_baseline.select()).mappings().all()
    assert (stored["basis"], stored["reps"], stored["rir"]) == ("max", 1, 0.0)


def test_one_tap_confirms_the_shown_estimate_as_the_athletes_entry(client, runtime) -> None:
    _plan(runtime)
    _session(runtime, "s1", date.today() - timedelta(days=7), [(BACK, 60.0, 5)], rpe=8)
    shown = _rows(_get(client))["goblet_squat"]
    reply = client.post(
        "/api/strength/baselines/confirm", json={"exercise": "goblet_squat"}, headers=WRITE
    )
    assert reply.status_code == 200, reply.text
    row = _rows(reply.json()["data"])["goblet_squat"]
    assert (row["source"], row["waiting"], row["weight_kg"]) == (
        "baseline",
        False,
        shown["weight_kg"],
    )
    # nothing to confirm without a weight
    other = client.post(
        "/api/strength/baselines/confirm", json={"exercise": "lat_pulldown"}, headers=WRITE
    )
    assert other.status_code == 400 and other.json()["error"]


def test_a_coach_estimate_waits_until_confirmed_and_never_beats_history(client, runtime) -> None:
    _plan(runtime)
    sl.set_baseline(
        runtime.engine, "goblet_squat", weight_kg=14.0, reps=10, rir=2, basis="estimate",
        note="from your front squat, on the low side", lifted_on=date.today(),
        author="client:coach", today=date.today(),
    )  # fmt: skip
    row = _rows(_get(client))["goblet_squat"]
    assert (row["source"], row["waiting"], row["estimate"]) == ("estimate", True, True)
    assert row["note"] == "from your front squat, on the low side"
    assert row["max"]["source"] == "estimate"
    # real history wins over an estimate, however new it is
    _session(runtime, "s2", date.today() - timedelta(days=3), [(GOBLET, 18.0, 10)], rpe=8)
    assert _rows(_get(client))["goblet_squat"]["source"] == "recent"


def test_a_wrong_entry_is_refused_with_its_reason_and_stores_nothing(client, runtime) -> None:
    today = date.today()
    cases = [
        {"exercise": "no such exercise", "weight_kg": 40, "reps": 8},
        {"exercise": "back_squat", "weight_kg": 0, "reps": 8},
        {"exercise": "back_squat", "weight_kg": 40, "reps": 0},
        {"exercise": "back_squat", "weight_kg": 40, "reps": 8, "rpe": 11},
        {"exercise": "back_squat", "weight_kg": 40, "reps": 8, "rpe": 7, "rir": 2},
        {"exercise": "back_squat", "basis": "max"},  # a max is a weight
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
    assert client.post("/api/strength/baselines/confirm", json=body).status_code in (400, 403)


def test_a_share_link_never_reaches_the_starting_weights() -> None:
    share = Share(id="s", title="Example", pages=("*",), can_write=True)
    assert not share.allows("GET", "/strength/baselines")
    assert not share.allows("POST", "/strength/baselines")
    assert not share.allows("POST", "/strength/baselines/confirm")


def test_the_module_function_matches_the_route(runtime) -> None:
    data = sl.baselines(runtime.engine, "en", date(2030, 1, 2))
    assert data["date"] == "2030-01-02" and data["exercises"] == []
