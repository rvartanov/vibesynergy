"""A model per task (#421): no model levels; every task its own provider, model and thinking
level, a recommendation per task, and the one-time upgrade of settings saved with levels.

Synthetic settings documents and made-up model lists only; no provider is reached.
"""

from __future__ import annotations

import pytest

from vibesynergy.coach_runner import catalog, chat, functions, registry, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.settings import LEGACY_MODEL, LEGACY_PROVIDER
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import coach_runner as runner_q

pytestmark = pytest.mark.fresh_install  # the real rule for settings from before the choice

OPUS = "claude-made-up-opus-9"
SONNET = "claude-made-up-sonnet-9"
HAIKU = "claude-made-up-haiku-9"


def _doc(rt, doc: dict) -> None:
    runner_settings.store(rt).set(runner_settings.SETTINGS_DOC, doc)


def _stored(rt) -> dict:
    return runner_settings.store(rt).get(runner_settings.SETTINGS_DOC) or {}


def _runs_on(rt, task: str) -> tuple[str, str, str]:
    found = runner_settings.choice(runner_settings.load(rt), task)
    return found["provider"], found["model"], found["reasoning"]


# --- the upgrade from the model levels -------------------------------------------------------


def test_a_task_that_pointed_to_a_level_gets_exactly_that_level(runtime) -> None:
    _doc(
        runtime,
        {
            "choice_version": 1,
            "levels": {
                "light": {"provider": "anthropic", "model": HAIKU, "reasoning": ""},
                "medium": {"provider": "openai", "model": "gpt-made-up-9", "reasoning": "low"},
                "heavy": {"provider": "anthropic", "model": OPUS, "reasoning": "max"},
            },
            "tasks": {
                "morning": {"level": "medium"},
                "replan": {"level": "heavy"},
                "insight": {"level": "light"},
                "chat": {"level": "medium", "on": False},
            },
        },
    )
    assert _runs_on(runtime, "morning") == ("openai", "gpt-made-up-9", "low")
    assert _runs_on(runtime, "replan") == ("anthropic", OPUS, "max")
    # The light level's default thinking (low) is the insight's own default: stored as "".
    assert _runs_on(runtime, "insight") == ("anthropic", HAIKU, "low")
    # The chat's own lines: the heavy and the light level.
    assert _runs_on(runtime, "plan_chat") == ("anthropic", OPUS, "max")
    assert _runs_on(runtime, "chat_summary") == ("anthropic", HAIKU, "low")
    # A task without a saved level pointed to its own one (weekly: medium).
    assert _runs_on(runtime, "weekly") == ("openai", "gpt-made-up-9", "low")
    stored = _stored(runtime)
    assert "levels" not in stored
    assert stored["tasks_version"] == runner_settings.TASKS_VERSION
    assert all("level" not in spec for spec in stored["tasks"].values())
    assert stored["tasks"]["chat"]["on"] is False
    assert stored["tasks"]["insight"]["reasoning"] == ""


def test_a_task_with_its_own_choice_keeps_it(runtime) -> None:
    _doc(
        runtime,
        {
            "choice_version": 1,
            "levels": {"medium": {"provider": "anthropic", "model": SONNET, "reasoning": ""}},
            "tasks": {
                "evening": {
                    "level": "own",
                    "provider": "xai",
                    "model": "grok-made-up-9",
                    "reasoning": "high",
                }
            },
        },
    )
    assert _runs_on(runtime, "evening") == ("xai", "grok-made-up-9", "high")
    # A level not saved in a document that saved levels has nothing (a new install's).
    assert _runs_on(runtime, "replan")[1] == ""


def test_an_empty_document_stays_empty_and_chooses_nothing(runtime) -> None:
    cfg = runner_settings.load(runtime)
    assert _stored(runtime) == {}  # nothing written by loading
    assert all(not runner_settings.chosen(runner_settings.choice(cfg, t)) for t in cfg.tasks)


def test_a_half_set_document_from_before_the_choice_keeps_what_it_ran_on(runtime) -> None:
    # Saved before the levels and before a model had to be chosen (no choice_version):
    # every task ran on the one model unless it had its own.
    _doc(
        runtime,
        {
            "enabled": True,
            "tasks": {
                "insight": {"provider": "anthropic", "model": HAIKU},
                "morning": {},
                "weekly": {"level": "standard"},
            },
            "levels": {"standard": {"provider": "anthropic", "model": SONNET, "reasoning": ""}},
        },
    )
    # "standard" is the old name of medium.
    assert _runs_on(runtime, "weekly") == ("anthropic", SONNET, "medium")
    # A task saved before the levels ran on what it had, here the one model of then.
    assert _runs_on(runtime, "chat") == (LEGACY_PROVIDER, LEGACY_MODEL, "medium")
    assert _runs_on(runtime, "insight")[:2] == ("anthropic", HAIKU)
    # Levels not saved in that document had the legacy model.
    assert _runs_on(runtime, "plan_chat")[:2] == (LEGACY_PROVIDER, LEGACY_MODEL)
    assert "standard" not in str(_stored(runtime))


def test_the_upgrade_runs_once(runtime) -> None:
    _doc(runtime, {"choice_version": 1, "tasks": {"morning": {"level": "medium"}}})
    runner_settings.load(runtime)
    first = _stored(runtime)
    runner_settings.load(runtime)
    assert _stored(runtime) == first


# --- saving -------------------------------------------------------------------------------


def test_levels_cannot_be_saved_any_more(runtime) -> None:
    with pytest.raises(runner_settings.RunnerSettingsError, match="Unknown setting"):
        runner_settings.save(runtime, {"levels": {"medium": {"model": SONNET}}})
    with pytest.raises(runner_settings.RunnerSettingsError, match="Unknown setting"):
        runner_settings.save(runtime, {"tasks": {"morning": {"level": "heavy"}}})


def test_a_task_saves_its_own_choice(runtime) -> None:
    runner_settings.save(
        runtime, {"tasks": {"plan_chat": {"provider": "anthropic", "model": OPUS, "reasoning": ""}}}
    )
    assert _runs_on(runtime, "plan_chat") == ("anthropic", OPUS, "high")
    assert _runs_on(runtime, "chat")[1] == ""


# --- the recommendation -----------------------------------------------------------------------


def test_the_recommendation_covers_every_task_that_runs_on_a_model() -> None:
    code = {task.id for task in registry.TASKS if task.runs == "code"}
    assert code == set(runner_settings.CODE_TASKS)
    assert set(runner_settings.RECOMMENDED) == set(runner_settings.TASKS) - code
    for kind, level in runner_settings.RECOMMENDED.values():
        assert kind in catalog.KINDS
        assert level in catalog.LEVELS


def test_the_kind_of_a_model_from_its_family_or_price() -> None:
    assert catalog.kind_by_name("claude-haiku-9") == "light"
    assert catalog.kind_by_name("claude-sonnet-9") == "medium"
    assert catalog.kind_by_name("claude-opus-9") == "heavy"
    assert catalog.kind_by_name("gemini-9-flash-lite") == "light"
    assert catalog.kind_by_name("gemini-9-flash") == "medium"
    assert catalog.kind_by_name("gemini-9-pro") == "heavy"
    assert catalog.kind_by_name("gpt-9-mini") == "light"
    assert catalog.kind_by_name("gpt-9") is None  # cannot be told: no guess
    priced = [{"id": f"vendor/m{i}", "price": {"input": float(i)}} for i in (1, 2, 3, 4, 5, 6)]
    found = catalog.kinds(priced)
    assert [found[f"vendor/m{i}"] for i in (1, 2, 3, 4, 5, 6)] == [
        "light", "light", "medium", "medium", "heavy", "heavy"
    ]  # fmt: skip
    assert catalog.suggest([{"id": "gpt-9"}, {"id": "gpt-8"}], "heavy") is None
    newest_first = [{"id": "claude-haiku-9"}, {"id": "claude-opus-9"}, {"id": "claude-opus-8"}]
    assert catalog.suggest(newest_first, "heavy") == "claude-opus-9"


def test_the_overview_shows_the_recommendation_and_saves_nothing(runtime) -> None:
    runner_settings.set_api_key(runtime, "sk-ant-made-up-overview-key")
    now = utc_now().isoformat()
    models = [{"id": OPUS}, {"id": SONNET}, {"id": HAIKU}]
    runner_settings.store(runtime).set(
        catalog.CACHE_DOC, {"anthropic": {"models": models, "fetched_at": now, "error": None}}
    )
    data = runner_q.overview(runtime)
    assert data["recommended"]["replan"] == {"kind": "heavy", "reasoning": "high"}
    assert data["chat_tasks"] == ["plan_chat", "chat_summary"]
    assert "catch_up" not in data["unchosen"] and "plan_chat" in data["unchosen"]
    assert data["catalog"]["anthropic"]["suggested"] == {
        "light": HAIKU,
        "medium": SONNET,
        "heavy": OPUS,
    }
    assert [m["kind"] for m in data["catalog"]["anthropic"]["models"]] == [
        "heavy",
        "medium",
        "light",
    ]
    assert _stored(runtime) == {}
    harness = {t["id"]: t for t in runner_q.harness_tasks(runtime)}
    assert harness["plan_chat"]["follows"] == "chat" and harness["plan_chat"]["model"] == ""
    assert "level" not in harness["morning"]


# --- the chat's own lines ---------------------------------------------------------------------


def _chat_cfg(runtime):
    runner_settings.set_api_key(runtime, "sk-ant-made-up-chat-key")
    runner_settings.save(
        runtime,
        {
            "tasks": {
                "chat": {"provider": "anthropic", "model": SONNET},
                "plan_chat": {"provider": "anthropic", "model": OPUS},
            }
        },
    )
    return runner_settings.load(runtime)


def test_a_plan_the_athlete_started_runs_on_plan_in_the_chat(runtime) -> None:
    cfg = _chat_cfg(runtime)
    assert chat.start_choice(cfg, None)["model"] == SONNET
    assert chat.start_choice(cfg, functions.get("plan"))["model"] == OPUS
    assert chat.start_choice(cfg, None, raise_next=True)["model"] == OPUS
    assert [d["name"] for d in chat.plan_definitions("chat")] == [chat.PLAN_TOOL]
    assert chat.plan_definitions("plan_chat") == []


def test_the_summary_falls_back_to_the_chat_model(runtime, monkeypatch) -> None:
    cfg = _chat_cfg(runtime)
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": object())
    # "Chat summary" has no model chosen: the chat's own model writes it.
    found = chat._summary_model(runtime, cfg, None)
    assert found is not None and found[1] == SONNET and found[3] == "chat"
    runner_settings.save(
        runtime, {"tasks": {"chat_summary": {"provider": "anthropic", "model": HAIKU}}}
    )
    found = chat._summary_model(runtime, runner_settings.load(runtime), None)
    assert found is not None and found[1] == HAIKU and found[3] == "chat_summary"
