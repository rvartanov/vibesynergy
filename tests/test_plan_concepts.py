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
from vibesynergy.store.schema import (
    audit_log,
    change_comment,
    coach_reply,
    plan_link,
    plan_session,
    plan_target,
    plan_version,
    plan_week,
)

FROZEN_NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
TODAY = FROZEN_NOW.date()
MONDAY = TODAY - timedelta(days=TODAY.weekday()) + timedelta(weeks=2)  # two weeks on


def _freeze(monkeypatch, now: datetime) -> None:
    from vibesynergy.core import timeutil
    from vibesynergy.mcp import server

    for module in (timeutil, server):
        monkeypatch.setattr(module, "today_in", lambda _zone=None: now.date())
    for module in (timeutil, plan_proposals, plan_revision, plan_model, plan_concepts):
        monkeypatch.setattr(module, "utc_now", lambda: now)


@pytest.fixture
def frozen(monkeypatch) -> None:
    _freeze(monkeypatch, FROZEN_NOW)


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


def _flawed(call: Any) -> tuple[int, dict[str, Any]]:
    """A concept with one fixable flaw: a run named 60' whose steps take 30'."""
    ident = _open(call)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
    )
    found = call("vibesynergy_plan_concept_check", concept_id=ident)
    return ident, next(f for f in found["findings"] if f["id"] == "workout.adds_up")


def test_a_fixable_finding_gets_fixed_and_the_verdict_follows(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident, flaw = _flawed(call)
    # Nothing marked: the finding is open, so the concept is still being worked on.
    first = call("vibesynergy_plan_concept_check", concept_id=ident)
    assert flaw["status"] == "open" and first["verdict"]["state"] == "working"
    assert first["verdict"]["open"] >= 1
    # The AI coach fixes the session (60 minutes of steps) and marks it fixed.
    call(
        "vibesynergy_plan_concept_mark",
        concept_id=ident,
        marks=[{"key": flaw["key"], "status": "fixed"}],
    )
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[
            {
                **RUN,
                "date": (MONDAY + timedelta(days=2)).isoformat(),
                "description": "Steady.\n\nMain set\n- 60m Z2 HR",
            }
        ],
    )
    after = call("vibesynergy_plan_concept_check", concept_id=ident)
    assert flaw["key"] not in {f["key"] for f in after["findings"]}
    assert after["fixed"] == 1


def test_a_fixed_mark_does_not_hide_a_finding_that_is_still_there(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident, flaw = _flawed(call)
    call(
        "vibesynergy_plan_concept_mark",
        concept_id=ident,
        marks=[{"key": flaw["key"], "status": "fixed"}],
    )
    again = call("vibesynergy_plan_concept_check", concept_id=ident)
    still = next(f for f in again["findings"] if f["key"] == flaw["key"])
    assert still["status"] == "open" and again["verdict"]["state"] == "working"


def test_accepted_with_a_reason_and_asked_findings_make_the_verdict(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident, flaw = _flawed(call)
    others = [f for f in call("vibesynergy_plan_concept_check", concept_id=ident)["findings"]]
    marks = [
        {"key": f["key"], "status": "accepted", "reason": "It stands, made-up reason."}
        for f in others
        if f["key"] != flaw["key"]
    ]
    # Accepting needs a reason.
    said = call(
        "vibesynergy_plan_concept_mark",
        concept_id=ident,
        marks=[{"key": flaw["key"], "status": "accepted"}],
        error=True,
    )
    assert "reason" in said
    done = call(
        "vibesynergy_plan_concept_mark",
        concept_id=ident,
        marks=[
            *marks,
            {"key": flaw["key"], "status": "asked", "question": "Keep the run at 30 or 60?"},
        ],
    )
    assert done["verdict"] == {"state": "choices", "choices": 1}
    asked = next(f for f in done["findings"] if f["key"] == flaw["key"])
    assert asked["status"] == "asked" and asked["question"].startswith("Keep the run")
    # Once shown, the same marks lead with the choices; an unhandled finding needs a look.
    assert plan_concepts.verdict(done["findings"], shown=True)["state"] == "choices"
    open_one = [{**asked, "status": "open"}]
    shown = plan_concepts.verdict(open_one, shown=True)
    assert shown["state"] == "needs_look" and shown["reasons"][0]["en"]
    assert plan_concepts.verdict([], shown=True) == {"state": "ready", "choices": 0}


def test_at_most_three_questions_and_only_known_findings(runtime, frozen, monkeypatch) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident, _flaw = _flawed(call)
    said = call(
        "vibesynergy_plan_concept_mark",
        concept_id=ident,
        marks=[{"key": "nope", "status": "asked"}],
        error=True,
    )
    assert "no open finding" in said
    fake = plan_concepts._annotate(
        [{"id": f"check.{n}", "where": {"week": n}} for n in range(5)], {}
    )
    assert len({f["key"] for f in fake}) == 5
    monkeypatch.setattr(plan_concepts, "check", lambda *a, **k: {"findings": fake})
    ask = [{"key": f["key"], "status": "asked", "question": f"Q{n}"} for n, f in enumerate(fake)]
    with pytest.raises(plan_concepts.ConceptError, match="at most 3 questions"):
        plan_concepts.mark(
            runtime.engine,
            None,
            ident,
            ask[:4],
            today=TODAY,
            horizon_end=TODAY + timedelta(days=90),
        )


def test_marks_change_neither_the_version_nor_the_plan(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident, flaw = _flawed(call)
    before = plan_concepts.version(plan_concepts.get(runtime.engine, ident))
    planned, versions = _planned(runtime), _versions(runtime)
    call(
        "vibesynergy_plan_concept_mark",
        concept_id=ident,
        marks=[{"key": flaw["key"], "status": "asked", "question": "Which?"}],
    )
    assert plan_concepts.version(plan_concepts.get(runtime.engine, ident)) == before
    assert _planned(runtime) == planned and _versions(runtime) == versions
    other = _mcp(runtime, "advisory", client="oa-other")
    said = other(
        "vibesynergy_plan_concept_mark",
        concept_id=ident,
        marks=[{"key": flaw["key"], "status": "fixed"}],
        error=True,
    )
    assert "another AI session" in said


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


def _reply(runtime: Any, text: str) -> int:
    """A made-up reply of the athlete in the coach feed."""
    with runtime.engine.begin() as conn:
        return conn.execute(
            coach_reply.insert()
            .values(entry_id=1, at=FROZEN_NOW, updated_at=FROZEN_NOW, author="user", text=text)
            .returning(coach_reply.c.id)
        ).scalar_one()


def _comment(runtime: Any, text: str, author: str = "user", at: datetime = FROZEN_NOW) -> int:
    """A made-up comment on a change."""
    with runtime.engine.begin() as conn:
        return conn.execute(
            change_comment.insert()
            .values(subject="plan_revision", subject_id=1, at=at, author=author, text=text)
            .returning(change_comment.c.id)
        ).scalar_one()


def _used(runtime: Any) -> list[str]:
    with runtime.engine.connect() as conn:
        return [
            r.target
            for r in conn.execute(
                select(audit_log.c.target).where(audit_log.c.action == "plan.approval.used")
            )
        ]


def _write_run(call: Any, ident: int, days: int = 2, **extra: Any) -> dict[str, Any]:
    return call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=days)).isoformat(), **extra}],
    )


def test_the_primary_coach_applies_with_approval_and_proposes_his_own_sessions(
    runtime, frozen, monkeypatch
) -> None:
    from vibesynergy.coach_runner import replan
    from vibesynergy.mcp import roles

    _plan(runtime)
    own_id = next(k for k, v in _planned(runtime).items() if v == "My own swim 40'")
    call = _mcp(runtime, roles.PRIMARY, client="oa-primary")
    # Without approval it stays a concept; a bare request is not enough any more.
    plain = _open(call)
    _write_run(call, plain)
    kept = call("vibesynergy_plan_concept_submit", concept_id=plain, reason="made-up")
    assert kept["status"] == "concept" and kept["written"] is False
    assert plan_concepts.get(runtime.engine, plain)["status"] == "open"
    assert "Steady run 60'" not in _planned(runtime).values()
    # With his approval: applied, and the change to his own session is a proposal.
    approval = f"reply:{_reply(runtime, 'Akkoord, doe maar.')}"
    asked = _open(call)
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
    # While a revision runs nothing is submitted, and the approval is not taken.
    monkeypatch.setattr(replan, "running", lambda _rt: {"id": 1})
    monkeypatch.setattr(replan, "summary", lambda _found: "made-up")
    waiting = call(
        "vibesynergy_plan_concept_submit", concept_id=asked, reason="made-up", approval_id=approval
    )
    assert waiting["status"] == "waiting" and _used(runtime) == []
    monkeypatch.setattr(replan, "running", lambda _rt: None)
    out = call(
        "vibesynergy_plan_concept_submit",
        concept_id=asked,
        reason="As he agreed.",
        approval_id=approval,
    )
    assert out["status"] == "applied" and out["held"]["sessions"] == 1
    assert _used(runtime) == [approval]  # taken once the revision applied
    assert [p["tool"] for p in out["proposals"]] == ["vibesynergy_plan_session_skip"]
    assert "My own swim 40'" in _planned(runtime).values()  # untouched until he approves
    pending = plan_proposals.pending(runtime.engine)
    assert [p["arguments"] for p in pending] == [{"session_id": own_id}]
    # The same approval does not carry a later, other concept.
    _freeze(monkeypatch, FROZEN_NOW + timedelta(hours=2))
    later = _open(call)
    _write_run(call, later, days=4)
    used = call(
        "vibesynergy_plan_concept_submit",
        concept_id=later,
        reason="made-up",
        approval_id=approval,
        error=True,
    )
    assert "already used" in used


def test_the_coach_runner_applies_on_the_athlete_s_own_message(runtime, frozen) -> None:
    from vibesynergy.mcp import roles

    _plan(runtime)
    call = _mcp(runtime, roles.PRIMARY, client=roles.RUNNER_CLIENT)
    # Not his message (the AI coach's own comment), an unknown one (a chat message too).
    mine = _comment(runtime, "A made-up note by the coach.", author="client:oa-app")
    for ref in (f"comment:{mine}", "chat:7"):
        refused = call(
            "vibesynergy_plan_concept_open",
            start=MONDAY.isoformat(),
            end=(MONDAY + timedelta(days=13)).isoformat(),
            request_ref=ref,
            error=True,
        )
        assert "no such message" in refused
    # His own comment: applied at once, the entry quotes the reference.
    comment = _comment(runtime, "Make next week easier please.")
    asked = call(
        "vibesynergy_plan_concept_open",
        start=MONDAY.isoformat(),
        end=(MONDAY + timedelta(days=13)).isoformat(),
        request_ref=f"comment:{comment}",
    )["concept"]
    assert asked["request"] == "Make next week easier please."
    _write_run(call, asked["id"])
    out = call("vibesynergy_plan_concept_submit", concept_id=asked["id"], reason="As asked.")
    assert out["status"] == "applied"
    cause = plan_revision.get(runtime.engine, out["revision"])["cause"]
    assert cause["requested_by_athlete"] is True and cause["request_ref"] == f"comment:{comment}"
    with runtime.engine.connect() as conn:
        audited = conn.execute(
            select(audit_log.c.target).where(audit_log.c.action == "plan.concept.apply")
        ).scalars()
        assert list(audited) == [f"plan_concept:{asked['id']}"]


def _chat(runtime: Any, text: str, role: str = "user", at: datetime = FROZEN_NOW) -> int:
    """A made-up message in the chat with the AI coach (#382): the athlete's or its own."""
    from vibesynergy.store.schema import chat_message, chat_session

    with runtime.engine.begin() as conn:
        session = conn.execute(select(chat_session.c.id)).scalar()
        if session is None:
            session = conn.execute(
                chat_session.insert()
                .values(kind="main", created_at=at, last_used_at=at)
                .returning(chat_session.c.id)
            ).scalar_one()
        seq = len(conn.execute(select(chat_message.c.id)).all()) + 1
        return conn.execute(
            chat_message.insert()
            .values(
                session_id=session,
                seq=seq,
                role=role,
                text=text,
                status="done",
                created_at=at,
                updated_at=at,
            )
            .returning(chat_message.c.id)
        ).scalar_one()


def test_a_chat_message_is_checked_as_a_comment_or_reply(runtime, frozen) -> None:
    """chat:<id> (#382): the athlete's own message in the chat, fresh, used once."""
    from vibesynergy.mcp import roles

    _plan(runtime)
    call = _mcp(runtime, roles.PRIMARY, client=roles.RUNNER_CLIENT)
    # The AI coach's own answer in the chat is no ask of the athlete.
    answer = _chat(runtime, "A made-up answer of the coach.", role="assistant")
    refused = call(
        "vibesynergy_plan_concept_open",
        start=MONDAY.isoformat(),
        end=(MONDAY + timedelta(days=13)).isoformat(),
        request_ref=f"chat:{answer}",
        error=True,
    )
    assert "no such message" in refused
    # An old message of his stays a concept.
    old = _chat(runtime, "An old made-up ask.", at=FROZEN_NOW - timedelta(hours=49))
    stale = _open(call, request_ref=f"chat:{old}")
    _write_run(call, stale)
    assert call("vibesynergy_plan_concept_submit", concept_id=stale, reason="x")["status"] == (
        "concept"
    )
    # A fresh one gives the words, applies once, and not a second time.
    fresh = f"chat:{_chat(runtime, 'Make next week easier please.')}"
    asked = call(
        "vibesynergy_plan_concept_open",
        start=MONDAY.isoformat(),
        end=(MONDAY + timedelta(days=13)).isoformat(),
        request_ref=fresh,
    )["concept"]
    assert asked["request"] == "Make next week easier please."
    _write_run(call, asked["id"])
    out = call("vibesynergy_plan_concept_submit", concept_id=asked["id"], reason="As asked.")
    assert out["status"] == "applied"
    second = _open(call, request_ref=fresh)
    _write_run(call, second, days=4)
    again = call("vibesynergy_plan_concept_submit", concept_id=second, reason="made-up")
    assert again["status"] == "concept"
    assert plan_concepts.request_usable(runtime.engine, fresh) == (
        f"request_ref {fresh} already carried another submit"
    )


def test_the_coach_runner_s_ref_is_recent_and_used_once(runtime, frozen) -> None:
    from vibesynergy.mcp import roles

    _plan(runtime)
    call = _mcp(runtime, roles.PRIMARY, client=roles.RUNNER_CLIENT)
    # An old message of the athlete: it stays a concept.
    old = _comment(runtime, "An old made-up ask.", at=FROZEN_NOW - timedelta(hours=49))
    stale = _open(call, request_ref=f"comment:{old}")
    _write_run(call, stale)
    out = call("vibesynergy_plan_concept_submit", concept_id=stale, reason="made-up")
    assert out["status"] == "concept"
    # A recent one carries one submit; a second concept on the same message stays a concept.
    fresh = f"comment:{_comment(runtime, 'A recent made-up ask.')}"
    first = _open(call, request_ref=fresh)
    _write_run(call, first)
    applied = call("vibesynergy_plan_concept_submit", concept_id=first, reason="As asked.")
    assert applied["status"] == "applied"
    second = _open(call, request_ref=fresh)
    _write_run(call, second, days=4)
    again = call("vibesynergy_plan_concept_submit", concept_id=second, reason="made-up")
    assert again["status"] == "concept"
    assert plan_concepts.request_usable(runtime.engine, fresh) == (
        f"request_ref {fresh} already carried another submit"
    )
    with runtime.engine.connect() as conn:
        used = conn.execute(
            select(audit_log.c.target).where(audit_log.c.action == plan_concepts.REQUEST_USED)
        ).scalars()
        assert list(used) == [fresh]


def test_an_app_applies_with_the_chat_setting_and_the_athlete_s_yes(runtime, frozen) -> None:
    from vibesynergy.mcp import roles
    from vibesynergy.query import chat_approval

    _plan(runtime)
    call = _mcp(runtime, roles.PRIMARY, client="oa-chat")
    ident = _open(call)
    _write_run(call, ident)
    off = call(
        "vibesynergy_plan_concept_submit",
        concept_id=ident,
        reason="made-up",
        athlete_confirmed=True,
        confirmation="Ja, doe maar.",
    )
    assert off["status"] == "concept"  # the setting is off
    chat_approval.set_enabled(runtime.engine, "oa-chat", True)
    unclear = call(
        "vibesynergy_plan_concept_submit",
        concept_id=ident,
        reason="made-up",
        athlete_confirmed=True,
        confirmation="Misschien later.",
    )
    assert unclear["status"] == "concept"
    without = call("vibesynergy_plan_concept_submit", concept_id=ident, reason="made-up")
    assert without["status"] == "concept"
    out = call(
        "vibesynergy_plan_concept_submit",
        concept_id=ident,
        reason="As agreed in the chat.",
        athlete_confirmed=True,
        confirmation="Ja, doe maar.",
    )
    assert out["status"] == "applied"
    with runtime.engine.connect() as conn:
        row = conn.execute(
            select(audit_log.c.target, audit_log.c.detail).where(
                audit_log.c.action == "plan.chat_change.apply"
            )
        ).one()
    assert row.target == f"plan_concept:{ident}"
    assert row.detail["confirmation"] == "Ja, doe maar." and row.detail["revision"]


def test_an_advisory_coach_s_concept_stays_a_concept(runtime, frozen) -> None:
    from vibesynergy.mcp import roles

    _plan(runtime)
    call = _mcp(runtime, roles.ADVISORY, client="oa-advisor")
    ident = _open(call, request_ref=f"comment:{_comment(runtime, 'Please plan it.')}")
    _write_run(call, ident)
    out = call("vibesynergy_plan_concept_submit", concept_id=ident, reason="made-up")
    assert out["status"] == "concept"
    assert "Steady run 60'" not in _planned(runtime).values()


def test_only_the_author_or_the_own_agent_changes_a_concept(runtime, frozen) -> None:
    from vibesynergy.mcp import roles

    _plan(runtime)
    author = _mcp(runtime, roles.PRIMARY, client="oa-author")
    ident = _open(author)
    other = _mcp(runtime, roles.ADVISORY, client="oa-other")
    for tool, extra in (
        ("vibesynergy_plan_concept_write", {"sessions": []}),
        ("vibesynergy_plan_concept_discard", {}),
        ("vibesynergy_plan_concept_submit", {"reason": "made-up"}),
    ):
        said = other(tool, concept_id=ident, error=True, **extra)
        assert "another AI session" in said
    assert plan_concepts.get(runtime.engine, ident)["status"] == "open"
    # The athlete's own agent may write into any concept.
    own = _mcp(runtime, roles.OWN, client="oa-own")
    _write_run(own, ident)
    assert plan_concepts.get(runtime.engine, ident)["items"]["sessions"]


def test_a_concept_partly_in_the_past_stays_usable(runtime, frozen, monkeypatch) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    soon = TODAY + timedelta(days=2)
    found = call(
        "vibesynergy_plan_concept_open",
        start=(TODAY + timedelta(days=1)).isoformat(),
        end=(MONDAY + timedelta(days=13)).isoformat(),
    )["concept"]
    ident = found["id"]
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[
            {**RUN, "date": soon.isoformat()},
            {**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()},
        ],
        weeks=[{"monday": (soon - timedelta(days=soon.weekday())).isoformat(), "note": "Soon."}],
    )
    # Days later the first session and its week lie in the past.
    later = FROZEN_NOW + timedelta(days=9)
    _freeze(monkeypatch, later)
    preview = call("vibesynergy_plan_concept", concept_id=ident)
    assert {(i["kind"], i.get("date") or i.get("monday")) for i in preview["left_out"]} == {
        ("session", soon.isoformat()),
        ("week", (soon - timedelta(days=soon.weekday())).isoformat()),
    }
    assert preview["counts"]["sessions"] == 1
    assert call("vibesynergy_plan_concept_check", concept_id=ident)["left_out"]
    # A new write into the past is still refused, the rest of the concept can be dropped.
    past = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{**RUN, "date": soon.isoformat()}],
        error=True,
    )
    assert "on or before today" in past
    out = call("vibesynergy_plan_concept_submit", concept_id=ident, reason="The rest of it.")
    assert out["status"] == "applied" and out["counts"]["sessions"] == 1
    assert len(out["left_out"]) == 2


def test_drop_forgets_the_concept_s_change_not_the_stored_session(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    easy_id = next(k for k, v in _planned(runtime).items() if v == "Easy run 30'")
    ident = _open(call)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        sessions=[{"session_id": easy_id, "remove": True}],
        weeks=[{"monday": MONDAY.isoformat(), "note": "made-up"}],
        targets=[{"monday": MONDAY.isoformat(), "sport": "run", "time_s": 3600}],
    )
    dropped = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        drop=[
            {"session_id": easy_id},
            {"monday": MONDAY.isoformat()},
            {"monday": MONDAY.isoformat(), "sport": "run"},
        ],
    )
    assert dropped["counts"] == {"weeks": 0, "targets": 0, "sessions": 0}
    missing = call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        drop=[{"session_id": easy_id}],
        error=True,
    )
    assert "no change to session" in missing
    assert "Easy run 30'" in _planned(runtime).values()


def test_changes_since_open_are_listed_and_later_sessions_kept(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    easy_id = next(k for k, v in _planned(runtime).items() if v == "Easy run 30'")
    stored = _open(call)
    empty = _open(call, start_from="empty")
    _write_run(call, stored, session_id=easy_id)
    _write_run(call, empty, days=5)
    # After both were opened the athlete changes one session and adds another.
    plan_model.set_session(
        runtime.engine,
        session_id=easy_id,
        day=MONDAY + timedelta(days=1),
        name="Easy run 35'",
        sport="Run",
        description="Easy.\n\nMain set\n- 35m Z2 HR",
        reason="made-up",
        author="athlete",
        template={"id": "made_up_easy", "params": {}},
    )
    added = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=MONDAY + timedelta(days=4),
        name="Late easy run 20'",
        sport="Run",
        description="Easy.\n\nMain set\n- 20m Z2 HR",
        reason="made-up",
        author="athlete",
        template={"id": "made_up_easy", "params": {}},
    )["session_id"]
    seen = call("vibesynergy_plan_concept", concept_id=stored)["changed_since_open"]
    assert seen == [
        {
            "kind": "session",
            "id": easy_id,
            "date": (MONDAY + timedelta(days=1)).isoformat(),
            "name": "Easy run 35'",
            "effect": "overwritten",
        }
    ]
    blank = call("vibesynergy_plan_concept", concept_id=empty)["changed_since_open"]
    assert {(c["id"], c["effect"]) for c in blank} == {(easy_id, "removed"), (added, "kept")}
    out = call("vibesynergy_plan_concept_submit", concept_id=empty, reason="A fresh week.")
    assert out["status"] == "applied"
    names = set(_planned(runtime).values())
    assert "Late easy run 20'" in names and "Easy run 35'" not in names


def test_undo_after_an_empty_submit_brings_the_range_back(runtime, frozen) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    plan_revision.apply(
        runtime.engine,
        reason="made-up setup",
        author="athlete",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=TODAY + timedelta(weeks=8),
        weeks=[{"monday": MONDAY, "note": "Old note.", "phase": "base", "hours": {"run": 3}}],
        targets=[{"monday": MONDAY, "sport": "run", "time_s": 7200}],
    )
    before = _planned(runtime)
    ident = _open(call, start_from="empty")
    _write_run(call, ident)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        weeks=[{"monday": MONDAY.isoformat(), "kind": "load"}],
    )
    preview = call("vibesynergy_plan_concept", concept_id=ident, full=True)
    week = next(c for c in preview["changes"]["weeks"] if c["monday"] == MONDAY.isoformat())
    assert week["after"]["note"] is None and week["after"]["phase"] is None
    assert week["after"]["kind"] == "load"
    assert [t["after"] for t in preview["changes"]["targets"]] == [None]
    out = call("vibesynergy_plan_concept_submit", concept_id=ident, reason="A fresh week.")
    plan_revision.revert(runtime.engine, out["revision"], author="athlete", today=TODAY)
    assert _planned(runtime) == before
    with runtime.engine.connect() as conn:
        note = conn.execute(select(plan_week.c.note).where(plan_week.c.monday == MONDAY)).scalar()
        target = conn.execute(select(plan_target.c.time_s)).scalar()
    assert note == "Old note." and target == 7200


def test_a_concept_is_submitted_once(runtime, frozen, monkeypatch) -> None:
    call = _mcp(runtime)
    _plan(runtime)
    ident = _open(call)
    _write_run(call, ident)
    found = plan_concepts.get(runtime.engine, ident)
    args = {
        "reason": "made-up",
        "author": found["author"],
        "today": TODAY,
        "horizon_end": TODAY + timedelta(weeks=8),
        "own": True,
    }
    # A failure inside the revision's transaction leaves no revision and an open concept.
    versions = _versions(runtime)

    def broken(*_a: Any, **_k: Any) -> None:
        raise plan_proposals.ApprovalError("made-up failure")

    monkeypatch.setattr(plan_proposals, "use_in", broken)
    with pytest.raises(plan_proposals.ApprovalError):
        plan_concepts.submit(runtime.engine, ident, approval="reply:1", **args)
    assert _versions(runtime) == versions
    assert plan_concepts.get(runtime.engine, ident)["status"] == "open"
    # Two submits that both read it as open: the second makes no second revision.
    monkeypatch.setattr(plan_concepts, "_open", lambda *_a, **_k: found)
    first = plan_concepts.submit(runtime.engine, ident, **args)
    assert first["revision"]
    with pytest.raises(plan_concepts.ConceptError, match="meanwhile"):
        plan_concepts.submit(runtime.engine, ident, **args)
    assert _versions(runtime) == versions + 1
    assert plan_concepts.get(runtime.engine, ident)["revision_id"] == first["revision"]


def test_sessions_a_concept_wrote_are_not_the_athlete_s_own(runtime, frozen) -> None:
    from vibesynergy.mcp import roles

    _plan(runtime)
    own = _mcp(runtime)
    ident = _open(own)
    _write_run(own, ident)
    own("vibesynergy_plan_concept_submit", concept_id=ident, reason="made-up")
    made = next(k for k, v in _planned(runtime).items() if v == "Steady run 60'")
    with runtime.engine.connect() as conn:
        row = dict(
            conn.execute(select(plan_session).where(plan_session.c.id == made)).mappings().one()
        )
    assert row["workout"]["origin"] == plan_model.CONCEPT
    primary = _mcp(runtime, roles.PRIMARY, client="oa-primary")
    later = _open(primary)
    primary(
        "vibesynergy_plan_concept_write",
        concept_id=later,
        sessions=[{"session_id": made, "remove": True}],
    )
    assert primary("vibesynergy_plan_concept", concept_id=later)["ownership"] == []


def test_the_first_plan_comes_from_a_concept(runtime, frozen) -> None:
    call = _mcp(runtime)
    assert plan_model.current_plan_id(runtime.engine) is None
    ident = _open(call)
    _write_run(call, ident)
    call(
        "vibesynergy_plan_concept_write",
        concept_id=ident,
        weeks=[{"monday": MONDAY.isoformat(), "phase": "base", "kind": "load"}],
    )
    preview = call("vibesynergy_plan_concept", concept_id=ident)
    assert preview["first_plan"] is True and preview["counts"]["sessions"] == 1
    assert plan_model.current_plan_id(runtime.engine) is None  # nothing made yet
    call("vibesynergy_plan_concept_check", concept_id=ident)
    out = call("vibesynergy_plan_concept_submit", concept_id=ident, reason="A first plan.")
    assert out["status"] == "applied"
    assert plan_model.current_plan_id(runtime.engine) == plan_concepts.FIRST_PLAN_ID
    assert set(_planned(runtime).values()) == {"Steady run 60'"}
    plan_revision.revert(runtime.engine, out["revision"], author="athlete", today=TODAY)
    assert _planned(runtime) == {}
    with runtime.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(plan_week)).scalar_one() == 0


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


def test_an_empty_concept_ends_the_swims_left_out_without_a_pool(runtime, frozen) -> None:
    from vibesynergy.query import equipment_plan, workout_library, workout_method, workout_rerender

    call = _mcp(runtime)
    _plan(runtime)
    method = workout_method.load(None)
    done = workout_library.render("swim_endurance", "en", method)
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=MONDAY + timedelta(days=4),
        name=done["name"],
        sport="Swim",
        description=done["text"],
        reason="made-up",
        author="mcp",
        template=workout_rerender.stamp(done, method, "en"),
    )
    assert equipment_plan.save(runtime, ["pool"], [], TODAY)["dropped"] == 1
    ident = _open(call, start_from="empty")
    _write_run(call, ident)
    call("vibesynergy_plan_concept_submit", concept_id=ident, reason="A fresh made-up week.")
    assert equipment_plan.save(runtime, [], [], TODAY)["back"] == 0
    assert done["name"] not in _planned(runtime).values()


def test_an_agreed_swim_left_out_is_not_held_by_an_empty_concept(runtime, frozen) -> None:
    call = _mcp(runtime)
    pid = _plan(runtime)
    day = MONDAY + timedelta(days=4)
    plan_revision.apply(
        runtime.engine,
        reason="made up (approved by the athlete)",
        author="mcp",
        cause={"kind": "build"},
        today=TODAY,
        horizon_end=day,
        sessions=[
            {
                "id": f"{pid}:{day.isoformat()}:swim",
                "date": day,
                "name": "Made-up swim",
                "sport": "Swim",
                "description": "- 30m Z2 HR",
                "slot": "swim",
                "left_out": {"item": "pool"},
            }
        ],
    )
    assert len(plan_revision.left_out_ids(runtime.engine, pid, TODAY)) == 1
    ident = _open(call, start_from="empty")
    _write_run(call, ident)
    call("vibesynergy_plan_concept_submit", concept_id=ident, reason="A fresh made-up week.")
    assert plan_revision.left_out_ids(runtime.engine, pid, TODAY) == []


def _submit_shown(runtime: Any, ident: int, stamp: str) -> dict[str, Any]:
    return plan_concepts.submit(
        runtime.engine,
        ident,
        reason="shown and agreed",
        author="portal",
        today=TODAY,
        horizon_end=TODAY + timedelta(days=8),
        own=True,
        expected=stamp,
    )


def test_a_preview_of_an_older_plan_is_not_applied_over_a_newer_edit(runtime, frozen) -> None:
    _plan(runtime)
    call = _mcp(runtime)
    ident = _open(call)
    _write_run(call, ident)
    stamp = plan_concepts.shown_stamp(runtime.engine, plan_concepts.get(runtime.engine, ident))
    easy = next(i for i, name in _planned(runtime).items() if name.startswith("Easy"))
    plan_model.move_session(
        runtime.engine,
        session_id=easy,
        day=MONDAY + timedelta(days=5),
        reason="test",
        author="athlete",
    )
    before = _versions(runtime)
    with pytest.raises(plan_concepts.ConceptChanged):
        _submit_shown(runtime, ident, stamp)
    assert _versions(runtime) == before
    fresh = plan_concepts.shown_stamp(runtime.engine, plan_concepts.get(runtime.engine, ident))
    assert _submit_shown(runtime, ident, fresh)["revision"]


def test_the_check_says_when_the_plan_would_refuse_the_concept(
    runtime, frozen, monkeypatch
) -> None:
    from vibesynergy.query import plan_guard

    _plan(runtime)
    call = _mcp(runtime)
    ident = _open(call)
    _write_run(call, ident)
    given = {"today": TODAY, "horizon_end": TODAY + timedelta(days=8)}
    folder = runtime.settings.data_dir
    assert plan_concepts.check(runtime.engine, folder, ident, **given)["refused"] is None
    fault = {"kind": "group", "date": "2027-03-01", "sessions": [], "text": "half a workout"}
    monkeypatch.setattr(plan_guard, "check", lambda *args: [fault])
    assert plan_concepts.preview(runtime.engine, ident, **given)["faults"] == [fault]
    assert (
        "half a workout" in plan_concepts.check(runtime.engine, folder, ident, **given)["refused"]
    )


@pytest.mark.parametrize("nothing", [False, True])
def test_a_concept_written_while_it_is_submitted_stays_open(
    runtime, frozen, monkeypatch, nothing
) -> None:
    _plan(runtime)
    call = _mcp(runtime)
    ident = _open(call)
    _write_run(call, ident)
    real, left = plan_concepts._inputs, [True]

    def meanwhile(*args: Any, **kwargs: Any) -> Any:
        found = real(*args, **kwargs)
        if left:
            left.pop()
            _write_run(call, ident, days=4)
        return {**found, "sessions": [], "weeks": [], "targets": []} if nothing else found

    monkeypatch.setattr(plan_concepts, "_inputs", meanwhile)
    before = _versions(runtime)
    with pytest.raises(plan_concepts.ConceptChanged):
        plan_concepts.submit(
            runtime.engine, ident, reason="go", author="portal", today=TODAY,
            horizon_end=TODAY + timedelta(days=8), own=True,
        )  # fmt: skip
    assert _versions(runtime) == before
    assert plan_concepts.get(runtime.engine, ident)["status"] == plan_concepts.OPEN


def test_a_proposal_is_made_on_the_plan_it_shows(runtime, frozen, monkeypatch) -> None:
    from vibesynergy.query import plan_proposals

    _plan(runtime)
    easy = next(i for i, name in _planned(runtime).items() if name.startswith("Easy"))
    real, tries = plan_proposals._adjust, []

    def meanwhile(*args: Any, **kwargs: Any) -> Any:
        found = real(*args, **kwargs)
        tries.append(1)
        if len(tries) == 1:
            plan_model.set_session(
                runtime.engine, session_id=easy, day=MONDAY + timedelta(days=5), name="My own run",
                sport="Run", description="- 40m Z2 HR", reason="mine", author="athlete",
            )  # fmt: skip
        return found

    monkeypatch.setattr(plan_proposals, "_adjust", meanwhile)
    made = plan_proposals.propose_adjustment(
        runtime, reason="Rest", cause={"kind": "x", "text": "x"}, weeks=None, targets=None,
        sessions=[{"session_id": easy, "remove": True}], author="agent-a",
    )  # fmt: skip
    assert len(tries) == 2
    assert [i["name"] for i in made["summary"]["items"]] == ["My own run"]


def test_a_proposal_that_could_never_be_approved_leaves_the_open_one(runtime, frozen) -> None:
    from vibesynergy.query import plan_guard

    _plan(runtime)
    ids = []
    for slot, sport in (("ms1-ride", "Ride"), ("ms2-run", "Run")):
        made = plan_model.set_session(
            runtime.engine, session_id=None, day=MONDAY + timedelta(days=5), name=f"Part {sport}",
            sport=sport, slot=slot, description="- 40m Z2 HR", reason="made-up", author="athlete",
        )  # fmt: skip
        ids.append(made["session_id"])

    def propose(sessions: list[str]) -> Any:
        return plan_proposals.propose_adjustment(
            runtime, reason="Rest", cause={"kind": "x", "text": "x"}, weeks=None, targets=None,
            sessions=[{"session_id": i, "remove": True} for i in sessions], author="agent-a",
        )  # fmt: skip

    whole = propose(ids)
    with pytest.raises(plan_guard.Broken):
        propose(ids[1:])
    assert [p["id"] for p in plan_proposals.pending(runtime.engine)] == [whole["id"]]


def test_what_waits_for_a_yes_is_no_part_of_the_check(runtime, frozen, monkeypatch) -> None:
    """The week an athlete agreed waits, so its change is not in what is checked and applied."""
    pid = _plan(runtime)
    plan_model.set_week(
        runtime.engine, week=3, kind="load", author="athlete",
        reason="made up (approved by the athlete)",
    )  # fmt: skip
    checked = []
    monkeypatch.setattr(
        plan_concepts, "_refuse_half", lambda e, d, c, changes, t: checked.append(changes)
    )
    opened = plan_concepts.open_concept(
        runtime.engine, start=MONDAY, end=MONDAY + timedelta(days=6), request="made-up",
        choices=None, author="agent-a", today=TODAY,
    )  # fmt: skip
    ident = opened["id"]
    plan_concepts.write(
        runtime.engine, ident, author="agent-a", own=False, today=TODAY, horizon_end=TODAY,
        weeks=[{"monday": MONDAY.isoformat(), "kind": "recovery"}],
        sessions=[{**RUN, "date": (MONDAY + timedelta(days=2)).isoformat()}],
    )  # fmt: skip
    out = plan_concepts.submit(
        runtime.engine, ident, reason="go", author="agent-a", today=TODAY,
        horizon_end=TODAY + timedelta(days=8), own=False,
    )  # fmt: skip
    assert pid and out["held"]["weeks"] == 1
    assert [w["monday"] for w in checked[0]["weeks"]] == [MONDAY.isoformat()]
    assert checked[1]["weeks"] == [] and checked[1]["sessions"]
