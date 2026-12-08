"""A session of a delivered sport never silently misses the watch (#445).

Plan writes refuse a session without its ``[garmin]`` block or steps, with what to add; a
session that lost them anyway is named in the "on your watch?" check (cause ``no_steps``),
and "Try again" says per session what it does. All data is made up."""

from __future__ import annotations

from datetime import date

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import select, update
from test_garmin_strength import BLOCK

from vibesynergy import i18n
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import dashboard, garmin_strength, horizon, plan_model, plan_revision
from vibesynergy.store.schema import plan_session

TODAY = date(2026, 11, 2)
DAY = date(2026, 11, 3)
PROSE = "Squats, lunges and planks, about 40 minutes."
CLASS = 'Pilatesles in de sportschool.\n\n[garmin]\npilates "Pilatesles"\n\n- 60m free'


def _plan(runtime) -> None:
    plan_model.create_plan(
        runtime.engine,
        name="Example 27",
        start=TODAY,
        end=date(2026, 11, 29),
        reason="new season",
        author="athlete",
    )


def _set(runtime, sport, text, *, session_id=None, name="Session") -> dict:
    return plan_model.set_session(
        runtime.engine,
        session_id=session_id,
        day=DAY,
        name=name,
        sport=sport,
        description=text,
        reason="plan",
        author="Claude",
    )


def _stale(runtime, session_id: str) -> None:
    """Old data: a stored session that lost its block and steps (no write path allows it)."""
    with runtime.engine.begin() as conn:
        conn.execute(
            update(plan_session)
            .where(plan_session.c.id == session_id)
            .values(description=PROSE, workout={"steps": [], "garmin_block": ""})
        )


@pytest.mark.parametrize(
    "sport", ["WeightTraining", "Yoga", "MountainBikeRide", "GravelRide", "TrailRun", "Swim"]
)
def test_a_prose_only_session_of_a_delivered_sport_is_refused(runtime, sport) -> None:
    _plan(runtime)
    with pytest.raises(ValueError, match="would not reach the watch") as found:
        _set(runtime, sport, PROSE)
    assert "intervals-icu-workout-authoring" in str(found.value)
    with runtime.engine.connect() as conn:
        assert conn.execute(select(plan_session.c.id)).first() is None


def test_turning_a_delivered_session_into_prose_is_refused_and_keeps_it(runtime) -> None:
    _plan(runtime)
    ident = _set(runtime, "WeightTraining", BLOCK)["session_id"]
    with pytest.raises(ValueError, match=r"no \[garmin\] exercise block"):
        _set(runtime, None, PROSE, session_id=ident)  # the stored sport counts
    with runtime.engine.connect() as conn:
        workout = conn.execute(
            select(plan_session.c.workout).where(plan_session.c.id == ident)
        ).scalar()
    assert "[garmin]" in workout["garmin_block"]


def test_a_class_line_steps_and_a_sport_without_delivery_are_accepted(runtime) -> None:
    _plan(runtime)
    assert _set(runtime, "Yoga", CLASS, name="Pilates")["session_id"]
    assert _set(runtime, "WeightTraining", BLOCK, name="Kracht")["session_id"]
    assert _set(runtime, "MountainBikeRide", "Rustig.\n\n- 60m Z2 HR", name="MTB")["session_id"]
    assert _set(runtime, "Walk", "Rustig wandelen met de hond.", name="Wandeling")["session_id"]


def test_a_revision_with_a_prose_session_is_refused(runtime) -> None:
    _plan(runtime)
    with pytest.raises(ValueError, match="would not reach the watch"):
        plan_revision._prepare_sessions(
            runtime.engine,
            plan_model.current_plan_id(runtime.engine),
            [{"date": DAY, "name": "Mobiliteit", "sport": "Yoga", "description": PROSE}],
        )


def test_the_mcp_tool_refuses_with_what_to_add(runtime) -> None:
    _plan(runtime)

    async def go():
        async with Client(build_server(runtime)) as client:
            return await client.call_tool(
                "vibesynergy_plan_session_set",
                {
                    "reason": "adjusted",
                    "date": DAY.isoformat(),
                    "name": "Kracht A",
                    "sport": "WeightTraining",
                    "description": PROSE,
                },
            )

    result = anyio.run(go)
    text = result.content[0].text
    assert result.is_error
    assert "[garmin] block" in text and "template_id" in text
    assert "intervals-icu-workout-authoring" in text


def test_the_watch_check_names_a_session_without_steps(runtime, monkeypatch) -> None:
    _plan(runtime)
    ident = _set(runtime, "WeightTraining", BLOCK, name="Kracht A")["session_id"]
    _stale(runtime, ident)
    item = {
        "source": "vibesynergy",
        "kind": "workout",
        "date": DAY,
        "title": "Kracht A",
        "sport": "strength_training",
        "session_id": ident,
        "garmin_copies": [{"match": "name"}],  # an older copy is still on the watch
    }
    monkeypatch.setattr(horizon.plan_q, "plan", lambda *a, **k: {"items": [item]})
    out = horizon.status(runtime.engine, TODAY, 9)
    assert out["level"] == "warn"
    assert out["missing"] == [
        {
            "date": DAY.isoformat(),
            "title": "Kracht A",
            "session_id": ident,
            "cause": "no_steps",
            "error": garmin_strength.NO_BLOCK,
        }
    ]
    # The start page says it in plain words.
    monkeypatch.setattr(dashboard, "_attention", lambda *a, **k: [])
    monkeypatch.setattr(dashboard, "_plan_checks", lambda *a, **k: [])
    lines = [
        a["message"]
        for a in dashboard._attention_block(
            runtime.engine, TODAY, {}, {}, {}, [], i18n.translator("nl"), [], (9, ())
        )
        if a["area"] == "plan"
    ]
    assert any("Niet op je horloge: deze training heeft geen stappen." in x for x in lines)


def test_send_now_reports_per_session(runtime, monkeypatch) -> None:
    _plan(runtime)
    good = _set(runtime, "WeightTraining", BLOCK, name="Kracht A")["session_id"]
    bad = _set(runtime, "Yoga", CLASS, name="Pilates")["session_id"]
    _stale(runtime, bad)
    monkeypatch.setattr(garmin_strength, "today_in", lambda tz: TODAY)
    report = garmin_strength.send_report(runtime.engine, TODAY, (), 8)
    by_id = {r["session_id"]: r for r in report}
    assert by_id[good]["status"] == "sending"
    assert (by_id[bad]["status"], by_id[bad]["reason"]) == ("not_sent", garmin_strength.NO_BLOCK)

    api = TestClient(create_portal_app(runtime), base_url="http://localhost")
    write = {"x-vibesynergy": "portal", "origin": "http://localhost"}
    reply = api.post("/api/garmin/deliver_now", json={}, headers=write)
    assert reply.status_code == 200
    assert isinstance(reply.json()["data"]["sessions"], list)
