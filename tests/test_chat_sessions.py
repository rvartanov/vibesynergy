"""Extra chat sessions (#382 step 3c) and the chat's own tasks (#421).

Extra sessions: started with a title or named by their first message, set aside and brought
back (never deleted), a turn in one as in the main session, what each knows of the other,
the portal API and the MCP read tool. A model per task: the upgrade of settings saved with
model levels changes nothing that runs, a chat turn runs on "Chat", a plan the athlete
started on "Plan in the chat", the AI coach moving to the plan model, the task in the run,
and the rolling summary on "Chat summary".

The model is a scripted fake; nothing leaves the test. Every date is fixed.
"""

from __future__ import annotations

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import select
from test_chat import (
    DAY,
    NOW,
    TAILNET,
    WRITE,
    FakeModel,
    enable,
    said,
    tool_use,
)

from vibesynergy.coach_runner import chat, functions, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.mcp import server as mcp_server
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import coach_run

LIGHT = "claude-test-light-1"
MEDIUM = "claude-test-medium-1"
HEAVY = "claude-test-heavy-1"


@pytest.fixture
def rt(runtime, monkeypatch):
    from dataclasses import replace

    settings = replace(runtime.settings, server={"public_url": f"https://{TAILNET}"})
    rt = Runtime.open(settings)
    monkeypatch.setattr(chat, "utc_now", lambda: NOW)
    monkeypatch.setattr(chat_q, "utc_now", lambda: NOW)
    monkeypatch.setattr(runner, "utc_now", lambda: NOW)
    monkeypatch.setattr(mcp_server, "today_in", lambda zone: DAY)
    yield rt
    chat._LANES.clear()
    rt.close()


def chat_tasks(rt):
    """The chat's three tasks on three made-up model names."""
    runner_settings.save(
        rt,
        {
            "tasks": {
                "chat_summary": {"provider": "anthropic", "model": LIGHT},
                "chat": {"provider": "anthropic", "model": MEDIUM},
                "plan_chat": {"provider": "anthropic", "model": HEAVY},
            }
        },
    )


def portal(rt):
    return TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")


# --- a model per task: settings --------------------------------------------------------------


def _ran_on_before(doc: dict, task: str, models: dict) -> tuple[str, str, str]:
    """What a task ran on before the levels, as the settings of #355 resolved it: its saved
    provider and model or the kind's model, its saved reasoning or the task's default."""
    mine = (doc.get("tasks") or {}).get(task) or {}
    provider = mine.get("provider") if mine.get("provider") in runner_settings.PROVIDERS else None
    reasoning = mine.get("reasoning") or runner_settings.DEFAULT_REASONING.get(task, "high")
    return (
        provider or "anthropic",
        mine.get("model") or models["insight" if task == "insight" else "coach"],
        reasoning,
    )


def _runs_on(cfg, task: str) -> tuple[str, str, str]:
    found = runner_settings.choice(cfg, task)
    return (found["provider"], found["model"], found["reasoning"])


OLD_TASKS = [
    t
    for t in runner_settings.TASKS
    if t not in runner_settings.CHAT_TASKS and t not in runner_settings.NEW_TASKS
]
UPGRADE_DOCS = {
    "empty": {},
    "blank reasoning": {
        "tasks": {
            task: {"provider": "anthropic", "model": "claude-sonnet-5", "reasoning": ""}
            for task in OLD_TASKS
        }
    },
    "missing tasks": {
        "tasks": {
            "weekly": {"provider": "openai", "model": "gpt-5", "reasoning": "low"},
            "chat": {"provider": "anthropic", "model": "claude-sonnet-5", "reasoning": "high"},
        }
    },
    "fully set": {
        "models": {"insight": "claude-haiku-4-5"},
        "tasks": {
            task: {
                "provider": "anthropic",
                "model": "claude-opus-4-7" if i % 2 else "claude-sonnet-5",
                "reasoning": ("low", "medium", "high", "max")[i % 4],
            }
            for i, task in enumerate(OLD_TASKS)
        },
    },
}


@pytest.mark.parametrize("name", UPGRADE_DOCS)
def test_an_upgrade_changes_nothing_any_task_runs_on(rt, name):
    """Every task runs on exactly the provider, model and thinking level it ran on before,
    the old defaults included; "Plan in the chat" on what the plan revision ran on and "Chat
    summary" on what the insight ran on (the heavy and light levels' seeds); also once the
    upgrade is stored."""
    doc = UPGRADE_DOCS[name]
    models = runner_settings._models(doc.get("models"))
    expected = {task: _ran_on_before(doc, task, models) for task in OLD_TASKS}
    expected["plan_chat"] = expected["replan"]
    expected["chat_summary"] = expected["insight"]
    # Tasks added later start without a model: an upgrade never picks one for them.
    expected.update(
        {
            task: ("", "", runner_settings.DEFAULT_REASONING.get(task, "off"))
            for task in runner_settings.NEW_TASKS
        }
    )
    if doc:
        runner_settings.store(rt).set(runner_settings.SETTINGS_DOC, doc)
    cfg = runner_settings.load(rt)
    assert {task: _runs_on(cfg, task) for task in runner_settings.TASKS} == expected
    runner_settings.save(rt, {"tasks": {}})
    stored = runner_settings.store(rt).get(runner_settings.SETTINGS_DOC)
    assert "levels" not in stored and stored["tasks_version"] == runner_settings.TASKS_VERSION
    cfg = runner_settings.load(rt)
    assert {task: _runs_on(cfg, task) for task in runner_settings.TASKS} == expected


def test_a_level_saved_as_standard_reads_as_medium_once(rt):
    runner_settings.store(rt).set(
        runner_settings.SETTINGS_DOC,
        {
            "levels": {"standard": {"provider": "anthropic", "model": MEDIUM, "reasoning": ""}},
            "tasks": {"morning": {"level": "standard"}},
        },
    )
    cfg = runner_settings.load(rt)
    assert runner.model_for(cfg, "morning") == MEDIUM
    assert "standard" not in str(runner_settings.store(rt).get(runner_settings.SETTINGS_DOC))


def test_a_task_runs_on_its_own_choice(rt):
    chat_tasks(rt)
    runner_settings.save(rt, {"tasks": {"weekly": {"provider": "openai", "model": "gpt-5"}}})
    cfg = runner_settings.load(rt)
    assert runner.provider_for(cfg, "weekly") == "openai"
    assert runner.model_for(cfg, "weekly") == "gpt-5"
    assert runner.model_for(cfg, "plan_chat") == HEAVY
    # The task's own default thinking level, unless one is chosen.
    assert runner_settings.reasoning_choice(cfg, "chat_summary") == "low"
    assert runner_settings.reasoning_choice(cfg, "plan_chat") == "high"
    for bad in (
        {"tasks": {"weekly": {"level": "heavy"}}},
        {"levels": {"heavy": {"model": HEAVY}}},
        {"tasks": {"weekly": {"model": "two words"}}},
    ):
        with pytest.raises(runner_settings.RunnerSettingsError):
            runner_settings.save(rt, bad)


def test_the_settings_page_and_the_harness_show_the_chat_tasks(rt):
    chat_tasks(rt)
    page = runner_q.overview(rt)
    assert "levels" not in page and "level_names" not in page
    assert page["chat_tasks"] == list(runner_settings.LINE_TASKS)
    assert page["tasks"]["plan_chat"]["model"] == HEAVY
    tasks = {t["id"]: t for t in runner_q.harness_tasks(rt)}
    assert tasks["plan_chat"]["model"] == HEAVY and tasks["chat_summary"]["model"] == LIGHT
    reply = portal(rt).post(
        "/api/coach-runner/settings",
        json={"tasks": {"chat_summary": {"provider": "anthropic", "model": "claude-test-light-2"}}},
        headers=WRITE,
    )
    assert reply.status_code == 200
    assert reply.json()["data"]["tasks"]["chat_summary"]["model"] == "claude-test-light-2"
    refused = portal(rt).post(
        "/api/coach-runner/settings", json={"levels": {"light": {"model": LIGHT}}}, headers=WRITE
    )
    assert refused.status_code != 200


# --- a model per task: the chat ----------------------------------------------------------------


def test_a_chat_turn_runs_on_the_chat_task(rt):
    enable(rt)
    chat_tasks(rt)
    model = FakeModel(said("Rustig aan."))
    _, answer = chat.send(rt, "Hoe ging het?", client=model, background=False)
    assert model.requests[0]["model"] == MEDIUM
    stored = chat_q.get_message(rt.engine, answer["id"])
    assert "level" not in chat_q.message_view(stored)
    with rt.engine.connect() as conn:
        run = conn.execute(select(coach_run).where(coach_run.c.id == stored["run_id"])).one()
    assert run.harness["task"] == "chat" and run.model == MEDIUM
    # Offered: the tool to move to the plan model; nothing the model reads names a model or
    # a provider.
    tools = {t["name"]: t for t in model.requests[0]["tools"]}
    assert chat.PLAN_TOOL in tools
    text = str(tools[chat.PLAN_TOOL]) + str(model.requests[0]["system"])
    assert MEDIUM not in text and HEAVY not in text


NO_THINKING = {"kind": "none", "values": []}
THINKING = {"kind": "effort", "values": ["low", "medium", "high"], "adaptive": True}


def test_the_ai_coach_moves_to_the_plan_model_for_the_rest_of_the_turn(rt, monkeypatch):
    """One provider, no thinking on either model: the switch happens within the turn."""
    monkeypatch.setattr(chat.catalog, "reasoning", lambda rt, provider, model: NO_THINKING)
    enable(rt)
    chat_tasks(rt)
    model = FakeModel(
        tool_use(chat.PLAN_TOOL, {"reason": "lastige afweging"}),
        said("Na rijp beraad: zo doen."),
    )
    _, answer = chat.send(rt, "Weeg dit voor me af", client=model, background=False)
    assert [r["model"] for r in model.requests] == [MEDIUM, HEAVY]
    # Once on the plan model, the tool is not offered again.
    assert chat.PLAN_TOOL not in {t["name"] for t in model.requests[1]["tools"]}
    stored = chat_q.get_message(rt.engine, answer["id"])
    assert stored["status"] == chat_q.DONE
    with rt.engine.connect() as conn:
        run = conn.execute(select(coach_run).where(coach_run.c.id == stored["run_id"])).one()
    assert run.harness["task"] == "plan_chat" and run.harness["raised"] is True
    assert run.model == HEAVY
    # Both models are on the row; the cost report splits it over the two.
    parts = run.harness["segments"]
    assert [(p["task"], p["model"], p["turns"]) for p in parts] == [
        ("chat", MEDIUM, 1),
        ("plan_chat", HEAVY, 1),
    ]
    assert round(sum(p["cost_usd"] for p in parts), 6) == round(run.cost_usd, 6)
    from datetime import timedelta

    from vibesynergy.coach_runner import caching

    report = caching.report(rt, NOW - timedelta(days=1), NOW + timedelta(days=1))
    rows = {r["model"]: r for r in report["jobs"] if r["job"] == "chat"}
    assert set(rows) == {MEDIUM, HEAVY}
    assert rows[MEDIUM]["cost_usd"] + rows[HEAVY]["cost_usd"] == pytest.approx(
        round(run.cost_usd, 4), abs=1e-4
    )


def test_a_helper_of_another_provider_finishes_the_same_answer(rt, monkeypatch):
    """The chat on one provider without thinking, the helper on another with it: the helper
    gets a request of its own in the same turn, with what was looked up in plain words, and the
    next turn is back on the chat's model."""
    enable(rt)
    runner_settings.set_api_key(rt, "sk-SYNTHETIC-openai-test-key", provider="openai")
    runner_settings.save(
        rt,
        {
            "tasks": {
                "chat_summary": {"provider": "anthropic", "model": LIGHT},
                "chat": {"provider": "openai", "model": "gpt-test-medium-1"},
                "plan_chat": {"provider": "anthropic", "model": HEAVY},
            }
        },
    )
    monkeypatch.setattr(
        chat.catalog,
        "reasoning",
        lambda rt, provider, model: THINKING if model == HEAVY else NO_THINKING,
    )
    start = FakeModel(
        tool_use("vibesynergy_races", {}, 1),
        tool_use(chat.PLAN_TOOL, {"reason": "lastige afweging"}, 2, "Ik kijk even verder."),
        said("Gewoon weer."),
    )
    heavy = FakeModel(said("Afgewogen: zo doen."))
    clients = {"openai": start, "anthropic": heavy}
    monkeypatch.setattr(
        runner, "_client", lambda rt, client, provider="anthropic": clients[provider]
    )

    _, answer = chat.send(rt, "Weeg dit voor me af", background=False)
    assert [r["model"] for r in start.requests] == ["gpt-test-medium-1"] * 2
    assert [r["model"] for r in heavy.requests] == [HEAVY]
    stored = chat_q.get_message(rt.engine, answer["id"])
    assert stored["status"] == chat_q.DONE
    assert stored["text"] == "Ik kijk even verder.\n\nAfgewogen: zo doen."
    request = heavy.requests[0]
    assert "thinking" in request
    blocks = [
        b for m in request["messages"] if isinstance(m["content"], list) for b in m["content"]
    ]
    assert not [b for b in blocks if b.get("type") in ("thinking", "tool_use", "tool_result")]
    last = str(request["messages"][-1])
    assert "Weeg dit voor me af" in last and "Ik kijk even verder." in last
    assert "- vibesynergy_races {}: {" in last and chat.PLAN_TOOL not in last
    assert chat.PLAN_TOOL not in {t["name"] for t in request["tools"]}

    # The turn after that is back on the chat's model.
    chat.send(rt, "Nog iets", background=False)
    assert len(start.requests) == 3 and start.requests[2]["model"] == "gpt-test-medium-1"


def test_a_plan_function_runs_on_plan_in_the_chat(rt):
    chat_tasks(rt)
    cfg = runner_settings.load(rt)
    assert functions.PLAN.task == "plan_chat"
    assert chat.start_choice(cfg, functions.PLAN)["model"] == HEAVY
    assert chat.start_choice(cfg, None) == {
        "task": "chat",
        "provider": "anthropic",
        "model": MEDIUM,
        "reasoning": "medium",
    }


def test_the_rolling_summary_runs_on_the_chat_summary_task(rt, monkeypatch):
    enable(rt)
    chat_tasks(rt)
    monkeypatch.setattr(runner_settings, "DEFAULT_CHAT_HISTORY", 2)
    session = chat_q.main_session(rt.engine)
    for n in range(4):
        _, answer = chat_q.start_turn(rt.engine, session["id"], f"Vraag {n}")
        chat_q.finish(rt.engine, answer["id"], text=f"Antwoord {n}", status=chat_q.DONE)
    model = FakeModel(said("Goed."), said("Samengevat."))
    chat.send(rt, "Vraag 4", client=model, background=False)
    assert [r["model"] for r in model.requests] == [MEDIUM, LIGHT]
    with rt.engine.connect() as conn:
        run = conn.execute(
            select(coach_run).where(coach_run.c.run_key == f"summary-{session['id']}-8")
        ).one()
    assert run.model == LIGHT and run.harness["task"] == "chat_summary"


def test_the_summary_falls_back_to_the_chat_model(rt, monkeypatch, caplog):
    """Without a key for the summary's provider the summary runs on the chat's model, with a
    warning in the log, instead of not being written."""
    enable(rt)
    runner_settings.save(
        rt,
        {
            "tasks": {
                "chat_summary": {"provider": "xai", "model": "grok-test-light-1"},
                "chat": {"provider": "anthropic", "model": MEDIUM},
            }
        },
    )
    monkeypatch.setattr(runner_settings, "DEFAULT_CHAT_HISTORY", 2)
    monkeypatch.setattr(chat, "_WARNED", set())
    session = chat_q.main_session(rt.engine)
    for n in range(4):
        _, answer = chat_q.start_turn(rt.engine, session["id"], f"Vraag {n}")
        chat_q.finish(rt.engine, answer["id"], text=f"Antwoord {n}", status=chat_q.DONE)
    model = FakeModel(said("Goed."), said("Samengevat."))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": model)
    with caplog.at_level("WARNING", logger=chat.log.name):
        chat.send(rt, "Vraag 4", background=False)
    assert [r["model"] for r in model.requests] == [MEDIUM, MEDIUM]
    assert chat_q.get_session(rt.engine, session["id"])["summary"] == "Samengevat."
    with rt.engine.connect() as conn:
        run = conn.execute(
            select(coach_run).where(coach_run.c.run_key == f"summary-{session['id']}-8")
        ).one()
    assert run.model == MEDIUM and run.harness["task"] == "chat"
    assert "its own cannot" in caplog.text


def test_a_function_the_ai_coach_started_stays_on_the_chat_model(rt):
    enable(rt)
    chat_tasks(rt)
    session = chat_q.main_session(rt.engine)
    chat_q.set_function(rt.engine, session["id"], functions.PLAN.id)  # by the AI coach
    model = FakeModel(said("Eerst een vraag."))
    chat.send(rt, "Maak een plan", client=model, background=False)
    assert model.requests[0]["model"] == MEDIUM
    chat_q.set_function(rt.engine, session["id"], functions.PLAN.id, by=chat_q.BY_ATHLETE)
    model = FakeModel(said("Aan de slag."))
    chat.send(rt, "Maak een plan", client=model, background=False)
    assert model.requests[0]["model"] == HEAVY


def test_the_cost_report_groups_by_task_and_model(rt):
    enable(rt)
    chat_tasks(rt)
    chat.send(rt, "Vraag", client=FakeModel(said("Antwoord.")), background=False)
    from datetime import timedelta

    from vibesynergy.coach_runner import caching

    report = caching.report(rt, NOW - timedelta(days=1), NOW + timedelta(days=1))
    rows = [r for r in report["jobs"] if r["job"] == "chat"]
    assert rows and rows[0]["model"] == MEDIUM and "level" not in rows[0]


# --- extra sessions -------------------------------------------------------------------------


def test_an_extra_session_is_named_by_its_first_message(rt):
    found = chat_q.new_session(rt.engine)
    assert found["kind"] == chat_q.EXTRA and found["title"] is None
    chat_q.start_turn(rt.engine, found["id"], "Hoe bouw ik mijn zwemvolume op na de winter? " * 3)
    title = chat_q.get_session(rt.engine, found["id"])["title"]
    assert title.startswith("Hoe bouw ik mijn zwemvolume op") and title.endswith("…")
    assert len(title) <= chat_q.TITLE_CHARS
    named = chat_q.new_session(rt.engine, "  Zwemmen   in de winter ")
    assert named["title"] == "Zwemmen in de winter"
    chat_q.start_turn(rt.engine, named["id"], "Eerste vraag")
    assert chat_q.get_session(rt.engine, named["id"])["title"] == "Zwemmen in de winter"
    # The main session is never named this way.
    main = chat_q.main_session(rt.engine)
    chat_q.start_turn(rt.engine, main["id"], "Hallo")
    assert chat_q.get_session(rt.engine, main["id"])["title"] is None


def test_a_session_is_set_aside_and_brought_back_never_deleted(rt):
    one = chat_q.new_session(rt.engine, "Een")
    two = chat_q.new_session(rt.engine, "Twee")
    chat_q.set_aside(rt.engine, one["id"], True)
    assert [s["id"] for s in chat_q.sessions(rt.engine)] == [two["id"]]
    assert [s["id"] for s in chat_q.sessions(rt.engine, aside=True)] == [one["id"]]
    chat_q.set_aside(rt.engine, one["id"], False)
    assert {s["id"] for s in chat_q.sessions(rt.engine)} == {one["id"], two["id"]}
    # Not while the AI coach answers in it; never the main session.
    chat_q.start_turn(rt.engine, two["id"], "Vraag")
    with pytest.raises(chat_q.Busy):
        chat_q.set_aside(rt.engine, two["id"], True)
    with pytest.raises(LookupError):
        chat_q.set_aside(rt.engine, chat_q.main_session(rt.engine)["id"], True)


def test_a_turn_in_an_extra_session_runs_as_in_the_main_one(rt):
    enable(rt)
    extra = chat_q.new_session(rt.engine, "Zwemmen")
    model = FakeModel(said("Twee keer per week zwemmen."))
    user, answer = chat.send(
        rt, "Hoe vaak zwemmen?", client=model, session_id=extra["id"], background=False
    )
    assert user["session_id"] == extra["id"]
    stored = chat_q.get_message(rt.engine, answer["id"])
    assert stored["session_id"] == extra["id"] and stored["status"] == chat_q.DONE
    # The same fixed context and tools as the main session.
    assert {t["name"] for t in model.requests[0]["tools"]} >= {
        "vibesynergy_chat_history",
        chat.FUNCTION_START,
    }
    # Its own messages only; the main session is untouched.
    main = chat_q.main_session(rt.engine)
    assert chat_q.page(rt.engine, main["id"])["messages"] == []


def test_one_running_turn_per_session(rt):
    enable(rt)
    main = chat_q.main_session(rt.engine)
    extra = chat_q.new_session(rt.engine, "Los")
    chat._LANES[999] = chat.Lane(session_id=main["id"], message_id=999)
    with pytest.raises(chat_q.Busy):
        chat.send(rt, "Nog een", client=FakeModel(), background=False)
    # Another session is free.
    _, answer = chat.send(
        rt, "Hier wel", client=FakeModel(said("Ja.")), session_id=extra["id"], background=False
    )
    assert chat_q.get_message(rt.engine, answer["id"])["status"] == chat_q.DONE


def test_a_set_aside_or_unknown_session_takes_no_message(rt):
    enable(rt)
    extra = chat_q.new_session(rt.engine, "Weg")
    chat_q.set_aside(rt.engine, extra["id"], True)
    with pytest.raises(chat_q.ChatError) as caught:
        chat.send(rt, "Hallo", client=FakeModel(), session_id=extra["id"], background=False)
    assert caught.value.code == "set_aside"
    with pytest.raises(chat_q.ChatError) as caught:
        chat.send(rt, "Hallo", client=FakeModel(), session_id=4242, background=False)
    assert caught.value.code == "no_session"


def test_the_main_session_knows_the_extra_sessions_and_back(rt):
    enable(rt)
    extra = chat_q.new_session(rt.engine, "Zwemtechniek")
    chat_q.set_summary(rt.engine, extra["id"], "We spraken over de ademhaling bij crawl.", 4)
    aside = chat_q.new_session(rt.engine, "Oud gesprek")
    chat_q.set_aside(rt.engine, aside["id"], True)
    model = FakeModel(said("Ik zie het."))
    chat.send(rt, "Weet je nog?", client=model, background=False)
    last = model.requests[0]["messages"][-1]["content"]
    assert "Zwemtechniek" in last and "ademhaling bij crawl" in last
    assert "Oud gesprek" not in last  # set aside: not in the index
    assert f"gesprek {extra['id']}" in last
    # The extra session sees the main session and its summary.
    main = chat_q.main_session(rt.engine)
    chat_q.set_summary(rt.engine, main["id"], "Afspraak: maandag rust.", 2)
    model = FakeModel(said("Klopt."))
    chat.send(rt, "En hier?", client=model, session_id=extra["id"], background=False)
    last = model.requests[0]["messages"][-1]["content"]
    assert "hoofdgesprek" in last and "Afspraak: maandag rust." in last
    assert "Zwemtechniek" not in last.split("---")[0].split("hoofdgesprek", 1)[1]


def test_the_index_is_short(rt):
    for n in range(chat_q.INDEX_SIZE + 3):
        found = chat_q.new_session(rt.engine, f"Gesprek {n}")
        chat_q.set_summary(rt.engine, found["id"], "x" * 2000, 1)
    main = chat_q.main_session(rt.engine)
    index = chat_q.index(rt.engine, main)
    assert len(index) == chat_q.INDEX_SIZE
    assert all(len(item["summary"]) <= chat_q.INDEX_SUMMARY_CHARS for item in index)


# --- the portal ----------------------------------------------------------------------------


def test_the_portal_lists_starts_and_sets_aside_sessions(rt):
    enable(rt)
    client = portal(rt)
    made = client.post("/api/chat/sessions", json={"title": "Kracht"}, headers=WRITE)
    assert made.status_code == 200
    session_id = made.json()["data"]["session"]["id"]
    listed = client.get("/api/chat/sessions").json()["data"]
    assert [s["title"] for s in listed["sessions"]] == ["Kracht"]
    assert listed["sessions"][0]["messages"] == 0 and listed["aside"] == []
    # The main chat is always in the list, flagged as such, and cannot be archived.
    assert listed["main"]["kind"] == "main" and listed["main"]["messages"] == 0
    main_id = listed["main"]["id"]
    assert client.post(f"/api/chat/sessions/{main_id}/aside", headers=WRITE).status_code == 404
    assert [s["id"] for s in listed["sessions"]] == [session_id]
    opened = client.get("/api/chat", params={"session": session_id}).json()["data"]
    assert opened["session"]["id"] == session_id and opened["messages"] == []
    assert client.get("/api/chat", params={"session": 4242}).status_code == 404
    aside = client.post(f"/api/chat/sessions/{session_id}/aside", headers=WRITE)
    assert aside.json()["data"]["session"]["set_aside_at"]
    refused = client.post(
        "/api/chat/messages", json={"text": "Hallo", "session_id": session_id}, headers=WRITE
    )
    assert refused.status_code == 409 and refused.json()["code"] == "set_aside"
    listed = client.get("/api/chat/sessions").json()["data"]
    assert listed["sessions"] == [] and [s["id"] for s in listed["aside"]] == [session_id]
    client.post(f"/api/chat/sessions/{session_id}/restore", headers=WRITE)
    assert client.get("/api/chat/sessions").json()["data"]["aside"] == []
    assert client.post("/api/chat/sessions/4242/aside", headers=WRITE).status_code == 404


def test_the_portal_sends_to_an_extra_session(rt, monkeypatch):
    enable(rt)
    extra = chat_q.new_session(rt.engine)
    model = FakeModel(said("Prima."))
    original = chat.send
    monkeypatch.setattr(
        chat, "send", lambda *a, **k: original(*a, **{**k, "client": model, "background": False})
    )
    reply = portal(rt).post(
        "/api/chat/messages",
        json={"text": "Mag ik morgen fietsen?", "session_id": extra["id"]},
        headers=WRITE,
    )
    assert reply.status_code == 200
    assert reply.json()["data"]["message"]["session_id"] == extra["id"]
    assert chat_q.get_session(rt.engine, extra["id"])["title"] == "Mag ik morgen fietsen?"
    form = portal(rt).get("/api/chat/functions/plan", params={"session": extra["id"]})
    assert form.status_code == 200 and form.json()["data"]["active"] is None


# --- MCP -----------------------------------------------------------------------------------


def test_the_chat_history_reads_one_session_and_lists_them(rt):
    main = chat_q.main_session(rt.engine)
    chat_q.set_summary(rt.engine, main["id"], "Hoofd: rustweek.", 0)
    extra = chat_q.new_session(rt.engine, "Hardlopen")
    _, answer = chat_q.start_turn(rt.engine, extra["id"], "Vraag over intervallen")
    chat_q.finish(rt.engine, answer["id"], text="Antwoord", status=chat_q.DONE)

    async def go(arguments):
        tokens = set_connection("client-1", scopes=frozenset({"read"}), role="own")
        try:
            async with Client(build_server(rt)) as client:
                return await client.call_tool("vibesynergy_chat_history", arguments)
        finally:
            reset_connection(tokens)

    one = anyio.run(go, {"session_id": extra["id"]}).structured_content["data"]
    assert one["session"]["title"] == "Hardlopen"
    assert [m["text"] for m in one["messages"]] == ["Vraag over intervallen", "Antwoord"]
    assert "level" not in one["messages"][1]
    listed = anyio.run(go, {"list_sessions": True}).structured_content["data"]
    kinds = [(s["kind"], s["title"]) for s in listed["sessions"]]
    assert kinds == [("main", None), ("extra", "Hardlopen")]
    assert listed["sessions"][0]["summary"] == "Hoofd: rustweek."
    with pytest.raises(LookupError):
        chat_q.history(rt.engine, session_id=4242)


def test_a_session_is_deleted_for_good_but_never_the_main_one(rt):
    from sqlalchemy import select

    from vibesynergy.store.schema import audit_log, chat_message

    enable(rt)
    client = portal(rt)
    extra = chat_q.new_session(rt.engine, "Kniepijn")
    main = chat_q.main_session(rt.engine)
    chat_q.start_turn(rt.engine, extra["id"], "Hallo daar")
    refused = client.delete(f"/api/chat/sessions/{main['id']}", headers=WRITE)
    assert refused.status_code == 409 and refused.json()["code"] == "main"
    assert client.delete("/api/chat/sessions/4242", headers=WRITE).status_code == 404
    # A running answer holds it.
    busy = client.delete(f"/api/chat/sessions/{extra['id']}", headers=WRITE)
    assert busy.status_code == 409 and busy.json()["code"] == "busy"
    running = chat_q.running(rt.engine, extra["id"])
    chat_q.finish(rt.engine, running["id"], status="done", text="Ok")
    assert client.delete(f"/api/chat/sessions/{extra['id']}", headers=WRITE).status_code == 200
    listed = client.get("/api/chat/sessions").json()["data"]
    assert listed["sessions"] == [] and listed["aside"] == [] and listed["main"]["id"] == main["id"]
    with rt.engine.connect() as conn:
        assert not conn.execute(
            select(chat_message).where(chat_message.c.session_id == extra["id"])
        ).first()
        lines = list(
            conn.execute(
                select(audit_log).where(audit_log.c.action == "chat.session.delete")
            ).mappings()
        )
    assert len(lines) == 1 and "Hallo" not in str(lines[0]["detail"])
    assert client.get("/api/chat", params={"session": extra["id"]}).status_code == 404


def test_deleting_a_session_discards_its_open_concepts_only(rt):
    from datetime import date, timedelta

    from vibesynergy.query import plan_concepts
    from vibesynergy.store.schema import chat_message

    gone = chat_q.new_session(rt.engine, "Weg")
    kept = chat_q.new_session(rt.engine, "Blijft")
    for sid, text in ((gone["id"], "Eerste"), (kept["id"], "Tweede")):
        run = chat_q.start_turn(rt.engine, sid, text)
        chat_q.finish(rt.engine, chat_q.running(rt.engine, sid)["id"], status="done", text="Ok")
        assert run
    with rt.engine.connect() as conn:
        ids = {
            row["session_id"]: row["id"]
            for row in conn.execute(
                select(chat_message.c.id, chat_message.c.session_id).where(
                    chat_message.c.role == "user"
                )
            ).mappings()
        }
    today = date.today()
    opened = {}
    for name, sid in (("gone", gone["id"]), ("kept", kept["id"])):
        opened[name] = plan_concepts.open_concept(
            rt.engine,
            start=today + timedelta(days=1),
            end=today + timedelta(days=7),
            author="coach",
            today=today,
            request_ref=f"chat:{ids[sid]}",
        )["id"]
    chat_q.delete_session(rt.engine, gone["id"])
    assert plan_concepts.get(rt.engine, opened["gone"])["status"] == plan_concepts.DISCARDED
    assert plan_concepts.get(rt.engine, opened["kept"])["status"] == plan_concepts.OPEN
