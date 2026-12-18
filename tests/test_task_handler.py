"""Who handles a task (#643): the built-in AI coach, the athlete's own AI agent or both.
Saved per task in the runner settings; the agent choices need an MCP connection; a task the
agent handles is not run by the API coach but is still recorded as ``coach.due``; the main
chat accepts messages for the agent. All data is synthetic."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_coach_runner import DAY, FakeModel, enable, local

from vibesynergy.coach_runner import handler, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import agent_events
from vibesynergy.query import chat as chat_q
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import agent_event, mcp_pat, oauth_client

TAILNET = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{TAILNET}:8447"}


def refusing_model() -> FakeModel:
    """A model that refuses the key, so a run that goes on never leaves the test (no network,
    no credentials)."""
    return FakeModel(ModelError("the API key was refused (401)", retry=False))


def connect(rt, scopes=("read", "coach.write"), *, name="agent", revoked=False) -> None:
    """One MCP connection was made (a personal access token), by default one that may write
    as a coach."""
    with rt.engine.begin() as conn:
        conn.execute(
            mcp_pat.insert().values(
                id=f"t-{name}",
                name=name,
                token_hash=f"{name:0>64}"[:64],
                token_prefix="vs_x",
                created_at=utc_now(),
                expires_at=utc_now(),
                revoked_at=utc_now() if revoked else None,
                scopes=None if scopes is None else list(scopes),
            )
        )


def approve_app(rt, client_id, granted, *, approved=True) -> None:
    """An app registered over OAuth; approved with ``granted`` unless ``approved`` is false."""
    with rt.engine.begin() as conn:
        conn.execute(
            oauth_client.insert().values(
                client_id=client_id,
                info={"client_id": client_id, "client_name": "App"},
                created_at=utc_now(),
                approved_at=utc_now() if approved else None,
                granted_scopes=granted,
            )
        )


def set_handler(rt, task, value):
    return runner_settings.save(rt, {"tasks": {task: {"handler": value}}})


def due(rt, task=None):
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(agent_event.c.data).where(agent_event.c.type == agent_events.COACH_DUE)
        ).all()
    return [d for (d,) in rows if task is None or d["task"] == task]


def test_every_install_keeps_the_built_in_coach(runtime):
    cfg = runner_settings.load(runtime)
    assert {handler.of(cfg, task) for task in handler.CHOOSABLE} == {"builtin"}
    assert all("handler" not in spec for spec in cfg.tasks.values())
    assert handler.of(cfg, "advice_gate") == "builtin"  # not a task an agent does


def test_the_agent_choices_need_an_mcp_connection(runtime):
    with pytest.raises(runner_settings.RunnerSettingsError, match="Connect your own AI agent"):
        set_handler(runtime, "morning", "mcp")
    with pytest.raises(runner_settings.RunnerSettingsError):
        set_handler(runtime, "morning", "both")
    assert not handler.mcp_connected(runtime)
    view = runner_q.overview(runtime)["handler"]
    assert view["connected"] is False and view["reason"] == handler.NOT_CONNECTED
    connect(runtime)
    set_handler(runtime, "morning", "mcp")
    cfg = runner_settings.load(runtime)
    assert handler.of(cfg, "morning") == "mcp" and handler.of(cfg, "evening") == "builtin"
    assert runner_q.overview(runtime)["handler"]["tasks"]["morning"] == "mcp"
    assert runner_q.overview(runtime)["tasks"]["morning"]["handler"] == "mcp"


def test_a_connection_that_only_reads_does_not_open_the_agent_choices(runtime):
    connect(runtime, ("read", "diary.write"), name="reader")
    approve_app(runtime, "app-read", ["read", "plan.propose"])
    approve_app(runtime, "app-new", ["read", "coach.write"], approved=False)  # never approved
    assert not handler.mcp_connected(runtime)
    assert runner_q.overview(runtime)["handler"]["connected"] is False
    with pytest.raises(runner_settings.RunnerSettingsError, match="permission to write"):
        set_handler(runtime, "morning", "mcp")


@pytest.mark.parametrize("scopes", [("read", "coach.write"), ("vibesynergy",), None])
def test_a_token_that_may_write_as_a_coach_opens_them_even_after_it_was_revoked(runtime, scopes):
    # (the retired single scope and a token saved without scopes stand for the default set)
    connect(runtime, scopes, revoked=True)
    assert handler.mcp_connected(runtime)
    assert runner_q.overview(runtime)["handler"] == {
        "tasks": dict.fromkeys(handler.CHOOSABLE, "builtin"),
        "connected": True,
        "reason": None,
    }
    set_handler(runtime, "morning", "both")


def test_an_approved_app_that_may_write_as_a_coach_opens_them(runtime):
    approve_app(runtime, "app-coach", ["read", "coach.write"])
    assert handler.mcp_connected(runtime)
    set_handler(runtime, "evening", "mcp")


def test_the_dashboards_update_advice_is_the_athletes_own_run(runtime):
    enable(runtime)
    connect(runtime)
    set_handler(runtime, "morning", "mcp")
    # "Update advice" (trigger manual) goes on to the run itself; a signal's run does not.
    assert (
        runner.run(
            runtime, "morning", "refresh-1", DAY, trigger="manual", client=refusing_model()
        ).status
        != "skipped"
    )
    assert runner.run(runtime, "morning", "signal-1", DAY, trigger="signal").status == "skipped"


def test_back_to_the_built_in_coach_is_always_allowed_and_stores_nothing(runtime):
    connect(runtime)
    set_handler(runtime, "evening", "both")
    set_handler(runtime, "evening", "builtin")
    assert "handler" not in runner_settings.load(runtime).tasks["evening"]


def test_an_unknown_handler_or_task_is_refused(runtime):
    connect(runtime)
    for task, value in (("morning", "robot"), ("advice_gate", "mcp"), ("plan_chat", "both")):
        with pytest.raises(runner_settings.RunnerSettingsError):
            set_handler(runtime, task, value)


def test_a_saved_model_choice_keeps_the_handler(runtime):
    connect(runtime)
    set_handler(runtime, "insight", "both")
    runner_settings.save(runtime, {"tasks": {"insight": {"on": True}}})
    assert handler.of(runner_settings.load(runtime), "insight") == "both"


def test_the_api_coach_does_not_queue_or_run_a_task_the_agent_handles(runtime):
    enable(runtime)
    connect(runtime)
    runner_settings.save(runtime, {"schedule": {"monthly": {"on": False}}})
    assert [r["job"] for r in schedule.due_runs(runtime, local(7, 0))] == ["morning"]
    set_handler(runtime, "morning", "mcp")
    assert schedule.due_runs(runtime, local(7, 0)) == []
    skipped = runner.run(runtime, "morning", DAY.isoformat(), DAY, trigger="schedule")
    assert skipped.status == "skipped" and skipped.cost_usd == 0
    assert runner.get_run(runtime, "morning", DAY.isoformat()) is None
    # ... but the trigger is in the inbox, whoever handles the task
    agent_events.run(runtime, now=local(7, 30))
    assert len(due(runtime, "morning")) == 1


def test_both_keeps_the_api_run(runtime):
    enable(runtime)
    connect(runtime)
    runner_settings.save(runtime, {"schedule": {"monthly": {"on": False}}})
    set_handler(runtime, "morning", "both")
    assert [r["job"] for r in schedule.due_runs(runtime, local(7, 0))] == ["morning"]


def test_a_run_the_athlete_asks_for_is_not_skipped(runtime):
    enable(runtime)
    connect(runtime)
    set_handler(runtime, "morning", "mcp")
    # Test now goes on to the run itself (the scripted model refuses), not "skipped by handler"
    result = runner.run(runtime, "morning", "t1", DAY, trigger="test", client=refusing_model())
    assert result.status != "skipped"


def test_a_task_for_the_agent_needs_no_model(runtime):
    enable(runtime)
    connect(runtime)
    assert "reply" in runner_q.overview(runtime)["unchosen"]  # a new task starts without one
    set_handler(runtime, "reply", "both")
    assert "reply" in runner_q.overview(runtime)["unchosen"]
    set_handler(runtime, "reply", "mcp")
    assert "reply" not in runner_q.overview(runtime)["unchosen"]


def test_the_harness_lists_who_handles_each_task(runtime):
    connect(runtime)
    set_handler(runtime, "kb", "mcp")
    tasks = {t["id"]: t for t in runner_q.harness_tasks(runtime)}
    assert tasks["kb"]["handler"] == "mcp" and tasks["morning"]["handler"] == "builtin"
    assert tasks["chat_summary"]["handler"] == "builtin"
    assert "handler" not in tasks["plan_chat"] and "handler" not in tasks["advice_gate"]


# --- the chat ---------------------------------------------------------------------------------


@pytest.fixture
def client(runtime):
    settings = replace(runtime.settings, server={"public_url": f"https://{TAILNET}"})
    rt = Runtime.open(settings)
    yield rt, TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")
    rt.close()


def test_the_chat_is_closed_without_a_coach_or_an_agent(client):
    _rt, http = client
    opened = http.get("/api/chat").json()["data"]
    assert opened["state"] == "off" and opened["agent"] is False
    assert http.post("/api/chat/messages", json={"text": "Hallo"}, headers=WRITE).status_code == 409


def test_the_agent_answers_the_chat_without_the_api_coach(client):
    rt, http = client
    connect(rt)
    set_handler(rt, "chat", "mcp")
    opened = http.get("/api/chat").json()["data"]
    assert opened["state"] is None and opened["agent"] is True
    sent = http.post(
        "/api/chat/messages", json={"text": "Hoe gaat het?", "page": {"hash": "#/"}}, headers=WRITE
    )
    assert sent.status_code == 200
    body = sent.json()["data"]
    assert body["answer"] is None and body["agent"] is True
    message = body["message"]
    assert message["role"] == "user" and message["text"] == "Hoe gaat het?"
    # one coach.due, ids only
    found = due(rt, "chat")
    assert len(found) == 1
    assert found[0]["idempotency_key"] == chat_q.reply_key(message["id"])
    assert found[0]["reason"] == "chat_unanswered"
    assert found[0]["context"] == {
        "session_id": message["session_id"],
        "message_id": message["id"],
        "seq": message["seq"],
    }
    assert "Hoe gaat het?" not in str(found[0])
    # a second message is its own due; no answer row was made for either
    again = http.post("/api/chat/messages", json={"text": "En nu?"}, headers=WRITE).json()["data"]
    assert len(due(rt, "chat")) == 2 and again["answer"] is None
    page = http.get("/api/chat").json()["data"]
    assert [m["role"] for m in page["messages"]] == ["user", "user"]
    # the agent answers with the existing tool's store function
    reply = chat_q.agent_reply(
        rt.engine,
        message["id"],
        "Rustig aan.",
        key=chat_q.reply_key(message["id"]),
        author="agent",
        day=DAY,
    )
    assert reply["message"]["role"] == "assistant" and reply["message"]["text"] == "Rustig aan."
    # the extra conversations stay with the built-in coach
    extra = http.post("/api/chat/sessions", json={}, headers=WRITE).json()["data"]["session"]["id"]
    refused = http.post(
        "/api/chat/messages", json={"text": "Hallo", "session_id": extra}, headers=WRITE
    )
    assert refused.status_code == 409 and refused.json()["code"] == "off"


def test_both_answers_with_the_agent_only_while_the_api_coach_cannot(client):
    rt, http = client
    connect(rt)
    set_handler(rt, "chat", "both")
    assert http.get("/api/chat").json()["data"]["agent"] is True  # no API coach set up
    sent = http.post("/api/chat/messages", json={"text": "Hallo"}, headers=WRITE).json()["data"]
    assert sent["answer"] is None and len(due(rt, "chat")) == 1


def test_a_switched_off_chat_is_not_answered_by_the_agent(client):
    rt, http = client
    connect(rt)
    set_handler(rt, "chat", "mcp")
    runner_settings.save(rt, {"tasks": {"chat": {"on": False}}})
    opened = http.get("/api/chat").json()["data"]
    assert opened["agent"] is False and opened["state"] == "off"


def test_the_built_in_summary_is_left_to_the_agent(runtime):
    from vibesynergy.coach_runner import chat

    connect(runtime)
    set_handler(runtime, "chat_summary", "mcp")
    # Returns before it reads any session: the agent writes the summary (`coach.due`)
    assert chat.summarize(runtime, 1, runner_settings.load(runtime)) is False
