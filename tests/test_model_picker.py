"""The model picker (#295) and the reasoning level per task (#291).

Every provider answer here is made up; no test reaches a provider (conftest replaces
``catalog.fetch_models``).
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_coach_runner import (
    DAY,
    KEY,
    TAILNET,
    WRITE,
    FakeModel,
    done,
    enable,
    morning_write,
    run_row,
    tool_use,
)

from vibesynergy.coach_runner import caching, catalog, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelError, OpenAICompatClient, request_options
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, server={"public_url": f"https://{TAILNET}"})
    rt = Runtime.open(settings)
    yield rt
    rt.close()


@pytest.fixture
def mail(monkeypatch):
    from vibesynergy import mailer

    monkeypatch.setattr(mailer, "configured", lambda settings: False)


def caps(levels=("low", "medium", "high"), adaptive=True, enabled=False, effort=True):
    """A made-up ``capabilities`` tree as Anthropic's model list gives it."""
    return {
        "image_input": {"supported": True},
        "thinking": {
            "supported": adaptive or enabled,
            "types": {"adaptive": {"supported": adaptive}, "enabled": {"supported": enabled}},
        },
        "effort": {
            "supported": effort,
            **{lvl: {"supported": lvl in levels} for lvl in catalog.EFFORT_LEVELS},
        },
    }


ANTHROPIC_LIST = [
    {
        "id": "claude-test-big-2",
        "name": "Claude Test Big 2",
        "created": "2026-10-01T00:00:00+00:00",
        "reasoning": catalog.anthropic_reasoning(caps(("low", "medium", "high", "max"))),
    },
    {
        "id": "claude-test-small-1",
        "name": "Claude Test Small 1",
        "created": "2025-10-01T00:00:00+00:00",
        "reasoning": catalog.anthropic_reasoning(
            caps((), adaptive=False, enabled=True, effort=False)
        ),
    },
    {
        "id": "claude-test-big-1",
        "name": "Claude Test Big 1",
        "created": "2026-01-01T00:00:00+00:00",
        "reasoning": catalog.anthropic_reasoning(caps()),
    },
]


def lists(monkeypatch, answers):
    """Let ``fetch_models`` answer per provider: a list, or an exception to raise."""
    seen = []

    def fake(provider, key, base_url):
        seen.append((provider, base_url))
        answer = answers[provider]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(catalog, "fetch_models", fake)
    return seen


# --- what a model takes ------------------------------------------------------------------


def test_reasoning_from_the_capabilities_in_the_list() -> None:
    assert catalog.anthropic_reasoning(caps(("low", "high", "xhigh"))) == {
        "kind": "effort",
        "values": ["low", "high", "xhigh"],
        "adaptive": True,
    }
    budget = catalog.anthropic_reasoning(caps((), adaptive=False, enabled=True, effort=False))
    assert budget == {"kind": "budget", "values": ["off", "low", "medium", "high"]}
    assert catalog.anthropic_reasoning(caps((), adaptive=False, effort=False))["kind"] == "none"
    assert catalog.anthropic_reasoning(None)["kind"] == "none"
    # The OpenAI format lists ids only: the documented hints decide.
    assert catalog.hinted("openai", "o9-mini")["values"] == ["low", "medium", "high"]
    assert catalog.hinted("openai", "gpt-5-chat-latest")["kind"] == "none"
    assert catalog.hinted("openai", "gpt-4.1")["kind"] == "none"
    assert catalog.hinted("xai", "grok-3-mini-fast")["values"] == ["low", "high"]
    assert catalog.hinted("local", "llama3.1")["kind"] == "none"


def test_a_level_is_fitted_to_what_the_model_takes() -> None:
    spec = {"kind": "effort", "values": ["low", "high"]}
    assert catalog.resolve(spec, "high") == "high"
    assert catalog.resolve(spec, "medium") == "low"  # the nearest lower one
    assert catalog.resolve(spec, "max") == "high"
    assert catalog.resolve(spec, "off") == "low"  # a level model always thinks
    assert catalog.resolve(spec, None) == "high"
    assert catalog.resolve(catalog.NONE, "high") is None


def test_request_fields_per_provider() -> None:
    effort = {"kind": "effort", "values": ["low", "medium", "high"], "adaptive": True}
    out = request_options("anthropic", "claude-test-big-1", "medium", effort)
    assert out["thinking"] == {"type": "adaptive"}
    assert out["output_config"] == {"effort": "medium"}
    budget = {"kind": "budget", "values": ["off", "low", "medium", "high"]}
    assert request_options("anthropic", "claude-test-small-1", "high", budget)["thinking"] == {
        "type": "enabled",
        "budget_tokens": catalog.BUDGETS["high"],
    }
    assert "thinking" not in request_options("anthropic", "claude-test-small-1", "off", budget)
    openai = request_options("openai", "o9-mini", "low")
    assert openai == {"reasoning_effort": "low"}
    assert request_options("openai", "gpt-4.1", "low") == {}
    # The OpenAI format passes the level on; OpenAI itself gets max_completion_tokens.
    sent = []

    class Reply:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}

    client = OpenAICompatClient(
        "https://api.example.test/v1",
        "sk-made-up",
        http=lambda url, json, headers, timeout: sent.append(json) or Reply(),
        provider="openai",
    )
    client.create({"model": "o9-mini", "max_tokens": 900, "messages": [], **openai})
    assert sent[0]["reasoning_effort"] == "low" and sent[0]["max_completion_tokens"] == 900
    assert "max_tokens" not in sent[0]


# --- the lists ---------------------------------------------------------------------------


def test_list_is_fetched_kept_and_falls_back(rt, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    runner_settings.set_api_key(rt, KEY)
    # Before any fetch: no list (none is written into the code), marked as such.
    first = catalog.view(rt, "anthropic")
    assert first["source"] == "none" and first["stale"] is True and first["models"] == []
    assert catalog.listed(rt, "anthropic") is None
    seen = lists(monkeypatch, {"anthropic": ANTHROPIC_LIST})
    got = catalog.refresh(rt, "anthropic")
    assert got["source"] == "provider" and got["error"] is None and got["stale"] is False
    # Newest first, with the provider's display names.
    assert [m["id"] for m in got["models"]] == [
        "claude-test-big-2",
        "claude-test-big-1",
        "claude-test-small-1",
    ]
    assert got["models"][0]["name"] == "Claude Test Big 2"
    assert seen == [("anthropic", None)]
    # Fresh: not fetched again until the TTL has passed.
    catalog.refresh_if_stale(rt, "anthropic")
    assert len(seen) == 1
    # A failed refresh keeps the last list and says so.
    lists(monkeypatch, {"anthropic": catalog.CatalogError("could not reach the provider")})
    failed = catalog.refresh(rt, "anthropic")
    assert failed["source"] == "provider" and len(failed["models"]) == 3
    assert failed["error"] == "could not reach the provider" and failed["error_at"]
    # The key is never in the store's list, a view or the log.
    assert KEY not in json.dumps(catalog.state(rt)) and KEY not in caplog.text
    old = (utc_now() - catalog.TTL - timedelta(minutes=1)).isoformat()
    assert catalog.stale({"fetched_at": old}) and not catalog.stale(
        {"fetched_at": utc_now().isoformat()}
    )


def test_openai_format_list_is_read_and_filtered(monkeypatch) -> None:
    import requests

    calls = []

    class Reply:
        status_code = 200

        @staticmethod
        def json():
            return {
                "data": [
                    {"id": "gpt-test-1", "created": 1_700_000_000},
                    {"id": "o9-mini", "created": 1_800_000_000},
                    {"id": "text-embedding-test", "created": 1_800_000_000},
                    {"id": "made-up-tts-1", "created": 1_800_000_000},
                ]
            }

    def get(url, headers, timeout, **kwargs):
        assert kwargs.get("allow_redirects") is False  # the key goes to this address only
        calls.append((url, headers))
        return Reply()

    monkeypatch.setattr(requests, "get", get)
    found = catalog._openai_format("openai", "https://api.example.test/v1/", "sk-made-up-key")
    assert calls[0][0] == "https://api.example.test/v1/models"
    assert calls[0][1] == {"Authorization": "Bearer sk-made-up-key"}
    assert [m["id"] for m in found] == ["gpt-test-1", "o9-mini"]
    assert found[1]["reasoning"]["values"] == ["low", "medium", "high"]
    assert found[0]["created"].startswith("2023-")

    class Refused:
        status_code = 401

    monkeypatch.setattr(requests, "get", lambda url, headers, timeout, **kwargs: Refused())
    with pytest.raises(catalog.CatalogError) as refused:
        catalog._openai_format("openai", "https://api.example.test/v1", "sk-made-up-key")
    assert "sk-made-up-key" not in str(refused.value)


def test_anthropic_list_goes_through_the_sdk(monkeypatch) -> None:
    import anthropic

    class Model:
        def __init__(self, data):
            self.data = data

        def to_dict(self, mode="python"):
            return self.data

    class Models:
        def list(self, limit):
            return [
                Model(
                    {
                        "id": "claude-test-big-1",
                        "display_name": "Claude Test Big 1",
                        "created_at": "2026-01-01T00:00:00Z",
                        "capabilities": caps(),
                    }
                )
            ]

    made = []

    class Client:
        def __init__(self, **kwargs):
            made.append(kwargs)
            self.models = Models()

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    found = catalog._anthropic("sk-ant-made-up")
    assert made[0]["api_key"] == "sk-ant-made-up"
    assert found == [
        {
            "id": "claude-test-big-1",
            "name": "Claude Test Big 1",
            "created": "2026-01-01T00:00:00Z",
            "reasoning": {"kind": "effort", "values": ["low", "medium", "high"], "adaptive": True},
        }
    ]


# --- settings ----------------------------------------------------------------------------


def test_settings_saved_before_keep_working(rt) -> None:
    """Tasks saved before #291 have no level: they load with the default."""
    runner_settings.store(rt).set(
        runner_settings.SETTINGS_DOC,
        {"tasks": {"weekly": {"provider": "anthropic", "model": "claude-sonnet-5"}}},
    )
    cfg = runner_settings.load(rt)
    assert cfg.tasks["weekly"] == {
        "level": "own",  # another model than its level's: kept as its own (#382 step 3c)
        "provider": "anthropic",
        "model": "claude-sonnet-5",
        "reasoning": "",
    }
    assert runner_settings.reasoning_choice(cfg, "weekly") == "high"
    assert runner_settings.reasoning_choice(cfg, "morning") == "medium"
    assert runner_settings.reasoning_choice(cfg, "insight") == "low"
    # The chat (#382) is conversational like the daily advice: its own model and level.
    assert "chat" in cfg.tasks and runner_settings.reasoning_choice(cfg, "chat") == "medium"


def test_effort_in_config_stays_every_tasks_default(runtime) -> None:
    rt = Runtime.open(replace(runtime.settings, coach_runner={"effort": "max"}))
    try:
        cfg = runner_settings.load(rt)
        assert cfg.effort_set and runner_settings.reasoning_choice(cfg, "insight") == "max"
    finally:
        rt.close()


def test_save_checks_the_model_and_level_against_the_list(rt, monkeypatch) -> None:
    runner_settings.set_api_key(rt, KEY)
    save = runner_settings.save
    # Without a fetched list any name goes (offline, or a server without a list).
    save(rt, {"tasks": {"weekly": {"model": "claude-typed-by-hand"}}})
    lists(monkeypatch, {"anthropic": ANTHROPIC_LIST})
    catalog.refresh(rt, "anthropic")
    with pytest.raises(runner_settings.RunnerSettingsError, match="not in the provider's list"):
        save(rt, {"tasks": {"morning": {"model": "claude-made-up-typo"}}})
    # A model that has left the list since does not block saving the rest.
    save(rt, {"tasks": {"weekly": {"model": "claude-typed-by-hand"}}, "monthly_cap_usd": 40})
    save(rt, {"tasks": {"morning": {"model": "claude-test-big-2", "reasoning": "max"}}})
    assert runner_settings.load(rt).tasks["morning"]["reasoning"] == "max"
    with pytest.raises(runner_settings.RunnerSettingsError, match="does not take"):
        save(rt, {"tasks": {"morning": {"model": "claude-test-big-1", "reasoning": "xhigh"}}})
    with pytest.raises(runner_settings.RunnerSettingsError, match="listed thinking"):
        save(rt, {"tasks": {"morning": {"reasoning": "lots"}}})
    # Another model: a kept level it does not take goes back to the default.
    save(rt, {"tasks": {"morning": {"model": "claude-test-big-1"}}})
    assert runner_settings.load(rt).tasks["morning"]["reasoning"] == ""
    save(rt, {"tasks": {"morning": {"model": "claude-test-small-1", "reasoning": "off"}}})
    assert runner_settings.load(rt).tasks["morning"]["reasoning"] == "off"
    runner_settings.set_api_key(rt, "xai-1234567890abcdef", provider="xai")
    save(rt, {"tasks": {"evening": {"provider": "xai", "model": "grok-4"}}})
    with pytest.raises(runner_settings.RunnerSettingsError, match="no thinking level"):
        save(rt, {"tasks": {"evening": {"reasoning": "high"}}})


def test_portal_lists_models_and_never_the_key(rt, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    client = TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")
    lists(monkeypatch, {"anthropic": ANTHROPIC_LIST, "openai": catalog.CatalogError("no API key")})
    client.post("/api/coach-runner/key", json={"value": KEY}, headers=WRITE)
    got = client.post(
        "/api/coach-runner/models", json={"provider": "anthropic"}, headers=WRITE
    ).json()["data"]
    assert got["provider"] == "anthropic" and got["models"][0]["id"] == "claude-test-big-2"
    bad = client.post("/api/coach-runner/models", json={"provider": "acme"}, headers=WRITE)
    assert bad.status_code == 400
    assert client.post("/api/coach-runner/models", json={"provider": "openai"}).status_code == 403
    page = client.get("/api/coach-runner").json()["data"]
    assert page["catalog"]["anthropic"]["source"] == "provider"
    assert page["catalog"]["openai"]["source"] == "none"
    assert page["reasoning_defaults"]["replan"] == "high"
    assert page["tasks"]["morning"]["reasoning"] == ""
    refused = client.post(
        "/api/coach-runner/settings",
        json={"tasks": {"morning": {"provider": "anthropic", "model": "claude-x-typo"}}},
        headers=WRITE,
    )
    assert refused.status_code == 400 and "provider's list" in refused.json()["error"]
    assert KEY not in json.dumps(page) and KEY not in caplog.text


# --- the run ------------------------------------------------------------------------------


def test_each_task_runs_with_its_level_and_the_prefix_stays_the_same(rt, mail, monkeypatch):
    enable(rt)
    lists(monkeypatch, {"anthropic": ANTHROPIC_LIST})
    catalog.refresh(rt, "anthropic")
    runner_settings.save(
        rt, {"tasks": {"morning": {"model": "claude-test-big-2", "reasoning": "max"}}}
    )
    first = FakeModel(tool_use("vibesynergy_coach_write", morning_write()), done())
    assert runner.run(rt, "morning", DAY.isoformat(), DAY, client=first).status == "done"
    sent = first.requests[0]
    assert sent["output_config"] == {"effort": "max"} and sent["thinking"] == {"type": "adaptive"}
    assert run_row(rt)["harness"]["reasoning"] == "max"
    # Another level for the same task: the shared cached start is byte for byte the same.
    runner_settings.save(rt, {"tasks": {"morning": {"reasoning": "low"}}})
    second = FakeModel(tool_use("vibesynergy_coach_write", morning_write()), done())
    runner.run(rt, "morning", "again", DAY, client=second)
    other = second.requests[0]
    assert other["output_config"] == {"effort": "low"}
    assert other["tools"] == sent["tools"] and other["system"][:-1] == sent["system"][:-1]
    # A level the model does not take is fitted down: big-1 has no max.
    runner_settings.save(rt, {"tasks": {"morning": {"model": "claude-test-big-1"}}})
    store = runner_settings.store(rt)
    doc = store.get(runner_settings.SETTINGS_DOC)
    doc["tasks"]["morning"]["reasoning"] = "max"  # as if the list changed since
    store.set(runner_settings.SETTINGS_DOC, doc)
    third = FakeModel(tool_use("vibesynergy_coach_write", morning_write()), done())
    runner.run(rt, "morning", "third", DAY, client=third)
    assert third.requests[0]["output_config"] == {"effort": "high"}
    # The cost report shows the level per task.
    report = caching.report(rt, utc_now() - timedelta(days=1))
    levels = {(r["job"], r["reasoning"]) for r in report["jobs"]}
    assert {("morning", "max"), ("morning", "low"), ("morning", "high")} <= levels


def test_another_provider_never_keeps_the_old_providers_model(rt, monkeypatch) -> None:
    """A task or level switched to another provider with the old model name: refused when
    that provider's list is known and lacks it; without a list the name goes (#382 step 3c)."""
    runner_settings.set_api_key(rt, KEY)
    runner_settings.set_api_key(rt, "sk-SYNTHETIC-openai-picker-key", provider="openai")
    save = runner_settings.save
    save(rt, {"tasks": {"weekly": {"provider": "anthropic", "model": "claude-test-big-2"}}})
    save(rt, {"levels": {"heavy": {"provider": "anthropic", "model": "claude-test-big-2"}}})
    lists(monkeypatch, {"openai": [{"id": "gpt-test-1", "name": "GPT Test 1", "created": ""}]})
    catalog.refresh(rt, "openai")
    for change in (
        {"tasks": {"weekly": {"provider": "openai"}}},
        {"levels": {"heavy": {"provider": "openai"}}},
    ):
        with pytest.raises(runner_settings.RunnerSettingsError, match="not in the provider's list"):
            save(rt, change)
    save(rt, {"tasks": {"weekly": {"provider": "openai", "model": "gpt-test-1"}}})
    assert runner_settings.load(rt).tasks["weekly"]["model"] == "gpt-test-1"
    # xAI has no fetched list here: any name goes.
    runner_settings.set_api_key(rt, "xai-1234567890abcdef", provider="xai")
    save(rt, {"levels": {"heavy": {"provider": "xai", "model": "grok-typed-by-hand"}}})
    assert runner_settings.load(rt).levels["heavy"]["provider"] == "xai"


# --- the OpenAI format: streamed, its output limit sent, a lost call counted (#382 3c) ------


def test_the_openai_format_streams_and_sends_the_output_limit():
    import requests

    events = [
        {"choices": [{"delta": {"content": "Rustig "}}]},
        {"choices": [{"delta": {"content": "aan."}}]},
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "id": "c1", "function": {"name": "vibesynergy_today"}}
                        ]
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "delta": {"tool_calls": [{"index": 0, "function": {"arguments": '{"a": 1}'}}]},
                    "finish_reason": "tool_calls",
                }
            ]
        },
        {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 7}},
    ]
    lines = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    sent = []

    class Stream:
        status_code = 200

        def __init__(self):
            self.headers = {"content-type": "text/event-stream"}

        @staticmethod
        def iter_content(chunk_size=None):
            yield lines.encode()

    def post(url, json, headers, timeout, stream=False):
        sent.append({"json": json, "timeout": timeout, "stream": stream})
        return Stream()

    client = OpenAICompatClient(
        "https://api.example.test/v1", "sk-made-up", http=post, provider="xai", streaming=True
    )
    pieces = []
    answer = client.stream(
        {"model": "m", "max_tokens": 4096, "messages": [{"role": "user", "content": "Hoi"}]},
        pieces.append,
    )
    assert sent[0]["stream"] is True and sent[0]["json"]["stream"] is True
    assert sent[0]["json"]["max_tokens"] == 4096
    assert sent[0]["timeout"] == (15, 300)  # between pieces, not over the whole answer
    assert pieces == ["Rustig ", "aan."]
    assert answer["stop_reason"] == "tool_use"
    assert answer["content"][0] == {"type": "text", "text": "Rustig aan."}
    assert answer["content"][1]["input"] == {"a": 1}
    assert answer["usage"]["output_tokens"] == 7

    def slow(url, json, headers, timeout, stream=False):
        raise requests.ReadTimeout("no answer")

    lost = OpenAICompatClient(
        "https://api.example.test/v1", "sk-made-up", http=slow, provider="openai"
    )
    with pytest.raises(ModelError) as raised:
        lost.create(
            {"model": "m", "max_tokens": 3000, "messages": [{"role": "user", "content": "x"}]}
        )
    assert raised.value.cost_unknown and raised.value.retry
    assert raised.value.usage["output_tokens"] == 3000  # the output asked, counted in full
    assert raised.value.usage["input_tokens"] > 0
