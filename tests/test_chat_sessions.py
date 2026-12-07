"""Extra chat sessions and the three model levels (#382 step 3c).

Extra sessions: started with a title or named by their first message, set aside and brought
back (never deleted), a turn in one as in the main session, what each knows of the other,
the portal API and the MCP read tool. Model levels: the settings with their migration from
per-task models, the level a chat turn starts on, the AI coach going up to heavy, the level
in the answer and its run, and the rolling summary on the light level.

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


def levels(rt):
    """Three levels on three made-up model names."""
    runner_settings.save(
        rt,
        {
            "levels": {
                "light": {"provider": "anthropic", "model": LIGHT},
                "medium": {"provider": "anthropic", "model": MEDIUM},
                "heavy": {"provider": "anthropic", "model": HEAVY},
            }
        },
    )


def portal(rt):
    return TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")


# --- model levels: settings ----------------------------------------------------------------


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


UPGRADE_DOCS = {
    "empty": {},
    "blank reasoning": {
        "tasks": {
            task: {"provider": "anthropic", "model": "claude-sonnet-5", "reasoning": ""}
            for task in runner_settings.TASKS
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
            for i, task in enumerate(runner_settings.TASKS)
        },
    },
}


@pytest.mark.parametrize("name", UPGRADE_DOCS)
def test_an_upgrade_changes_nothing_any_task_runs_on(rt, name):
    """Every task runs on exactly the provider, model and reasoning level it ran on before
    the levels, the old defaults included; also once the migration is stored."""
    doc = UPGRADE_DOCS[name]
    if doc:
        runner_settings.store(rt).set(runner_settings.SETTINGS_DOC, doc)
    models = runner_settings.load(rt).models
    expected = {task: _ran_on_before(doc, task, models) for task in runner_settings.TASKS}
    cfg = runner_settings.load(rt)
    assert {task: _runs_on(cfg, task) for task in runner_settings.TASKS} == expected
    runner_settings.save(rt, {"tasks": {}})  # stores the levels and each task's level
    stored = runner_settings.store(rt).get(runner_settings.SETTINGS_DOC)
    assert set(stored["levels"]) == {"light", "medium", "heavy"}
    cfg = runner_settings.load(rt)
    assert {task: _runs_on(cfg, task) for task in runner_settings.TASKS} == expected


def test_an_empty_install_keeps_its_old_defaults(rt):
    """Tasks whose old default differs from their level's keep their own choice."""
    cfg = runner_settings.load(rt)
    assert set(cfg.levels) == {"light", "medium", "heavy"}
    assert cfg.tasks["insight"]["level"] == "light"
    assert cfg.tasks["replan"]["level"] == "heavy"
    assert cfg.tasks["block"]["level"] == "heavy"
    assert cfg.tasks["morning"]["level"] == "medium"
    assert cfg.tasks["chat"]["level"] == "medium"
    # checkin ran on the coach model with medium, catch_up and weekly with high: own.
    assert cfg.tasks["checkin"]["level"] == "own"
    assert cfg.tasks["catch_up"]["level"] == "own"
    assert cfg.tasks["weekly"]["level"] == "own"
    assert runner_settings.reasoning_choice(cfg, "weekly") == "high"
    assert runner_settings.reasoning_choice(cfg, "checkin") == "medium"


def test_a_level_saved_as_standard_reads_as_medium(rt):
    runner_settings.store(rt).set(
        runner_settings.SETTINGS_DOC,
        {
            "levels": {"standard": {"provider": "anthropic", "model": MEDIUM, "reasoning": ""}},
            "tasks": {"morning": {"level": "standard"}},
        },
    )
    cfg = runner_settings.load(rt)
    assert cfg.levels["medium"]["model"] == MEDIUM
    assert cfg.tasks["morning"]["level"] == "medium"
    assert runner.model_for(cfg, "morning") == MEDIUM


def test_every_task_on_a_level_runs_on_it(rt):
    levels(rt)
    runner_settings.save(rt, {"tasks": {t: {"level": "medium"} for t in ("weekly", "checkin")}})
    cfg = runner_settings.load(rt)
    assert runner.model_for(cfg, "insight") == LIGHT
    assert runner.model_for(cfg, "weekly") == MEDIUM
    assert runner.model_for(cfg, "replan") == HEAVY
    # Each level's reasoning default, unless one is chosen.
    assert runner_settings.reasoning_choice(cfg, "insight") == "low"
    assert runner_settings.reasoning_choice(cfg, "weekly") == "medium"
    assert runner_settings.reasoning_choice(cfg, "replan") == "high"


def test_a_task_can_keep_its_own_model(rt):
    levels(rt)
    runner_settings.save(rt, {"tasks": {"weekly": {"provider": "openai", "model": "gpt-5"}}})
    cfg = runner_settings.load(rt)
    assert cfg.tasks["weekly"]["level"] == "own"
    assert runner.provider_for(cfg, "weekly") == "openai"
    assert runner.model_for(cfg, "weekly") == "gpt-5"
    # Back to a level: its own model stays stored, the level's is used.
    runner_settings.save(rt, {"tasks": {"weekly": {"level": "heavy"}}})
    cfg = runner_settings.load(rt)
    assert runner.model_for(cfg, "weekly") == HEAVY
    assert cfg.tasks["weekly"]["model"] == "gpt-5"
    with pytest.raises(runner_settings.RunnerSettingsError):
        runner_settings.save(rt, {"tasks": {"weekly": {"level": "enormous"}}})
    with pytest.raises(runner_settings.RunnerSettingsError):
        runner_settings.save(rt, {"levels": {"giant": {"model": HEAVY}}})
    with pytest.raises(runner_settings.RunnerSettingsError):
        runner_settings.save(rt, {"levels": {"heavy": {"model": "two words"}}})


def test_settings_from_before_the_levels_keep_every_choice(rt):
    """A saved document as #355 left it: a model per task, no levels."""
    coach = runner_settings.load(rt).models["coach"]
    doc = {
        "enabled": False,
        "tasks": {
            task: {"provider": "anthropic", "model": coach, "reasoning": ""}
            for task in runner_settings.TASKS
        },
    }
    doc["tasks"]["insight"] = {"provider": "anthropic", "model": LIGHT, "reasoning": ""}
    doc["tasks"]["chat"] = {"provider": "openai", "model": "gpt-5", "reasoning": "medium"}
    doc["tasks"]["replan"] = {"provider": "anthropic", "model": HEAVY, "reasoning": ""}
    doc["tasks"]["morning"] = {"provider": "anthropic", "model": coach, "reasoning": "max"}
    runner_settings.store(rt).set(runner_settings.SETTINGS_DOC, doc)

    before = runner_settings.load(rt)
    models = {task: runner.model_for(before, task) for task in runner_settings.TASKS}
    providers = {task: runner.provider_for(before, task) for task in runner_settings.TASKS}
    # Each level starts from its task; matching tasks point to their level.
    assert before.levels["light"]["model"] == LIGHT
    assert before.levels["medium"] == {"provider": "openai", "model": "gpt-5", "reasoning": ""}
    assert before.levels["heavy"]["model"] == HEAVY
    assert before.tasks["insight"]["level"] == "light"
    assert before.tasks["chat"]["level"] == "medium"
    assert before.tasks["replan"]["level"] == "heavy"
    # A task with another model, or its own reasoning level, keeps its own choice.
    assert before.tasks["weekly"]["level"] == "own"
    assert before.tasks["morning"]["level"] == "own"
    assert runner_settings.reasoning_choice(before, "morning") == "max"
    assert models["weekly"] == coach and providers["chat"] == "openai"

    # A change of a level stores the migration first: it moves no own choice.
    runner_settings.save(rt, {"monthly_cap_usd": 40})
    runner_settings.save(rt, {"levels": {"medium": {"provider": "anthropic", "model": MEDIUM}}})
    after = runner_settings.load(rt)
    assert runner.model_for(after, "weekly") == coach
    assert runner.model_for(after, "morning") == coach
    assert runner.model_for(after, "chat") == MEDIUM
    assert runner.model_for(after, "insight") == LIGHT


def test_the_settings_page_and_the_harness_show_the_levels(rt):
    levels(rt)
    page = runner_q.overview(rt)
    assert page["levels"]["heavy"]["model"] == HEAVY
    assert page["level_names"] == ["light", "medium", "heavy"]
    assert page["level_reasoning_defaults"] == {
        "light": "low",
        "medium": "medium",
        "heavy": "high",
    }
    assert page["task_level_defaults"]["replan"] == "heavy"
    tasks = {t["id"]: t for t in runner_q.harness_tasks(rt)}
    assert tasks["replan"]["level"] == "heavy" and tasks["replan"]["model"] == HEAVY
    reply = portal(rt).post(
        "/api/coach-runner/settings",
        json={"levels": {"light": {"model": "claude-test-light-2"}}},
        headers=WRITE,
    )
    assert reply.status_code == 200
    assert reply.json()["data"]["levels"]["light"]["model"] == "claude-test-light-2"


# --- model levels: the chat ----------------------------------------------------------------


def test_a_chat_turn_runs_on_the_medium_level_and_says_so(rt):
    enable(rt)
    levels(rt)
    model = FakeModel(said("Rustig aan."))
    _, answer = chat.send(rt, "Hoe ging het?", client=model, background=False)
    assert model.requests[0]["model"] == MEDIUM
    stored = chat_q.get_message(rt.engine, answer["id"])
    assert stored["level"] == "medium"
    assert chat_q.message_view(stored)["level"] == "medium"
    with rt.engine.connect() as conn:
        run = conn.execute(select(coach_run).where(coach_run.c.id == stored["run_id"])).one()
    assert run.harness["level"] == "medium" and run.model == MEDIUM
    # Offered: the tool to go up; nothing the model reads names a model or provider.
    tools = {t["name"]: t for t in model.requests[0]["tools"]}
    assert chat.LEVEL_TOOL in tools
    text = str(tools[chat.LEVEL_TOOL]) + str(model.requests[0]["system"])
    assert MEDIUM not in text and HEAVY not in text


NO_THINKING = {"kind": "none", "values": []}
THINKING = {"kind": "effort", "values": ["low", "medium", "high"], "adaptive": True}


def test_the_ai_coach_goes_up_to_heavy_for_the_rest_of_the_turn(rt, monkeypatch):
    """One provider, no thinking on either level: the switch happens within the turn."""
    monkeypatch.setattr(chat.catalog, "reasoning", lambda rt, provider, model: NO_THINKING)
    enable(rt)
    levels(rt)
    model = FakeModel(
        tool_use(chat.LEVEL_TOOL, {"level": "heavy", "reason": "lastige afweging"}),
        said("Na rijp beraad: zo doen."),
    )
    _, answer = chat.send(rt, "Weeg dit voor me af", client=model, background=False)
    assert [r["model"] for r in model.requests] == [MEDIUM, HEAVY]
    # Once on heavy, the tool is not offered again.
    assert chat.LEVEL_TOOL not in {t["name"] for t in model.requests[1]["tools"]}
    stored = chat_q.get_message(rt.engine, answer["id"])
    assert stored["level"] == "heavy" and stored["status"] == chat_q.DONE
    with rt.engine.connect() as conn:
        run = conn.execute(select(coach_run).where(coach_run.c.id == stored["run_id"])).one()
    assert run.harness["level"] == "heavy" and run.harness["raised"] is True
    assert run.model == HEAVY
    # Both models are on the row; the cost report splits it over the two levels.
    parts = run.harness["segments"]
    assert [(p["level"], p["model"], p["turns"]) for p in parts] == [
        ("medium", MEDIUM, 1),
        ("heavy", HEAVY, 1),
    ]
    assert round(sum(p["cost_usd"] for p in parts), 6) == round(run.cost_usd, 6)
    from datetime import timedelta

    from vibesynergy.coach_runner import caching

    report = caching.report(rt, NOW - timedelta(days=1), NOW + timedelta(days=1))
    rows = {r["level"]: r for r in report["jobs"] if r["job"] == "chat"}
    assert set(rows) == {"medium", "heavy"}
    assert rows["medium"]["cost_usd"] + rows["heavy"]["cost_usd"] == pytest.approx(
        round(run.cost_usd, 4), abs=1e-4
    )


def test_another_provider_or_thinking_takes_heavy_from_the_next_turn(rt, monkeypatch):
    """The medium level on one provider without thinking, heavy on another with it: the
    turn's tool loop stays on medium (nothing of it goes to the other client) and the next
    turn starts on heavy, from the plain conversation."""
    enable(rt)
    runner_settings.set_api_key(rt, "sk-SYNTHETIC-openai-test-key", provider="openai")
    runner_settings.save(
        rt,
        {
            "levels": {
                "light": {"provider": "anthropic", "model": LIGHT},
                "medium": {"provider": "openai", "model": "gpt-test-medium-1"},
                "heavy": {"provider": "anthropic", "model": HEAVY},
            }
        },
    )
    monkeypatch.setattr(
        chat.catalog,
        "reasoning",
        lambda rt, provider, model: THINKING if model == HEAVY else NO_THINKING,
    )
    start = FakeModel(
        tool_use(chat.LEVEL_TOOL, {"level": "heavy", "reason": "lastige afweging"}),
        said("Ik weeg het zo zwaar af; stuur gerust je volgende vraag."),
        said("Gewoon weer."),
    )
    heavy = FakeModel(said("Afgewogen: zo doen."))
    clients = {"openai": start, "anthropic": heavy}
    monkeypatch.setattr(
        runner, "_client", lambda rt, client, provider="anthropic": clients[provider]
    )

    _, answer = chat.send(rt, "Weeg dit voor me af", background=False)
    assert [r["model"] for r in start.requests] == ["gpt-test-medium-1"] * 2
    assert heavy.requests == []
    stored = chat_q.get_message(rt.engine, answer["id"])
    assert stored["level"] == "medium" and stored["status"] == chat_q.DONE
    raised = [t for t in stored["tools"] if t["tool"] == chat.LEVEL_TOOL]
    assert raised and raised[0]["next_turn"] is True
    assert "next turn" in start.requests[1]["messages"][-1]["content"][0]["content"]

    _, answer = chat.send(rt, "Ga door", background=False)
    assert [r["model"] for r in heavy.requests] == [HEAVY]
    request = heavy.requests[0]
    assert "thinking" in request
    blocks = [
        b for m in request["messages"] if isinstance(m["content"], list) for b in m["content"]
    ]
    assert not [b for b in blocks if b.get("type") in ("thinking", "tool_use", "tool_result")]
    assert chat.LEVEL_TOOL not in {t["name"] for t in request["tools"]}
    assert chat_q.get_message(rt.engine, answer["id"])["level"] == "heavy"

    # The turn after that is back on medium.
    chat.send(rt, "Nog iets", background=False)
    assert len(start.requests) == 3 and start.requests[2]["model"] == "gpt-test-medium-1"


def test_only_heavy_can_be_chosen(rt):
    enable(rt)
    levels(rt)
    model = FakeModel(tool_use(chat.LEVEL_TOOL, {"level": "light"}), said("Goed."))
    _, answer = chat.send(rt, "Kort graag", client=model, background=False)
    assert [r["model"] for r in model.requests] == [MEDIUM, MEDIUM]
    assert chat_q.get_message(rt.engine, answer["id"])["level"] == "medium"


def test_a_function_declares_its_level(rt):
    levels(rt)
    cfg = runner_settings.load(rt)
    assert functions.PLAN.level == "heavy"
    assert chat.start_level(cfg, functions.PLAN)["model"] == HEAVY
    assert chat.start_level(cfg, None)["model"] == MEDIUM
    # A chat with its own model starts there; a function's heavy level still wins.
    runner_settings.save(rt, {"tasks": {"chat": {"provider": "anthropic", "model": "own-1"}}})
    cfg = runner_settings.load(rt)
    assert chat.start_level(cfg, None) == {
        "level": "own",
        "provider": "anthropic",
        "model": "own-1",
        "reasoning": "medium",
    }
    assert chat.start_level(cfg, functions.PLAN)["model"] == HEAVY


def test_the_rolling_summary_runs_on_the_light_level(rt, monkeypatch):
    enable(rt)
    levels(rt)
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
    assert run.model == LIGHT and run.harness["level"] == "light"


def test_the_summary_falls_back_to_the_chat_model(rt, monkeypatch, caplog):
    """Without a key for the light level's provider the summary runs on the chat's model,
    with a warning in the log, instead of not being written."""
    enable(rt)
    runner_settings.save(
        rt,
        {
            "levels": {
                "light": {"provider": "xai", "model": "grok-test-light-1"},
                "medium": {"provider": "anthropic", "model": MEDIUM},
                "heavy": {"provider": "anthropic", "model": HEAVY},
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
    assert run.model == MEDIUM and run.harness["level"] == "medium"
    assert "light level cannot" in caplog.text


def test_a_function_the_ai_coach_started_stays_on_the_chat_level(rt):
    enable(rt)
    levels(rt)
    session = chat_q.main_session(rt.engine)
    chat_q.set_function(rt.engine, session["id"], functions.PLAN.id)  # by the AI coach
    model = FakeModel(said("Eerst een vraag."))
    chat.send(rt, "Maak een plan", client=model, background=False)
    assert model.requests[0]["model"] == MEDIUM
    chat_q.set_function(rt.engine, session["id"], functions.PLAN.id, by=chat_q.BY_ATHLETE)
    model = FakeModel(said("Aan de slag."))
    chat.send(rt, "Maak een plan", client=model, background=False)
    assert model.requests[0]["model"] == HEAVY


def test_the_cost_report_groups_by_level(rt):
    enable(rt)
    levels(rt)
    chat.send(rt, "Vraag", client=FakeModel(said("Antwoord.")), background=False)
    from datetime import timedelta

    from vibesynergy.coach_runner import caching

    report = caching.report(rt, NOW - timedelta(days=1), NOW + timedelta(days=1))
    rows = [r for r in report["jobs"] if r["job"] == "chat"]
    assert rows and rows[0]["level"] == "medium"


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
    chat_q.finish(rt.engine, answer["id"], text="Antwoord", status=chat_q.DONE, level="heavy")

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
    assert one["messages"][1]["level"] == "heavy"
    listed = anyio.run(go, {"list_sessions": True}).structured_content["data"]
    kinds = [(s["kind"], s["title"]) for s in listed["sessions"]]
    assert kinds == [("main", None), ("extra", "Hardlopen")]
    assert listed["sessions"][0]["summary"] == "Hoofd: rustweek."
    with pytest.raises(LookupError):
        chat_q.history(rt.engine, session_id=4242)
