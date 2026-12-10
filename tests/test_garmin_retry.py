"""vibesynergy_garmin_retry: send one planned session to Garmin again (#444)."""

from __future__ import annotations

from datetime import date

import anyio
import pytest
from mcp import Client
from test_garmin_strength import BLOCK, Garmin

from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import garmin_strength, plan_model
from vibesynergy.store.schema import audit_log, garmin_strength_delivery

TODAY = date(2026, 11, 2)
DAY = date(2026, 11, 3)
TOOL = "vibesynergy_garmin_retry"
FULL = frozenset({"read", "plan.write"})


@pytest.fixture
def api(runtime, monkeypatch) -> Garmin:
    fake = Garmin()
    monkeypatch.setattr(garmin_strength, "today_in", lambda tz: TODAY)
    monkeypatch.setattr(garmin_strength, "_garmin_connected", lambda rt: True)
    monkeypatch.setattr(garmin_strength, "_api", lambda rt: fake)
    plan_model.create_plan(
        runtime.engine,
        name="Example 27",
        start=TODAY,
        end=date(2026, 11, 29),
        reason="new season",
        author="athlete",
    )
    return fake


def _strength(runtime, name: str, day: date = DAY) -> str:
    return plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=day,
        name=name,
        sport="strength",
        description=BLOCK,
        reason="plan",
        author="Claude",
    )["session_id"]


def _call(rt, tool: str, scopes: frozenset[str] | None = FULL, **arguments):
    async def go():
        tokens = set_connection("oa-own", scopes=scopes, label="App") if scopes else None
        try:
            async with Client(build_server(rt)) as session:
                return await session.call_tool(tool, arguments)
        finally:
            if tokens:
                reset_connection(tokens)

    return anyio.run(go)


def _data(result) -> dict:
    assert not result.is_error, result.content[0].text
    return result.structured_content["data"]


def _work(rt) -> None:
    """What the worker does with the next queued delivery job."""
    job = rt.jobs.claim("test")
    assert job is not None
    garmin_strength.run(rt, (job.payload or {}).get("session_id"))
    rt.jobs.complete(job.id)


def _uploads(api: Garmin) -> list[tuple]:
    return [c for c in api.calls if c[0] == "upload"]


def test_one_session_is_retried_and_the_others_are_not_touched(runtime, api) -> None:
    first = _strength(runtime, "Kracht A")
    second = _strength(runtime, "Kracht B", date(2026, 11, 4))
    queued = _data(_call(runtime, TOOL, session_id=first))
    assert queued["status"] == "queued" and isinstance(queued["job_id"], int)
    assert api.calls == []  # nothing is sent while the job waits
    _work(runtime)
    assert [c[1] for c in _uploads(api)] == ["⚡ Kracht A"]
    done = _data(_call(runtime, TOOL, session_id=first, job_id=queued["job_id"]))
    assert done["status"] == "delivered" and done["on_garmin"] is True
    assert "not mean the watch" in done["note"]
    with runtime.engine.connect() as conn:
        ledger = {r.session_id for r in conn.execute(garmin_strength_delivery.select())}
    assert ledger == {first} and second not in ledger


def test_retrying_twice_leaves_one_workout_on_garmin(runtime, api) -> None:
    ident = _strength(runtime, "Kracht A")
    job = _data(_call(runtime, TOOL, session_id=ident))["job_id"]
    # The same retry while it waits is the same job.
    assert _data(_call(runtime, TOOL, session_id=ident))["job_id"] == job
    _work(runtime)
    again = _data(_call(runtime, TOOL, session_id=ident))
    assert again["status"] == "delivered" and again["job_id"] is None
    assert len(_uploads(api)) == 1 and len(api.on_calendar) == 1


def test_a_workout_gone_from_garmin_is_sent_again_without_a_duplicate(runtime, api) -> None:
    ident = _strength(runtime, "Kracht A")
    _data(_call(runtime, TOOL, session_id=ident))
    _work(runtime)
    api.on_calendar.clear()  # removed on Garmin's side
    queued = _data(_call(runtime, TOOL, session_id=ident))
    assert queued["status"] == "queued"
    _work(runtime)
    assert len(_uploads(api)) == 2 and len(api.on_calendar) == 1
    assert _data(_call(runtime, TOOL, session_id=ident))["status"] == "delivered"


def test_a_garmin_rejection_is_reported_with_its_reason(runtime, api) -> None:
    ident = _strength(runtime, "Kracht A")

    def refuse(workout):
        raise RuntimeError("Garmin: invalid step")

    api.upload_workout = refuse  # type: ignore[method-assign]
    queued = _data(_call(runtime, TOOL, session_id=ident))
    _work(runtime)
    out = _data(_call(runtime, TOOL, session_id=ident, job_id=queued["job_id"]))
    assert out["status"] == "failed" and "invalid step" in out["reason"]
    assert api.on_calendar == {}


def test_a_session_that_cannot_reach_garmin_fails_without_a_job(runtime, api) -> None:
    out = _data(_call(runtime, TOOL, session_id="p:2026-11-03:nothing"))
    assert out["status"] == "failed" and out["job_id"] is None
    assert "not a planned session" in out["reason"]


def test_the_whole_plan_needs_an_explicit_scope(runtime, api) -> None:
    ident = _strength(runtime, "Kracht A")
    missing = _call(runtime, TOOL)
    assert missing.is_error and "scope" in missing.content[0].text
    both = _call(runtime, TOOL, session_id=ident, scope="plan")
    assert both.is_error
    plan = _data(_call(runtime, TOOL, scope="plan"))
    assert plan["status"] == "queued" and plan["scope"] == "plan"
    assert [s["session_id"] for s in plan["sessions"]] == [ident]
    _work(runtime)
    done = _data(_call(runtime, TOOL, scope="plan", job_id=plan["job_id"]))
    assert done["status"] == "delivered"


def test_the_write_permission_is_enforced_and_the_call_is_audited(runtime, api) -> None:
    ident = _strength(runtime, "Kracht A")
    denied = _call(runtime, TOOL, scopes=frozenset({"read", "plan.propose"}), session_id=ident)
    assert denied.is_error and "isn't allowed" in denied.content[0].text
    assert api.calls == []
    with runtime.engine.connect() as conn:
        assert conn.execute(audit_log.select().where(audit_log.c.action == TOOL)).first()
    assert _data(_call(runtime, TOOL, session_id=ident))["status"] == "queued"
