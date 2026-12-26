"""A model per task (#421): no model levels; every task its own provider, model and thinking
level, a recommendation per task, and the one-time upgrade of settings saved with levels.

Synthetic settings documents and made-up model lists only; no provider is reached.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

import pytest

from vibesynergy.coach_runner import catalog, chat, functions, registry, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.settings import LEGACY_MODEL, LEGACY_PROVIDER
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.runtime import Runtime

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


# A document as #382 step 3c saved it (no ``choice_version``: that came with #421). The
# expected values are what that version's own code ran each task on (checked against it).
LEVELS_DOC = {
    "levels": {
        "light": {"provider": "anthropic", "model": HAIKU, "reasoning": ""},
        "medium": {"provider": "openai", "model": "gpt-made-up-9", "reasoning": "low"},
        "heavy": {"provider": "anthropic", "model": OPUS, "reasoning": ""},
    },
    "tasks": {
        "morning": {"level": "medium"},
        "replan": {"level": "heavy"},
        "insight": {"level": "light"},
        "evening": {
            "level": "own",
            "provider": "xai",
            "model": "grok-made-up-9",
            "reasoning": "high",
        },
        "chat": {"level": "medium", "on": False},
    },
}


def _with_effort(runtime, effort: str | None):
    return Runtime.open(
        replace(runtime.settings, coach_runner={"effort": effort} if effort else {})
    )


@pytest.mark.parametrize(
    ("effort", "expected"),
    [
        (
            None,
            {
                "morning": ("openai", "gpt-made-up-9", "low"),
                "replan": ("anthropic", OPUS, "high"),
                "insight": ("anthropic", HAIKU, "low"),
                "evening": ("xai", "grok-made-up-9", "high"),
                "plan_chat": ("anthropic", OPUS, "high"),
                "chat_summary": ("anthropic", HAIKU, "low"),
                # Without a saved level: on its level only when that ran exactly what it
                # ran before; else, as here, on the one model of then.
                "weekly": (LEGACY_PROVIDER, LEGACY_MODEL, "high"),
                "checkin": (LEGACY_PROVIDER, LEGACY_MODEL, "medium"),
            },
        ),
        (
            # config.toml's ``effort`` was every default level then.
            "high",
            {
                "morning": ("openai", "gpt-made-up-9", "low"),
                "insight": ("anthropic", HAIKU, "high"),
                "chat_summary": ("anthropic", HAIKU, "high"),
                "checkin": (LEGACY_PROVIDER, LEGACY_MODEL, "high"),
            },
        ),
    ],
)
def test_a_task_that_pointed_to_a_level_gets_exactly_that_level(runtime, effort, expected):
    rt = _with_effort(runtime, effort)
    try:
        _doc(rt, LEVELS_DOC)
        for task, ran in expected.items():
            assert _runs_on(rt, task) == ran, task
        stored = _stored(rt)
        assert "levels" not in stored
        assert stored["tasks_version"] == runner_settings.TASKS_VERSION
        assert all("level" not in spec for spec in stored["tasks"].values())
        assert stored["tasks"]["chat"]["on"] is False
    finally:
        rt.close()


def test_a_later_change_of_effort_changes_nothing_an_upgraded_task_runs_on(runtime) -> None:
    _doc(runtime, LEVELS_DOC)
    # A task that was added later has no model chosen yet: nothing ran on it before.
    tasks = [t for t in runner_settings.TASKS if t not in runner_settings.NEW_TASKS]
    before = {task: _runs_on(runtime, task) for task in tasks}
    assert all(
        spec["reasoning"]
        for task, spec in _stored(runtime)["tasks"].items()
        if task not in runner_settings.NEW_TASKS
    )
    rt = _with_effort(runtime, "xhigh")
    try:
        assert {task: _runs_on(rt, task) for task in tasks} == before
    finally:
        rt.close()


def test_a_task_with_its_own_choice_keeps_it(runtime) -> None:
    _doc(
        runtime,
        {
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
    # A level the document did not save ran on the one model of then.
    assert _runs_on(runtime, "replan") == (LEGACY_PROVIDER, LEGACY_MODEL, "high")
    # A task never saved stayed on the one model, as its level ran on another.
    assert _runs_on(runtime, "morning") == (LEGACY_PROVIDER, LEGACY_MODEL, "medium")


def test_a_model_name_that_version_did_not_know_ran_on_its_one_model(runtime) -> None:
    _doc(runtime, {"enabled": True, "models": {"coach": "not-a-known-model"}})
    assert _runs_on(runtime, "morning") == (LEGACY_PROVIDER, LEGACY_MODEL, "medium")
    _doc(runtime, {"models": {"coach": "claude-sonnet-5", "insight": "some-unknown-name"}})
    assert _runs_on(runtime, "weekly") == ("anthropic", "claude-sonnet-5", "high")
    assert _runs_on(runtime, "insight") == ("anthropic", LEGACY_MODEL, "low")


def test_a_model_saved_without_a_provider_ran_on_the_one_provider(runtime) -> None:
    _doc(runtime, {"tasks": {"insight": {"model": HAIKU}}})
    assert _runs_on(runtime, "insight") == (LEGACY_PROVIDER, HAIKU, "low")


def test_an_upgrade_never_overwrites_a_save_made_meanwhile(runtime) -> None:
    _doc(runtime, {"enabled": False, "tasks": {"morning": {"level": "medium"}}})
    stale = _stored(runtime)  # read by one process before another saved
    runner_settings.save(runtime, {"monthly_cap_usd": 60.0})
    found = runner_settings._upgraded(runtime, stale)
    assert found["monthly_cap_usd"] == 60.0
    assert _stored(runtime)["monthly_cap_usd"] == 60.0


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
    _doc(runtime, {"tasks": {"morning": {"level": "medium"}}})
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


def test_every_task_is_in_one_group_and_a_role_has_one_kind() -> None:
    """One choice must fit every task of a role, so their recommended kind is the same."""
    roles = [r for group in runner_settings.GROUPS.values() for r in group.items()]
    placed = [task for _, tasks in roles for task in tasks]
    assert sorted(placed) == sorted(runner_settings.TASKS)
    for role, tasks in roles:
        if role == "code":
            assert set(tasks) <= set(runner_settings.CODE_TASKS)
        else:
            assert len({runner_settings.RECOMMENDED[task][0] for task in tasks}) == 1, tasks


def test_a_groups_model_is_kept_and_checked(runtime) -> None:
    choice = {"provider": "anthropic", "model": OPUS, "reasoning": ""}
    runner_settings.save(runtime, {"group_models": {"daily.main": choice}})
    assert runner_settings.load(runtime).group_models == {"daily.main": choice}
    assert runner_q.overview(runtime)["group_models"] == {"daily.main": choice}
    assert _runs_on(runtime, "morning")[1] == ""  # a run reads its own task's choice
    for wrong in (
        {"daily.other": choice},
        {"background.code": choice},
        {"daily.main": {"provider": "anthropic", "model": OPUS}},
        {"daily.main": {**choice, "provider": "nobody"}},
        {"daily.main": {**choice, "model": "two words"}},
        {"daily.main": {**choice, "reasoning": "much"}},
        [],
    ):
        with pytest.raises(runner_settings.RunnerSettingsError):
            runner_settings.save(runtime, {"group_models": wrong})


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
    # No kind to tell: the provider's newest; on a local server a name says too little.
    plain = [{"id": "gpt-9"}, {"id": "gpt-8"}]
    assert catalog.suggest(plain, "heavy") == "gpt-9"
    assert catalog.suggest(plain, "heavy", nearest=False) is None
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
    assert data["chat_tasks"] == ["plan_chat", "chat_summary", "advice_gate"]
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


# --- the suggestion leaves extreme tiers out ---------------------------------------------------


def test_the_suggestion_is_never_an_extreme_tier_or_a_free_variant() -> None:
    for model in ("gpt-9-pro", "o9-pro", "vendor/gpt-9-codex-max", "x/opus-9:free", "m-ultra"):
        assert catalog.extreme(model), model
    assert not catalog.extreme("gemini-9-pro") and not catalog.extreme("claude-opus-9")
    newest_first = [
        {"id": "openai/gpt-9-codex-max"},
        {"id": "anthropic/claude-opus-9:free"},
        {"id": "openai/gpt-9-pro"},
        {"id": "anthropic/claude-opus-9"},
    ]
    assert catalog.suggest(newest_first, "heavy") == "anthropic/claude-opus-9"
    # Far dearer than the cheapest of its kind in the same list: not the suggestion.
    priced = [
        {"id": "vendor/opus-dear", "price": {"input": 60.0}},
        {"id": "vendor/opus-normal", "price": {"input": 5.0}},
    ]
    assert catalog.suggest(priced, "heavy") == "vendor/opus-normal"
    # A list with many makers: the newest of a known one, however new an unknown one is.
    many = [{"id": "vendor/fast-9"}, {"id": "vendor/mini-8"}, {"id": "anthropic/claude-haiku-7"}]
    assert catalog.suggest(many, "light") == "anthropic/claude-haiku-7"
    assert catalog.suggest(many[:2], "light") == "vendor/fast-9"
    # Only extreme ones: no suggestion, no guess.
    assert catalog.suggest([{"id": "gpt-9-pro"}], "heavy") is None


@pytest.mark.parametrize(
    ("provider", "models", "light", "medium", "heavy"),
    [
        (
            "openai",
            ["gpt-6.3-astra", "gpt-6.2-cyber", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"],
            ("gpt-6-luna", "off"),
            ("gpt-6.2-sol", "low"),
            ("gpt-6.3-astra", "high"),
        ),
        (
            "google",
            ["gemini-4-argon", "gemini-4-carbon", "gemini-4-hydrogen", "gemini-3.5-flash-lite"],
            ("gemini-3.5-flash-lite", "low"),
            ("gemini-4-hydrogen", "low"),
            ("gemini-4-carbon", "high"),
        ),
        (
            "xai",
            ["grok-4.20-multi-agent-0309", "grok-4.7", "grok-4.3"],
            ("grok-4.7", "low"),
            ("grok-4.7", "low"),
            ("grok-4.7", "high"),
        ),
    ],
)
def test_every_provider_has_a_recommendation_with_a_level_the_model_takes(
    provider, models, light, medium, heavy
) -> None:
    found = [{"id": model} for model in models]
    for kind, level, (model, sent) in (
        ("light", "off", light),
        ("medium", "low", medium),
        ("heavy", "high", heavy),
    ):
        assert catalog.suggest(found, kind) == model
        assert catalog.resolve(catalog.hinted(provider, model), level) == sent


# --- a run skipped for want of a model ---------------------------------------------------------


class _Answer:
    """A model that answers once, in plain text."""

    def __init__(self) -> None:
        self.requests: list[dict] = []

    def create(self, request: dict) -> dict:
        self.requests.append(request)
        return {
            "content": [{"type": "text", "text": "Klaar."}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 2},
        }


def test_a_run_skipped_for_want_of_a_model_runs_once_one_is_chosen(runtime) -> None:
    runner_settings.set_api_key(runtime, "sk-ant-made-up-retry-key")
    runner_settings.save(runtime, {"enabled": True})
    day = date(2026, 3, 2)  # a Monday
    zone = runner.zone(runtime)
    at = datetime(2026, 3, 2, 7, 30, tzinfo=zone)
    assert runner.run(runtime, "morning", day.isoformat(), day).status == "skipped"
    jobs = [r["job"] for r in schedule.due_runs(runtime, at)]
    assert "morning" not in jobs  # nothing chosen yet: not tried every tick
    runner_settings.save(
        runtime, {"tasks": {"morning": {"provider": "anthropic", "model": SONNET}}}
    )
    assert "morning" in [r["job"] for r in schedule.due_runs(runtime, at)]
    model = _Answer()
    result = runner.run(runtime, "morning", day.isoformat(), day, client=model)
    assert result.status != "skipped" and model.requests
    row = runner.get_run(runtime, "morning", day.isoformat())
    assert row is not None and row["model"] == SONNET and row["stop_reason"] != "no_model"
