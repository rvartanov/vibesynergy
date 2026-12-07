"""#382 step two: concept plans an AI session writes, checks and submits.

A concept is a workspace for a date range: it never touches the stored plan until it is
submitted, and then it is one plan revision with an entry and undo. The plans, sessions
and requests here are made up; today is frozen."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select

from vibesynergy.query import plan_concepts, plan_model, plan_proposals, plan_revision
from vibesynergy.store.schema import plan_link, plan_session, plan_version

FROZEN_NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
TODAY = FROZEN_NOW.date()
MONDAY = TODAY - timedelta(days=TODAY.weekday()) + timedelta(weeks=2)  # two weeks on


@pytest.fixture
def frozen(monkeypatch) -> None:
    from vibesynergy.core import timeutil
    from vibesynergy.mcp import server
    from vibesynergy.mcp.tools import orientation

    for module in (timeutil, server, orientation):
        monkeypatch.setattr(module, "today_in", lambda _zone=None: TODAY)
    for module in (timeutil, plan_proposals, plan_revision, plan_model, plan_concepts):
        monkeypatch.setattr(module, "utc_now", lambda: FROZEN_NOW)


def _mcp(runtime: Any, role: str = "own", client: str = "oa-app") -> Any:
    import anyio
    from mcp import Client

    from vibesynergy.mcp import roles
    from vibesynergy.mcp.identity import reset_connection, set_connection
    from vibesynergy.mcp.server import build_server

    roles.set_role(runtime.engine, client, role)
    scopes = frozenset({"read", "coach.write", "plan.write"})

    def call(tool: str, *, error: bool = False, **arguments: Any) -> Any:
        async def go():
            tokens = set_connection(client, scopes=scopes, label="Made-up app")
            try:
                async with Client(build_server(runtime)) as session:
                    return await session.call_tool(tool, arguments)
            finally:
                reset_connection(tokens)

        result = anyio.run(go)
        if error:
            assert result.is_error, result.structured_content
            return " ".join(getattr(b, "text", "") for b in result.content)
        assert not result.is_error, result.content
        return result.structured_content["data"]

    return call


def _plan(runtime: Any) -> str:
    """A plan with one session from a template and one the athlete wrote himself."""
    pid = plan_model.create_plan(
        runtime.engine,
        name="Made-up plan",
        start=TODAY,
        end=TODAY + timedelta(weeks=10),
        reason="made-up plan",
        author="athlete",
    )["plan_id"]
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=MONDAY + timedelta(days=1),
        name="Easy run 30'",
        sport="Run",
        description="Easy.\n\nMain set\n- 30m Z2 HR",
        reason="made-up",
        author="athlete",
        template={"id": "made_up_easy", "params": {}},
    )
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=MONDAY + timedelta(days=3),
        name="My own swim 40'",
        sport="Swim",
        description="Own set.\n\nMain set\n- 40m Z2 HR",
        reason="made-up",
        author="athlete",
    )
    return pid


def _planned(runtime: Any) -> dict[str, str]:
    with runtime.engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.id, plan_session.c.name).where(plan_session.c.status == "planned")
        ).all()
    return {r.id: r.name for r in rows}


def _versions(runtime: Any) -> int:
    with runtime.engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(plan_version)).scalar_one()


RUN = {
    "name": "Steady run 60'",
    "sport": "Run",
    "description": "Steady.\n\nMain set\n- 30m Z2 HR",  # says 60, steps take 30
}


def _open(call: Any, **extra: Any) -> int:
    found = call(
        "vibesynergy_plan_concept_open",
        start=MONDAY.isoformat(),
        end=(MONDAY + timedelta(days=13)).isoformat(),
        request="Two easy weeks, no runs on Friday",
        choices={"sport": "run", "weeks": 2},
        **extra,
    )
    return found["concept"]["id"]


def test_a_concept_changes_nothing_until_it_is_submitted(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    before, versions = _planned(runtime), _versions(runtime)
    ident = _open(call)
    written = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
        weeks=[{"monday": MONDAY.isoformat(), "note": "An easy made-up week.", "kind": "load"}],
    )
    assert written["counts"]["sessions"] == 1 and written["counts"]["weeks"] == 1
    added = written["weeks"][0]["added"]
    assert [a["name"] for a in added] == ["Steady run 60'"] and added[0]["id"]
    # Nothing stored, no plan version, nothing for the calendar or a device.
    assert _planned(runtime) == before and _versions(runtime) == versions
    with runtime.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(plan_link)).scalar_one() == 0
    preview = call("vibesynergy_plan_concept", concept_id=ident, full=True)
    assert preview["concept"]["request"] == "Two easy weeks, no runs on Friday"
    assert preview["concept"]["choices"] == {"sport": "run", "weeks": 2}
    assert preview["counts"] == {"weeks": 1, "targets": 0, "sessions": 1}
    first = preview["plan"][0]
    assert first["note"] == "An easy made-up week."
    assert {s["name"] for s in first["sessions"]} == {
        "Easy run 30'",
        "My own swim 40'",
        "Steady run 60'",
    }
    assert preview["changes"]["sessions"][0]["before"] is None
    listed = call("vibesynergy_plan_concept")["concepts"]
    assert [c["id"] for c in listed] == [ident] and "items" not in listed[0]


def test_the_check_runs_on_the_concept_as_it_would_be(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    day = MONDAY + timedelta(days=2)
    ident = _open(call)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": day.isoformat()}],
    )
    found = call("vibesynergy_plan_concept_check", concept_id=ident)
    adds = [f for f in found["findings"] if f["id"] == "workout.adds_up"]
    assert [f["where"]["date"] for f in adds] == [day.isoformat()]
    assert "no finding blocks" in found["note"]
    # The stored plan has no such session: its check does not find it.
    stored = call("vibesynergy_plan_check")
    assert day.isoformat() not in {f["where"].get("date") for f in stored["findings"]}


def test_submit_is_one_revision_with_undo_and_marks_the_concept(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident = _open(call)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
    )
    versions = _versions(runtime)
    out = call(
        "vibesynergy_plan_concept_submit", concept_id=ident, reason="Two easy made-up weeks."
    )
    assert out["status"] == "applied" and out["revision"]
    assert _versions(runtime) == versions + 1  # one plan version
    assert "Steady run 60'" in _planned(runtime).values()
    revision = plan_revision.get(runtime.engine, out["revision"])
    assert revision["cause"]["kind"] == "build" and revision["cause"]["concept"] == ident
    assert revision["cause"]["text"] == "Two easy weeks, no runs on Friday"
    concept = plan_concepts.get(runtime.engine, ident)
    assert concept["status"] == "submitted" and concept["revision_id"] == out["revision"]
    call("vibesynergy_plan_concept_submit", concept_id=ident, reason="again", error=True)
    plan_revision.revert(runtime.engine, out["revision"], author="athlete", today=TODAY)
    assert "Steady run 60'" not in _planned(runtime).values()


def test_an_empty_concept_takes_out_what_it_does_not_keep_but_not_his_own(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident = _open(call, start_from="empty")
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
    )
    preview = call("vibesynergy_plan_concept", concept_id=ident)
    week = preview["weeks"][0]
    assert [r["name"] for r in week["removed"]] == ["Easy run 30'"]  # from a template
    call("vibesynergy_plan_concept_submit", concept_id=ident, reason="A fresh made-up week.")
    names = set(_planned(runtime).values())
    assert names == {"My own swim 40'", "Steady run 60'"}  # his own session stays


def test_the_primary_coach_applies_on_request_and_proposes_his_own_sessions(
    runtime, frozen
) -> None:
    from vibesynergy.mcp import roles

    _plan(runtime)
    own_id = next(k for k, v in _planned(runtime).items() if v == "My own swim 40'")
    call = _mcp(runtime, roles.PRIMARY, client="oa-primary")
    # Without the athlete's request or approval it stays a concept.
    plain = _open(call)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=plain,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
    )
    kept = call("vibesynergy_plan_concept_submit", concept_id=plain, reason="made-up")
    assert kept["status"] == "concept" and kept["written"] is False
    assert plan_concepts.get(runtime.engine, plain)["status"] == "open"
    assert "Steady run 60'" not in _planned(runtime).values()
    # On his request: applied, and the change to his own session is a proposal.
    asked = _open(call, requested_by_athlete=True)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=asked,
        sessions=[
            {**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()},
            {"session_id": own_id, "remove": True},
        ],
    )
    preview = call("vibesynergy_plan_concept", concept_id=asked)
    assert preview["ownership"] == [{"kind": "sessions", "id": own_id, "why": "own_session"}]
    out = call("vibesynergy_plan_concept_submit", concept_id=asked, reason="As he asked.")
    assert out["status"] == "applied" and out["held"]["sessions"] == 1
    assert [p["tool"] for p in out["proposals"]] == ["vibesynergy_plan_session_skip"]
    assert "My own swim 40'" in _planned(runtime).values()  # untouched until he approves
    pending = plan_proposals.pending(runtime.engine)
    assert [p["arguments"] for p in pending] == [{"session_id": own_id}]


def test_an_advisory_coach_s_concept_stays_a_concept(runtime, frozen) -> None:
    from vibesynergy.mcp import roles

    _plan(runtime)
    call = _mcp(runtime, roles.ADVISORY, client="oa-advisor")
    ident = _open(call, requested_by_athlete=True)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
    )
    out = call("vibesynergy_plan_concept_submit", concept_id=ident, reason="made-up")
    assert out["status"] == "concept"
    assert "Steady run 60'" not in _planned(runtime).values()


def test_writes_are_checked_as_plan_writes_and_discard_sets_it_aside(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident = _open(call)
    outside = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(weeks=4)).isoformat()}],
        error=True,
    )
    assert "outside the concept" in outside
    unknown = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{"session_id": "made-up-id", "remove": True}],
        error=True,
    )
    assert "no session" in unknown
    # A session written and taken out again leaves nothing behind.
    first = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
    )
    new_id = first["weeks"][0]["added"][0]["id"]
    again = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{"session_id": new_id, "remove": True}],
    )
    assert again["counts"]["sessions"] == 0
    past = call(
        "vibesynergy_plan_concept_open",
        start=(TODAY - timedelta(days=7)).isoformat(),
        end=(TODAY - timedelta(days=1)).isoformat(),
        error=True,
    )
    assert "after today" in past
    gone = call("vibesynergy_plan_concept_discard", concept_id=ident)
    assert gone["concept"]["status"] == "discarded"
    assert call("vibesynergy_plan_concept")["concepts"] == []
    assert call("vibesynergy_plan_concept", status="discarded")["concepts"][0]["id"] == ident
    call("vibesynergy_plan_concept_write", concept_id=ident, sessions=[], error=True)


def test_the_coach_runner_sees_the_concept_tools_and_replan_keeps_to_its_revision(
    runtime,
) -> None:
    from vibesynergy.coach_runner import tools

    box = tools.ToolBox(runtime, tools.COACH_SCOPES)
    names = set(box.names)
    assert {
        "vibesynergy_plan_concept_open",
        "vibesynergy_plan_concept_write",
        "vibesynergy_plan_concept_check",
        "vibesynergy_plan_concept",
        "vibesynergy_plan_concept_submit",
        "vibesynergy_plan_concept_discard",
        "vibesynergy_kb_rules",
        "vibesynergy_kb_proposals",
    } <= names
    guard = tools.replan_guard()
    assert guard("vibesynergy_plan_concept_submit", {"concept_id": 1})
    assert guard("vibesynergy_plan_concept_check", {"concept_id": 1}) is None


def test_overlay_reads_the_plan_as_it_would_be() -> None:
    monday = date(2027, 1, 4)
    weeks = [{"n": 3, "monday": monday, "phase": "base", "kind": "load", "note": None}]
    sessions = [{"id": "a", "date": monday, "name": "A", "status": "planned"}]
    changes = {
        "weeks": [
            {
                "week": 4,
                "monday": (monday + timedelta(weeks=1)).isoformat(),
                "before": None,
                "after": {"phase": "base", "kind": "recovery"},
            }
        ],
        "sessions": [
            {"id": "a", "before": {}, "after": {"date": monday.isoformat(), "status": "skipped"}},
            {
                "id": "b",
                "before": None,
                "after": {"date": monday.isoformat(), "name": "B", "status": "planned"},
            },
        ],
    }
    got_weeks, got_sessions = plan_revision.overlay(weeks, sessions, changes)
    assert [w["n"] for w in got_weeks] == [3, 4] and got_weeks[1]["kind"] == "recovery"
    assert [s["id"] for s in got_sessions] == ["b"] and got_sessions[0]["date"] == monday
