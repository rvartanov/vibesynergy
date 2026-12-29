"""Plan changes the athlete agreed to in the chat (#319): a per-app setting, applied once,
visible with undo, and a proposal whenever the setting, the words or the checks say no."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import func, select

from vibesynergy.core.timeutil import today_in
from vibesynergy.mcp import roles
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.portal.share import Share
from vibesynergy.query import chat_approval, daily_coach, inbox, plan_model
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import (
    audit_log,
    coach_decision_log,
    plan_chat_change,
    plan_proposal,
    plan_session,
    plan_target,
    plan_version,
)

HOST = "https://server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": HOST}
ADVISOR, OWN_AGENT = "oa-advisor", "oa-own"
SUGGEST = frozenset({"read", "coach.write", "plan.propose"})
FULL = frozenset({"read", "coach.write", "diary.write", "plan.propose", "plan.write"})
RIDE = "Warmup\n- 10m 50-60%\n\nMain set\n- 40m 65-75%\n\nCooldown\n- 10m 50-60%"
YES = "Ja, doe maar, zet hem op donderdag"


_DAY: list[date] = []


@pytest.fixture
def rt(runtime):
    # One calendar day for the whole test: a run that crosses local midnight must not compare
    # dates computed on either side of it.
    _DAY[:] = [today_in(runtime.settings.timezone)]
    roles.set_role(runtime.engine, ADVISOR, roles.ADVISORY)
    roles.set_role(runtime.engine, OWN_AGENT, roles.OWN)
    return runtime


def _today(rt) -> date:
    return _DAY[0]


def _call(rt, tool: str, client: str = ADVISOR, scopes=SUGGEST, **arguments):
    async def go():
        tokens = set_connection(client, scopes=scopes, label="Chat app")
        try:
            async with Client(build_server(rt)) as session:
                return await session.call_tool(tool, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _data(result) -> dict:
    assert not result.is_error, result.content[0].text
    return result.structured_content["data"]


def _plan(rt) -> str:
    start = _today(rt) - timedelta(days=_today(rt).weekday())
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=27),
        reason="new season",
        author="athlete",
    )
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=_today(rt) + timedelta(days=1),
        name="Duurrit Z2 60'",
        sport="Ride",
        description=RIDE,
        reason="plan",
        author="athlete",
    )["session_id"]


def _day_of(rt, session_id: str) -> date:
    with rt.engine.connect() as conn:
        return conn.execute(
            select(plan_session.c.date).where(plan_session.c.id == session_id)
        ).scalar_one()


def _versions(rt) -> int:
    with rt.engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(plan_version)).scalar_one()


def _move(rt, session: str, days: int = 3, **extra):
    return _call(
        rt,
        "vibesynergy_plan_session_move",
        reason="Rustiger na de zware week",
        session_id=session,
        date=(_today(rt) + timedelta(days=days)).isoformat(),
        **extra,
    )


def test_with_the_setting_off_an_agreed_change_is_a_proposal_with_its_link(rt) -> None:
    session = _plan(rt)
    held = _data(_move(rt, session, athlete_confirmed=True, confirmation=YES))
    assert held["status"] == "waiting" and held["written"] is False
    assert held["proposal_id"] == held["proposal"]["id"]
    assert held["link"] == f"#/inbox?proposal={held['proposal_id']}"
    assert held["held_because"] == ["setting_off"]
    assert "Settings" in held["note"]
    assert _day_of(rt, session) == _today(rt) + timedelta(days=1)


def test_every_proposal_returns_waiting_and_its_link(rt) -> None:
    session = _plan(rt)
    held = _data(_move(rt, session))
    assert held["status"] == "waiting"
    assert held["link"] == f"#/inbox?proposal={held['proposal_id']}"
    assert "held_because" not in held


def test_with_the_setting_on_an_agreed_change_applies_visibly_and_can_be_undone(rt) -> None:
    session = _plan(rt)
    chat_approval.set_enabled(rt.engine, ADVISOR, True)
    target = _today(rt) + timedelta(days=3)
    done = _data(_move(rt, session, athlete_confirmed=True, confirmation=YES))
    assert done["status"] == "applied" and done["written"] is True
    assert done["replay"] is False and done["confirmation"] == YES
    assert done["undo"]["call"]["tool"] == "vibesynergy_plan_session_move"
    assert _day_of(rt, session) == target
    with rt.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(plan_proposal)).scalar_one() == 0
        version = conn.execute(
            select(plan_version.c.reason).order_by(plan_version.c.n.desc())
        ).first()
        feed = conn.execute(
            select(coach_decision_log.c.meta, coach_decision_log.c.text)
            .where(coach_decision_log.c.entry_type == "plan_change")
            .order_by(coach_decision_log.c.id.desc())
        ).first()
    # The plan's change log: the app's name, "agreed in chat" and his words.
    assert "agreed in chat with Chat app" in version.reason and YES in version.reason
    assert feed.meta["chat"] == {
        "app": "Chat app",
        "confirmation": YES,
        "change_id": done["change_id"],
    }
    # He agreed himself: no notice, but it stays in reach under Waiting for you, with Undo.
    listed = inbox.inbox(rt, _today(rt))
    assert not [n for n in listed["notices"] if n["kind"] == "plan_chat_change"]
    (agreed,) = listed["agreed"]
    assert agreed["id"] == done["change_id"] and agreed["undo_available"]
    # Undo in the portal puts the session back.
    settings = replace(rt.settings, server={"public_url": HOST})
    portal_rt = Runtime.open(settings)
    try:
        client = TestClient(create_portal_app(portal_rt), base_url=HOST)
        undone = client.post(f"/api/plan_chat_changes/{done['change_id']}/undo", headers=WRITE)
        assert undone.status_code == 200, undone.text
        assert undone.json()["data"]["change"]["status"] == "undone"
        again = client.post(f"/api/plan_chat_changes/{done['change_id']}/undo", headers=WRITE)
        assert again.status_code == 400
    finally:
        portal_rt.close()
    assert _day_of(rt, session) == _today(rt) + timedelta(days=1)


def test_a_primary_ai_coach_applies_an_agreed_change_the_same_way(rt) -> None:
    """The primary needs approval_id for its own changes; with the setting on, an agreed
    change applies like an advisory app's, and with it off it is a proposal."""
    primary = "oa-primary"
    roles.set_role(rt.engine, primary, roles.PRIMARY)
    session = _plan(rt)
    held = _data(_move(rt, session, client=primary, athlete_confirmed=True, confirmation=YES))
    assert held["status"] == "waiting" and held["held_because"] == ["setting_off"]
    chat_approval.set_enabled(rt.engine, primary, True)
    done = _data(_move(rt, session, client=primary, athlete_confirmed=True, confirmation=YES))
    assert done["status"] == "applied"
    assert _day_of(rt, session) == _today(rt) + timedelta(days=3)
    chat_approval.undo(rt, done["change_id"])
    assert _day_of(rt, session) == _today(rt) + timedelta(days=1)


def test_with_the_setting_on_but_without_confirmation_it_is_a_proposal(rt) -> None:
    session = _plan(rt)
    chat_approval.set_enabled(rt.engine, ADVISOR, True)
    held = _data(_move(rt, session))
    assert held["status"] == "waiting"
    assert _day_of(rt, session) == _today(rt) + timedelta(days=1)
    # athlete_confirmed without his words is refused: nothing stored, nothing changed.
    refused = _move(rt, session, athlete_confirmed=True)
    assert refused.is_error and "confirmation" in refused.content[0].text
    too_long = _move(rt, session, athlete_confirmed=True, confirmation="ja " * 100)
    assert too_long.is_error and "200" in too_long.content[0].text
    # Words that do not read as a yes stay a proposal.
    unsure = _data(_move(rt, session, athlete_confirmed=True, confirmation="Nee, liever niet"))
    assert unsure["status"] == "waiting" and unsure["held_because"] == ["not_yes"]


def test_a_replay_applies_once_and_a_reused_key_for_another_change_is_refused(rt) -> None:
    session = _plan(rt)
    chat_approval.set_enabled(rt.engine, ADVISOR, True)
    first = _data(
        _move(rt, session, athlete_confirmed=True, confirmation=YES, idempotency_key="chat-1")
    )
    count = _versions(rt)
    again = _data(
        _move(rt, session, athlete_confirmed=True, confirmation=YES, idempotency_key="chat-1")
    )
    assert again["status"] == "applied" and again["replay"] is True
    assert again["change_id"] == first["change_id"]
    assert _versions(rt) == count
    # Also after the athlete switched the setting off: still that one change, no proposal.
    chat_approval.set_enabled(rt.engine, ADVISOR, False)
    late = _data(
        _move(rt, session, athlete_confirmed=True, confirmation=YES, idempotency_key="chat-1")
    )
    assert late["status"] == "applied" and late["replay"] is True
    chat_approval.set_enabled(rt.engine, ADVISOR, True)
    other = _move(
        rt, session, days=4, athlete_confirmed=True, confirmation=YES, idempotency_key="chat-1"
    )
    assert other.is_error and "already used for another change" in other.content[0].text
    assert _day_of(rt, session) == _today(rt) + timedelta(days=3)
    # Without a key the same call the same day applies once too.
    plain = _data(_move(rt, session, days=5, athlete_confirmed=True, confirmation=YES))
    count = _versions(rt)
    repeat = _data(_move(rt, session, days=5, athlete_confirmed=True, confirmation=YES))
    assert repeat["replay"] is True and repeat["change_id"] == plain["change_id"]
    assert _versions(rt) == count
    with rt.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(plan_chat_change)).scalar_one() == 2


def test_an_unsafe_or_large_change_stays_a_proposal_with_the_reason(rt, monkeypatch) -> None:
    session = _plan(rt)
    chat_approval.set_enabled(rt.engine, ADVISOR, True)
    monkeypatch.setattr(
        daily_coach, "current_safety", lambda rt_, day: {"level": "refuse", "rules": ["sick"]}
    )
    held = _data(_move(rt, session, athlete_confirmed=True, confirmation=YES))
    assert held["status"] == "waiting" and held["held_because"] == ["refuse"]
    assert "rest or very easy" in held["note"]
    # A skip lowers the load: it applies on such a day too.
    skipped = _data(
        _call(
            rt,
            "vibesynergy_plan_session_skip",
            reason="Ziek",
            session_id=session,
            athlete_confirmed=True,
            confirmation="ja",
        )
    )
    assert skipped["status"] == "applied"
    monkeypatch.setattr(daily_coach, "current_safety", lambda rt_, day: {"level": "ok"})
    # A week's season layer and a day beyond the plan horizon are season planning.
    week = _data(
        _call(
            rt,
            "vibesynergy_plan_week_set",
            reason="Herstelweek",
            week=1,
            kind="recovery",
            athlete_confirmed=True,
            confirmation="ja",
        )
    )
    assert week["status"] == "waiting" and "season" in week["held_because"]
    far = _data(
        _call(
            rt,
            "vibesynergy_plan_session_set",
            reason="Extra rit",
            date=(_today(rt) + timedelta(days=60)).isoformat(),
            name="Duurrit Z2 60'",
            sport="Ride",
            description=RIDE,
            athlete_confirmed=True,
            confirmation="ja",
        )
    )
    assert far["status"] == "waiting" and "beyond_horizon" in far["held_because"]
    # A higher weekly target waits; a lower one applies.
    plan_model.set_target(
        rt.engine, week=1, sport="run", time_s=10800, reason="plan", author="athlete"
    )
    up = _data(
        _call(
            rt,
            "vibesynergy_plan_target_set",
            reason="Meer",
            week=1,
            sport="run",
            time_s=14400,
            athlete_confirmed=True,
            confirmation="ja",
        )
    )
    assert up["status"] == "waiting" and up["held_because"] == ["target_up"]
    down = _data(
        _call(
            rt,
            "vibesynergy_plan_target_set",
            reason="Minder",
            week=1,
            sport="run",
            time_s=9000,
            athlete_confirmed=True,
            confirmation="ja, prima",
        )
    )
    assert down["status"] == "applied"
    with rt.engine.connect() as conn:
        assert conn.execute(select(plan_target.c.time_s)).scalar_one() == 9000
    # Undo is refused once the target changed again; else it puts the old one back.
    plan_model.set_target(
        rt.engine, week=1, sport="run", time_s=9500, reason="hand edit", author="athlete"
    )
    with pytest.raises(ValueError, match="changed again"):
        chat_approval.undo(rt, down["change_id"])
    plan_model.set_target(
        rt.engine, week=1, sport="run", time_s=9900, reason="plan", author="athlete"
    )
    down = _data(
        _call(
            rt,
            "vibesynergy_plan_target_set",
            reason="Minder",
            week=1,
            sport="run",
            time_s=9000,
            athlete_confirmed=True,
            confirmation="ja, prima",
            idempotency_key="lower-2",
        )
    )
    chat_approval.undo(rt, down["change_id"])
    with pytest.raises(ValueError, match="already undone"):
        chat_approval.undo(rt, down["change_id"])
    with rt.engine.connect() as conn:
        assert conn.execute(select(plan_target.c.time_s)).scalar_one() == 9900


def test_a_hard_session_on_a_day_without_hard_training_waits(rt, monkeypatch) -> None:
    _plan(rt)
    chat_approval.set_enabled(rt.engine, ADVISOR, True)
    monkeypatch.setattr(daily_coach, "current_safety", lambda rt_, day: {"level": "flag"})
    args = {
        "reason": "Extra",
        "date": (_today(rt) + timedelta(days=2)).isoformat(),
        "sport": "Ride",
        "athlete_confirmed": True,
        "confirmation": "ja",
    }
    hard = _data(
        _call(
            rt,
            "vibesynergy_plan_session_set",
            name="Drempel intervallen",
            description="Main set 3x\n- 10m 95-100%\n- 5m 55%",
            **args,
        )
    )
    assert hard["held_because"] == ["flag"]
    easy = _data(
        _call(
            rt,
            "vibesynergy_plan_session_set",
            name="Herstelrit Z1 45'",
            description="Main set\n- 45m 50-60%",
            **args,
        )
    )
    assert easy["status"] == "applied"
    # Undo of a new session takes it out again.
    undone = chat_approval.undo(rt, easy["change_id"])
    assert undone["status"] == "undone"
    with rt.engine.connect() as conn:
        status = conn.execute(
            select(plan_session.c.status).where(plan_session.c.id == easy["session_id"])
        ).scalar_one()
    assert status == plan_model.SKIPPED


def test_other_tools_ignore_athlete_confirmed(rt) -> None:
    """Races, settings, thresholds, a whole revision: never applied from a chat."""
    session = _plan(rt)
    chat_approval.set_enabled(rt.engine, ADVISOR, True)
    assert chat_approval.blockers(
        rt,
        "vibesynergy_race_add",
        {"name": "Testloop", "date": "2027-04-01"},
        confirmation="ja",
        today=_today(rt),
        horizon=(_today(rt), _today(rt) + timedelta(days=13)),
    ) == ["tool"]
    for tool in ("vibesynergy_plan_settings_set", "vibesynergy_plan_revision_revert"):
        assert tool not in chat_approval.CHAT_TOOLS
    # A race tool has no such parameter: the call is refused as it stands, nothing stored.
    race = _call(
        rt,
        "vibesynergy_race_add",
        reason="De atleet wil deze loop doen",
        name="Testloop",
        date=(_today(rt) + timedelta(days=90)).isoformat(),
        distance_km=10,
        athlete_confirmed=True,
        confirmation="ja",
    )
    assert race.is_error
    # Undoing a whole revision takes the parameter and still waits for the athlete.
    with pytest.raises(Exception):  # noqa: B017 - the revision does not exist
        _data(
            _call(
                rt,
                "vibesynergy_plan_revision_revert",
                reason="Terug",
                revision_id=999,
                athlete_confirmed=True,
                confirmation="ja",
            )
        )
    # The athlete's own agent writes directly; athlete_confirmed changes nothing for it.
    own = _data(
        _move(rt, session, client=OWN_AGENT, scopes=FULL, athlete_confirmed=True, confirmation="ja")
    )
    assert "status" not in own or own["status"] != "waiting"
    with rt.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(plan_chat_change)).scalar_one() == 0


def test_only_the_athlete_switches_the_setting_and_it_is_audited(runtime) -> None:
    from vibesynergy.api.oauth import create_personal_access_token

    create_personal_access_token(runtime.engine, "Chat app", scopes=["read", "plan.propose"])
    # No MCP tool can switch it.
    server = build_server(runtime)

    async def names():
        async with Client(server) as session:
            return [t.name for t in (await session.list_tools()).tools]

    assert not [n for n in anyio.run(names) if "chat" in n and "apply" in n]
    # A share link never reaches it, even with write access.
    link = Share("x", "Alles", ("all",), True)
    assert not link.allows("POST", "/mcp/chat_apply")
    assert not link.allows("POST", "/plan_chat_changes/1/undo")
    settings = replace(runtime.settings, server={"public_url": HOST})
    portal_rt = Runtime.open(settings)
    try:
        client = TestClient(create_portal_app(portal_rt), base_url=HOST)
        token = client.get("/api/mcp_clients").json()["data"]["tokens"][0]
        assert token["chat_apply"] is False  # off by default
        saved = client.post(
            "/api/mcp/chat_apply",
            json={"client_id": f"pat:{token['id']}", "on": True},
            headers=WRITE,
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["data"]["tokens"][0]["chat_apply"] is True
        unknown = client.post(
            "/api/mcp/chat_apply", json={"client_id": "oa-nobody", "on": True}, headers=WRITE
        )
        assert unknown.status_code == 400
        no_header = client.post(
            "/api/mcp/chat_apply", json={"client_id": f"pat:{token['id']}", "on": False}
        )
        assert no_header.status_code in (400, 403)
    finally:
        portal_rt.close()
    with runtime.engine.connect() as conn:
        rows = conn.execute(
            select(audit_log.c.detail, audit_log.c.client_id).where(
                audit_log.c.action == "coach.chat_apply.set"
            )
        ).all()
    assert [(r.client_id, r.detail["chat_apply"], r.detail["before"]) for r in rows] == [
        (f"pat:{token['id']}", True, False)
    ]
