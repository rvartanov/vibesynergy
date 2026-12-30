"""The maintainer's AI list (shared standard 1j, 07-12-2026) in the AI coach's providers.

Six providers in one order with one set of names; Google (Gemini) with an API key and
OpenRouter with a key or a sign-in (OAuth with PKCE that hands out a key); the thinking level
("Denkniveau") on one scale; no model chosen in code. Everything runs against fakes with
made-up keys and models: no test reaches a provider.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient as StarletteClient

from vibesynergy import ai_view
from vibesynergy.coach_runner import catalog, chat, pricing, runner, signin
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import (
    REASONING_DETAILS,
    OpenAICompatClient,
    request_options,
)
from vibesynergy.core import oauth_pkce
from vibesynergy.i18n import dutch_catalogue
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

STATIC = Path(__file__).resolve().parents[1] / "src" / "vibesynergy" / "portal" / "static"
REMOTE = "https://portal.example.test:8447"
LOCAL = "https://server.example.ts.net:8447"  # the test install's own address
WRITE = {"x-vibesynergy": "portal", "origin": REMOTE}
GOOGLE_KEY = "made-up-google-key-123"
OR_KEY = "sk-or-v1-made-up-key-456"
ISSUED_KEY = "sk-or-v1-made-up-issued-789"
OR_AUTH = "https://or.example.test"


@pytest.fixture
def rt(runtime):
    rt = Runtime.open(
        replace(runtime.settings, server={"public_url": "https://server.example.ts.net"})
    )
    yield rt
    rt.close()


# -- order, names and the word for thinking --------------------------------------------------


def test_the_providers_in_the_lists_order_with_its_names() -> None:
    assert runner_settings.PROVIDERS == (
        "anthropic",
        "openai",
        "google",
        "xai",
        "openrouter",
        "compatible",
        "local",
    )
    page = (STATIC / "js" / "coach_runner_settings.js").read_text(encoding="utf-8")
    names = re.search(r"const PROVIDER_NAMES = \{(.*?)\};", page)
    assert names is not None
    found = re.findall(r'(\w+): (?:N\()?"([^"]+)"', names.group(1))
    assert found == [
        ("anthropic", "Anthropic (Claude)"),
        ("openai", "OpenAI"),
        ("google", "Google (Gemini)"),
        ("xai", "xAI (Grok)"),
        ("openrouter", "OpenRouter"),
        ("compatible", "OpenAI-compatible API"),
        ("local", "Local server"),
    ]
    nl = dutch_catalogue()
    assert nl["Local server"] == "Lokale server"
    # "Denkniveau" everywhere, never "Nadenken"; the six levels with their Dutch names.
    assert nl["Thinking level"] == "Denkniveau"
    assert "Reasoning" not in nl and "Nadenken" not in nl.values()
    levels = {"Off": "Uit", "Low": "Laag", "Medium": "Middel", "High": "Hoog"}
    levels |= {"Extra high": "Extra hoog", "Maximum": "Maximaal"}
    assert {k: nl[k] for k in levels} == levels
    assert '"Thinking level"' in page and '"Reasoning"' not in page


def test_the_overview_lists_every_provider(rt) -> None:
    client = TestClient(create_portal_app(rt), base_url=LOCAL)
    page = client.get("/api/coach-runner").json()["data"]
    assert page["providers"] == list(runner_settings.PROVIDERS)
    assert set(page["catalog"]) == set(runner_settings.PROVIDERS)
    assert set(page["signin"]) >= {"openai", "openrouter"}
    assert "model" not in page and "model_choices" not in page  # no model named in code


# -- Google (Gemini) -------------------------------------------------------------------------


class Reply:
    def __init__(self, body, status: int = 200) -> None:
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


GOOGLE_PAGES = [
    {
        "models": [
            {
                "name": "models/gemini-9-test-pro",
                "displayName": "Gemini 9 Test Pro",
                "supportedGenerationMethods": ["generateContent", "countTokens"],
                "thinking": True,
            },
            {
                "name": "models/gemini-embedding-test",
                "supportedGenerationMethods": ["embedContent"],
            },
        ],
        "nextPageToken": "page-2",
    },
    {
        "models": [
            {
                "name": "models/gemini-2.5-flash-test",
                "supportedGenerationMethods": ["generateContent"],
                "thinking": True,
            },
            {
                "name": "models/gemma-test-small",
                "supportedGenerationMethods": ["generateContent"],
                "thinking": False,
            },
        ]
    },
]


def test_google_list_is_fetched_paged_and_filtered(monkeypatch) -> None:
    import requests

    calls = []

    def get(url, headers, params, timeout, allow_redirects):
        calls.append((url, headers, dict(params or {})))
        assert allow_redirects is False and timeout
        return Reply(GOOGLE_PAGES[len(calls) - 1])

    monkeypatch.setattr(requests, "get", get)
    found = catalog._google(GOOGLE_KEY)
    assert [c[0] for c in calls] == [catalog.GOOGLE_MODELS] * 2
    assert calls[0][1] == {"x-goog-api-key": GOOGLE_KEY}  # a header, never in the address
    assert GOOGLE_KEY not in json.dumps([c[2] for c in calls])
    assert calls[1][2]["pageToken"] == "page-2"
    assert [m["id"] for m in found] == [
        "gemini-9-test-pro",
        "gemini-2.5-flash-test",
        "gemma-test-small",
    ]
    by_id = {m["id"]: m["reasoning"] for m in found}
    assert by_id["gemini-9-test-pro"]["values"] == ["low", "medium", "high"]
    assert by_id["gemini-2.5-flash-test"]["values"] == ["off", "low", "medium", "high"]
    assert by_id["gemma-test-small"] == {"kind": "none", "values": []}  # it does not think
    # Newest first by the version in the id when the list has no dates.
    assert catalog._newest_first(found)[0]["id"] == "gemini-9-test-pro"

    monkeypatch.setattr(requests, "get", lambda *a, **k: Reply({}, 403))
    with pytest.raises(catalog.CatalogError) as refused:
        catalog._google(GOOGLE_KEY)
    assert GOOGLE_KEY not in str(refused.value)


def test_google_thinking_levels_map_to_its_request() -> None:
    spec = {"kind": "effort", "values": ["off", "low", "medium", "high"]}
    assert request_options("google", "gemini-2.5-flash-test", "off", spec) == {
        "reasoning_effort": "none"
    }
    assert request_options("google", "gemini-9-test-pro", "high") == {"reasoning_effort": "high"}
    # A stored level the model does not take falls to the nearest one it does.
    three = {"kind": "effort", "values": ["low", "medium", "high"]}
    assert catalog.resolve(three, "max") == "high" and catalog.resolve(three, "off") == "low"
    assert catalog.resolve({"kind": "effort", "values": ["low", "high"]}, "medium") == "low"


class Http:
    """A fake OpenAI-format server: one scripted answer per call, every request kept."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls: list[dict] = []

    def __call__(self, url, json, headers, timeout):
        self.calls.append({"url": url, "json": json, "headers": headers})
        return Reply(self.answers.pop(0))


def test_google_tool_loop_turn_hands_the_thought_signature_back() -> None:
    signature = {"google": {"thought_signature": "made-up-signature"}}
    first = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": "vibesynergy_today", "arguments": "{}"},
                            "extra_content": signature,
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        # Google leaves thinking out of completion_tokens; total_tokens has it.
        "usage": {"prompt_tokens": 1000, "completion_tokens": 20, "total_tokens": 1500},
    }
    second = {
        "choices": [{"message": {"content": "Rust vandaag."}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1200, "completion_tokens": 10, "total_tokens": 1210},
    }
    http = Http(first, second)
    client = OpenAICompatClient(
        runner_settings.PROVIDER_URLS["google"], GOOGLE_KEY, http=http, provider="google"
    )
    tools = [{"name": "vibesynergy_today", "input_schema": {"type": "object"}}]
    request = {
        "model": "gemini-9-test-pro",
        "max_tokens": 900,
        "system": "Coach.",
        "tools": tools,
        "messages": [{"role": "user", "content": "Go"}],
        **request_options("google", "gemini-9-test-pro", "medium"),
    }
    answer = client.create(request)
    assert answer["stop_reason"] == "tool_use"
    assert answer["usage"]["output_tokens"] == 500  # thinking counted as output
    use = answer["content"][0]
    assert use["type"] == "tool_use" and use["extra_content"] == signature
    request["messages"] += [
        {"role": "assistant", "content": answer["content"]},
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "call-1", "content": "{}"}],
        },
    ]
    done = client.create(request)
    assert done["content"] == [{"type": "text", "text": "Rust vandaag."}]
    sent = http.calls[1]["json"]["messages"]
    assistant = next(m for m in sent if m["role"] == "assistant")
    assert assistant["tool_calls"][0]["extra_content"] == signature
    assert http.calls[0]["url"].endswith("/v1beta/openai/chat/completions")
    assert http.calls[0]["json"]["reasoning_effort"] == "medium"
    assert http.calls[0]["headers"]["Authorization"] == f"Bearer {GOOGLE_KEY}"


def test_google_prices_and_the_dearest_for_an_unknown_model() -> None:
    counts = {"input": 1_000_000, "output": 1_000_000, "cache_write": 0, "cache_read": 0}
    assert pricing.cost_usd(counts, "gemini-3-flash-preview") == pytest.approx(3.50)
    assert pricing.cost_usd(counts, "gemini-unknown-test") == pytest.approx(24.0)


# -- OpenRouter ------------------------------------------------------------------------------

OPENROUTER_LIST = {
    "data": [
        {
            "id": "vendor/thinker-test",
            "name": "Vendor: Thinker Test",
            "created": 1_800_000_000,
            "supported_parameters": ["tools", "reasoning", "max_tokens"],
            "architecture": {"output_modalities": ["text"]},
            "reasoning": {"supported_efforts": ["xhigh", "high", "medium", "low", "minimal"]},
            "pricing": {
                "prompt": "0.000002",
                "completion": "0.00001",
                "input_cache_read": "0.0000002",
            },
        },
        {
            "id": "vendor/always-thinks-test",
            "created": 1_790_000_000,
            "supported_parameters": ["tools", "reasoning"],
            "reasoning": {"supported_efforts": None, "mandatory": True},
            "pricing": {"prompt": "0.000001", "completion": "0.000004"},
        },
        {
            "id": "vendor/plain-test",
            "created": 1_700_000_000,
            "supported_parameters": ["tools"],
            "pricing": {"prompt": "0", "completion": "0"},
        },
        {"id": "vendor/no-tools-test", "supported_parameters": ["max_tokens"]},
        {
            "id": "vendor/image-test",
            "supported_parameters": ["tools"],
            "architecture": {"output_modalities": ["image"]},
        },
    ]
}


def test_openrouter_list_keeps_tool_models_with_levels_and_prices(monkeypatch) -> None:
    import requests

    calls = []

    def get(url, headers, params, timeout, allow_redirects):
        calls.append((url, headers))
        assert allow_redirects is False
        return Reply(OPENROUTER_LIST)

    monkeypatch.setattr(requests, "get", get)
    found = {m["id"]: m for m in catalog._openrouter(OR_KEY)}
    assert calls == [(catalog.OPENROUTER_MODELS, {"Authorization": f"Bearer {OR_KEY}"})]
    assert set(found) == {"vendor/thinker-test", "vendor/always-thinks-test", "vendor/plain-test"}
    # Only the levels on the screen's scale; minimal has no place on it.
    assert found["vendor/thinker-test"]["reasoning"]["values"] == ["low", "medium", "high", "xhigh"]
    always = found["vendor/always-thinks-test"]["reasoning"]["values"]
    assert always == ["low", "medium", "high", "xhigh", "max"]  # no allowlist, never off
    assert found["vendor/plain-test"]["reasoning"] == {"kind": "none", "values": []}
    assert found["vendor/thinker-test"]["price"] == {
        "input": 2.0,
        "output": 10.0,
        "cache_read": 0.2,
        "cache_write": 2.0,
    }


def test_openrouter_tool_loop_turn_carries_reasoning_and_its_cost() -> None:
    details = [{"type": "reasoning.encrypted", "data": "made-up"}]
    first = {
        "choices": [
            {
                "message": {
                    "content": "",
                    "reasoning_details": details,
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": "vibesynergy_today", "arguments": "{}"},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0123},
    }
    second = {
        "choices": [{"message": {"content": "Klaar."}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 5},
    }
    http = Http(first, second)
    listed = {
        "vendor/thinker-test": {"input": 2.0, "output": 10.0, "cache_write": 2.0, "cache_read": 0.2}
    }
    client = OpenAICompatClient(
        runner_settings.PROVIDER_URLS["openrouter"],
        OR_KEY,
        http=http,
        provider="openrouter",
        prices=listed,
    )
    spec = {"kind": "effort", "values": ["off", "low", "medium", "high"]}
    request = {
        "model": "vendor/thinker-test",
        "max_tokens": 900,
        "messages": [{"role": "user", "content": "Go"}],
        **request_options("openrouter", "vendor/thinker-test", "high", spec),
    }
    assert request_options("openrouter", "x", "off", spec) == {"reasoning": {"effort": "none"}}
    answer = client.create(request)
    assert answer["content"][0] == {"type": REASONING_DETAILS, "details": details}
    assert http.calls[0]["json"]["reasoning"] == {"effort": "high"}
    request["messages"] += [
        {"role": "assistant", "content": answer["content"]},
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "call-1", "content": "{}"}],
        },
    ]
    done = client.create(request)
    assistant = next(m for m in http.calls[1]["json"]["messages"] if m["role"] == "assistant")
    assert assistant["reasoning_details"] == details
    # The reported cost counts as it is; without one, the list price.
    first_cost = runner.run_cost(
        "openrouter", client, pricing.tokens(answer["usage"]), "vendor/thinker-test"
    )
    assert first_cost == pytest.approx(0.0123)
    second_cost = runner.run_cost(
        "openrouter", client, pricing.tokens(done["usage"]), "vendor/thinker-test"
    )
    assert second_cost == pytest.approx((120 * 2.0 + 5 * 10.0) / 1_000_000)


def test_a_streamed_answer_keeps_the_signature_and_the_reasoning_details() -> None:
    signature = {"google": {"thought_signature": "c2lnLW1hZGUtdXA="}}
    events = [
        {"choices": [{"delta": {"reasoning_details": [
            {"type": "reasoning.text", "index": 0, "text": "Eerst "}]}}]},
        {"choices": [{"delta": {"reasoning_details": [
            {"type": "reasoning.text", "index": 0, "text": "kijken.", "signature": "s1"}]}}]},
        {"choices": [{"delta": {"tool_calls": [{
            "index": 0, "id": "call_1", "extra_content": signature,
            "function": {"name": "vibesynergy_today", "arguments": "{}"}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}],
         "usage": {"prompt_tokens": 10, "completion_tokens": 3, "cost": 0.001}},
    ]  # fmt: skip
    lines = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"

    class Stream:
        status_code = 200

        def __init__(self):
            self.headers = {"content-type": "text/event-stream"}

        @staticmethod
        def iter_content(chunk_size=None):
            yield lines.encode()

    def post(url, json, headers, timeout, stream=False):
        return Stream()

    client = OpenAICompatClient(
        "https://api.example.test/v1", OR_KEY, http=post, provider="openrouter", streaming=True
    )
    answer = client.stream(
        {"model": "m", "max_tokens": 100, "messages": [{"role": "user", "content": "Hoi"}]},
        lambda _text: None,
    )
    details = [b for b in answer["content"] if b["type"] == REASONING_DETAILS]
    assert details[0]["details"] == [
        {"type": "reasoning.text", "index": 0, "text": "Eerst kijken.", "signature": "s1"}
    ]
    call = next(b for b in answer["content"] if b["type"] == "tool_use")
    assert call["extra_content"] == signature
    assert answer["usage"]["cost_usd"] == pytest.approx(0.001)
    # Both go back with the next turn.
    sent = OpenAICompatClient.to_openai(
        {"model": "m", "messages": [{"role": "assistant", "content": answer["content"]}]}
    )
    assistant = sent["messages"][-1]
    assert assistant["tool_calls"][0]["extra_content"] == signature
    assert assistant["reasoning_details"] == details[0]["details"]


def test_a_key_is_checked_against_its_provider() -> None:
    assert runner_settings.key_fits("openrouter", OR_KEY)
    assert not runner_settings.key_fits("openai", OR_KEY)  # not taken for an OpenAI key
    assert runner_settings.key_fits("openai", "sk-made-up-openai")
    assert runner_settings.key_fits("google", GOOGLE_KEY)


# -- OpenRouter sign-in (OAuth with PKCE that hands out a key) -------------------------------


class FakeOpenRouter:
    """OpenRouter's sign-in: /auth sends the browser back with a code and the state; the key
    endpoint trades code and verifier (S256) for a key. Made-up values only."""

    def __init__(self) -> None:
        self.codes: dict[str, str] = {}  # code -> challenge
        self.exchanges: list[dict] = []
        self.app = Starlette(
            routes=[
                Route("/auth", self.auth),
                Route("/api/v1/auth/keys", self.keys, methods=["POST"]),
            ]
        )

    def client(self):
        return StarletteClient(self.app, base_url=OR_AUTH, follow_redirects=False)

    async def auth(self, request: Request) -> Response:
        q = request.query_params
        assert q["code_challenge_method"] == "S256"
        code = f"code-{len(self.codes) + 1}"
        self.codes[code] = q["code_challenge"]
        back = {"code": code, "state": q["state"]}
        return RedirectResponse(f"{q['callback_url']}?{urlencode(back)}", status_code=302)

    async def keys(self, request: Request) -> Response:
        body = await request.json()
        self.exchanges.append(body)
        challenge = self.codes.pop(body.get("code"), None)
        digest = hashlib.sha256(str(body.get("code_verifier")).encode()).digest()
        made = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        if challenge is None or made != challenge or body.get("code_challenge_method") != "S256":
            return JSONResponse({"error": "invalid code"}, status_code=403)
        return JSONResponse({"key": ISSUED_KEY, "user_id": "made-up-user"})


@pytest.fixture
def openrouter(monkeypatch) -> FakeOpenRouter:
    fake = FakeOpenRouter()
    monkeypatch.setattr(oauth_pkce, "http_client", fake.client)
    return fake


@pytest.fixture
def signin_rt(runtime):
    section = {"authorize_url": f"{OR_AUTH}/auth", "token_url": f"{OR_AUTH}/api/v1/auth/keys"}
    settings = replace(
        runtime.settings,
        server={"public_url": "https://portal.example.test"},
        portal={**runtime.settings.portal, "hosts": ["portal.example.test"]},
        coach_runner={"signin": {"openrouter": section}},
    )
    rt = Runtime.open(settings)
    yield rt
    rt.close()


def _back(fake: FakeOpenRouter, url: str) -> dict[str, str]:
    location = fake.client().get(url).headers["location"]
    return {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


def test_openrouter_sign_in_start_wrong_state_success_and_unlink(
    signin_rt, openrouter, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    rt = signin_rt
    seen: list[str] = []

    def fetch(provider, key, base_url):
        seen.append(key)
        return [{"id": "vendor/thinker-test", "name": "", "created": "", "reasoning": {}}]

    monkeypatch.setattr(catalog, "fetch_models", fetch)
    assert signin.status(rt, "openrouter")["available"] is True
    started = signin.start(rt, "openrouter", session_id="session-a")
    query = parse_qs(urlsplit(started["url"]).query)
    assert started["url"].startswith(f"{OR_AUTH}/auth?")
    assert query["callback_url"] == ["https://portal.example.test/auth/callback"]
    assert query["code_challenge_method"] == ["S256"] and query["state"][0]
    params = _back(openrouter, started["url"])
    # Another session, or a wrong state, is refused; neither uses the key endpoint.
    with pytest.raises(signin.OAuthError) as other:
        signin.complete(rt, params, session_id="session-b")
    assert other.value.code == "state_invalid"
    started = signin.start(rt, "openrouter", session_id="session-a")
    params = _back(openrouter, started["url"])
    with pytest.raises(signin.OAuthError) as wrong:
        signin.complete(rt, {**params, "state": "made-up-state"}, session_id="session-a")
    assert wrong.value.code == "state_invalid" and openrouter.exchanges == []
    assert not signin.linked(rt, "openrouter")
    # The right session and state: the code is traded for a key, kept encrypted.
    catalog.refresh(rt, "openrouter")  # a list from before (none: no key yet)
    started = signin.start(rt, "openrouter", session_id="session-a")
    params = _back(openrouter, started["url"])
    assert signin.complete(rt, params, session_id="session-a") == "openrouter"
    assert signin.linked(rt, "openrouter") and signin.api_key(rt, "openrouter") == ISSUED_KEY
    assert len(openrouter.exchanges) == 1
    assert openrouter.exchanges[0]["code_challenge_method"] == "S256"
    assert catalog.view(rt, "openrouter")["source"] == "none"  # dropped: fetched again
    assert catalog.refresh(rt, "openrouter")["source"] == "provider" and seen[-1] == ISSUED_KEY
    cfg = runner_settings.load(rt)
    assert cfg.linked["openrouter"] and cfg.usable("openrouter")
    client = runner._client(ai_view.runtime(rt), None, "openrouter")
    assert isinstance(client, OpenAICompatClient) and client._key == ISSUED_KEY
    assert getattr(client, "billing", "api") != "plan"  # paid per token, counts toward the cap
    # Never in a page, a log line or the store in plain text.
    page = TestClient(create_portal_app(rt), base_url=REMOTE).get("/api/coach-runner").json()
    assert ISSUED_KEY not in json.dumps(page) and ISSUED_KEY not in caplog.text
    secrets_dir = Path(rt.settings.secrets_dir)
    assert all(
        ISSUED_KEY.encode() not in f.read_bytes() for f in secrets_dir.rglob("*") if f.is_file()
    )
    status = page["data"]["signin"]["openrouter"]
    assert status["linked"] and status["plan"] is False and status["flow"] == "key"
    # Unlink forgets the key and the list fetched with it.
    assert signin.unlink(rt, "openrouter") == {"revoked": False}
    assert not signin.linked(rt, "openrouter") and signin.api_key(rt, "openrouter") is None
    assert catalog.view(rt, "openrouter")["source"] == "none"


def test_openrouter_sign_in_needs_the_portals_https_address(runtime) -> None:
    # An install without an https address of its own: the card says why it cannot start.
    assert signin.status(runtime, "openrouter")["missing"] == "no_https_address"
    with pytest.raises(signin.OAuthError):
        signin.start(runtime, "openrouter", session_id=None)


def test_a_refused_key_exchange_links_nothing(signin_rt, openrouter) -> None:
    started = signin.start(signin_rt, "openrouter", session_id=None)
    params = _back(openrouter, started["url"])
    openrouter.codes.clear()  # the provider no longer knows the code
    with pytest.raises(signin.OAuthError) as refused:
        signin.complete(signin_rt, params, session_id=None)
    assert refused.value.code == "token_failed"
    assert not signin.linked(signin_rt, "openrouter")


# -- no model chosen in code -----------------------------------------------------------------


@pytest.mark.fresh_install
def test_a_new_install_has_no_model_and_says_so(rt, caplog) -> None:
    caplog.set_level(logging.INFO)
    cfg = runner_settings.load(rt)
    assert cfg.models == {"coach": "", "insight": ""}
    for task in runner_settings.TASKS:
        assert not runner_settings.chosen(runner_settings.choice(cfg, task))
    runner_settings.set_api_key(rt, "sk-ant-made-up-key")
    runner_settings.save(rt, {"enabled": True})
    client = TestClient(create_portal_app(rt), base_url=LOCAL)
    page = client.get("/api/coach-runner").json()["data"]
    model_tasks = [t for t in runner_settings.TASKS if t not in runner_settings.CODE_TASKS]
    assert page["unchosen"] == model_tasks
    # A scheduled run skips with one plain line instead of failing, and only once.
    from datetime import date

    day = date(2026, 3, 2)
    first = runner.run(rt, "morning", day.isoformat(), day)
    assert first.status == "skipped" and first.error == runner_settings.NO_MODEL
    row = runner.get_run(rt, "morning", day.isoformat())
    assert row["status"] == "skipped" and row["error"] == runner_settings.NO_MODEL
    again = runner.run(rt, "morning", day.isoformat(), day)
    assert again.status == "skipped"
    assert caplog.text.count("no model is chosen") == 1
    assert chat.unavailable(rt) == "off"
    # Choosing a model for a task ends the state for it.
    runner_settings.save(
        rt, {"tasks": {"morning": {"provider": "anthropic", "model": "claude-made-up-1"}}}
    )
    page = client.get("/api/coach-runner").json()["data"]
    assert page["unchosen"] == [t for t in model_tasks if t != "morning"]
    assert (
        runner_settings.choice(runner_settings.load(rt), "morning")["model"] == "claude-made-up-1"
    )


@pytest.mark.fresh_install
def test_settings_saved_before_the_rule_keep_running_on_what_they_ran_on(rt) -> None:
    # A document as an older version wrote it: switched on, a schedule, one task's own model,
    # and no model chosen anywhere else.
    old = {
        "enabled": True,
        "monthly_cap_usd": 50.0,
        "schedule_version": 2,
        "tasks": {"weekly": {"provider": "openai", "model": "gpt-made-up", "reasoning": "high"}},
    }
    runner_settings.store(rt).set(runner_settings.SETTINGS_DOC, old)
    cfg = runner_settings.load(rt)
    legacy = runner_settings.LEGACY_MODEL
    assert runner_settings.choice(cfg, "morning")["model"] == legacy
    assert runner_settings.choice(cfg, "morning")["provider"] == "anthropic"
    assert runner_settings.choice(cfg, "weekly")["model"] == "gpt-made-up"
    before = {task: runner_settings.choice(cfg, task) for task in runner_settings.TASKS}
    # Saving something else changes nothing that runs, now or later.
    runner_settings.save(rt, {"monthly_cap_usd": 60.0})
    after = runner_settings.load(rt)
    assert {task: runner_settings.choice(after, task) for task in runner_settings.TASKS} == before
    assert "choice_version" not in runner_settings.store(rt).get(runner_settings.SETTINGS_DOC)


# -- usage, stop reasons and streamed tool calls (review of #421) ----------------------------


def _streamed(events: list[dict]):
    """A fake streaming post that answers with ``events`` and keeps the body it was sent."""
    lines = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    sent: list[dict] = []

    class Stream:
        status_code = 200

        def __init__(self):
            self.headers = {"content-type": "text/event-stream"}

        @staticmethod
        def iter_content(chunk_size=None):
            yield lines.encode()

    def post(url, json, headers, timeout, stream=False):
        sent.append(json)
        return Stream()

    return post, sent


QUESTION = {"model": "m", "max_tokens": 100, "messages": [{"role": "user", "content": "Hoi"}]}


@pytest.mark.parametrize("provider", ["openai", "xai", "google", "openrouter"])
def test_a_streamed_call_asks_every_hosted_provider_for_its_usage(provider) -> None:
    post, sent = _streamed([{"choices": [{"delta": {"content": "Ja."}, "finish_reason": "stop"}]}])
    client = OpenAICompatClient(
        "https://api.example.test/v1", "made-up-key", http=post, provider=provider, streaming=True
    )
    client.stream(QUESTION, lambda _text: None)
    assert sent[0]["stream_options"] == {"include_usage": True}


def test_an_answer_without_usage_is_counted_high_never_as_nothing(caplog) -> None:
    caplog.set_level(logging.WARNING)
    post, _ = _streamed(
        [{"choices": [{"delta": {"content": "Rustig aan."}, "finish_reason": "stop"}]}]
    )
    client = OpenAICompatClient(
        "https://api.example.test/v1", "made-up-key", http=post, provider="google", streaming=True
    )
    answer = client.stream(QUESTION, lambda _text: None)
    usage = answer["usage"]
    assert usage["input_tokens"] > 0 and usage["output_tokens"] > 0
    dearest = pricing.dearest()
    assert usage["cost_usd"] == pytest.approx(
        (usage["input_tokens"] * dearest["input"] + usage["output_tokens"] * dearest["output"])
        / 1_000_000
    )
    assert "answered without usage" in caplog.text
    # An answer with usage is left as it is; a local server costs nothing and is not counted.
    post, _ = _streamed(
        [{"choices": [{"delta": {"content": "Ja."}, "finish_reason": "stop"}],
          "usage": {"prompt_tokens": 7, "completion_tokens": 2}}]
    )  # fmt: skip
    reported = OpenAICompatClient(
        "https://api.example.test/v1", "k", http=post, provider="google", streaming=True
    ).stream(QUESTION, lambda _text: None)
    assert reported["usage"] == {
        "input_tokens": 7,
        "output_tokens": 2,
        "cache_read_input_tokens": 0,
    }
    post, _ = _streamed([{"choices": [{"delta": {"content": "Ja."}, "finish_reason": "stop"}]}])
    local = OpenAICompatClient(
        "http://127.0.0.1:1/v1", None, http=post, provider="local", streaming=True
    ).stream(QUESTION, lambda _text: None)
    assert "cost_usd" not in local["usage"]


@pytest.mark.fresh_install
def test_the_cap_stops_a_provider_that_never_reports_usage(rt) -> None:
    from datetime import date

    runner_settings.set_api_key(rt, "sk-ant-made-up-key")
    runner_settings.set_api_key(rt, GOOGLE_KEY, provider="google")
    runner_settings.save(
        rt,
        {
            "enabled": True,
            "monthly_cap_usd": 1,
            "tasks": {"morning": {"provider": "google", "model": "gemini-9-test-pro"}},
        },
    )

    def call(n: int) -> dict:
        return {
            "choices": [
                {
                    "message": {
                        "content": "x"
                        * 120_000,  # about 60k tokens out: past $1 at the dearest price
                        "tool_calls": [
                            {
                                "id": f"call-{n}",
                                "type": "function",
                                "function": {"name": "vibesynergy_thresholds", "arguments": "{}"},
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        }  # and never any usage

    http = Http(*(call(n) for n in range(6)))
    client = OpenAICompatClient(
        runner_settings.PROVIDER_URLS["google"], GOOGLE_KEY, http=http, provider="google"
    )
    day = date(2026, 3, 2)
    result = runner.run(rt, "morning", day.isoformat(), day, client=client)
    assert result.status == "budget" and result.stop == "monthly_cap"
    assert len(http.calls) == 1  # counted high after the first answer: no second call


def test_tool_calls_that_end_on_stop_still_run() -> None:
    body = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": "vibesynergy_today", "arguments": "{}"},
                        }
                    ],
                },
                "finish_reason": "stop",
            }
        ]
    }
    assert OpenAICompatClient.from_openai(body)["stop_reason"] == "tool_use"
    text_only = {"choices": [{"message": {"content": "Klaar."}, "finish_reason": "stop"}]}
    assert OpenAICompatClient.from_openai(text_only)["stop_reason"] == "end_turn"


def test_streamed_parallel_tool_calls_without_index_stay_apart() -> None:
    def piece(**call):
        return {"choices": [{"delta": {"tool_calls": [call]}}]}

    post, _ = _streamed(
        [
            piece(id="call_a", function={"name": "vibesynergy_today", "arguments": '{"a"'}),
            piece(function={"arguments": ": 1}"}),  # no index, no id: goes on call_a
            piece(id="call_b", function={"name": "vibesynergy_week", "arguments": "{}"}),
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}],
             "usage": {"prompt_tokens": 5, "completion_tokens": 5}},
        ]
    )  # fmt: skip
    client = OpenAICompatClient(
        "https://api.example.test/v1", "k", http=post, provider="openrouter", streaming=True
    )
    calls = [
        b for b in client.stream(QUESTION, lambda _t: None)["content"] if b["type"] == "tool_use"
    ]
    assert [(c["id"], c["name"], c["input"]) for c in calls] == [
        ("call_a", "vibesynergy_today", {"a": 1}),
        ("call_b", "vibesynergy_week", {}),
    ]


def test_everything_a_task_reads_first_has_a_name_in_words() -> None:
    from vibesynergy.coach_runner import functions, registry

    page = (STATIC / "js" / "coach_runner_settings.js").read_text(encoding="utf-8")
    names = re.search(r"const CONTEXT_NAMES = \{(.*?)\};", page, re.S)
    base = re.search(r"const BASE_CONTEXT = \[(.*?)\];", page)
    assert names is not None and base is not None
    named = set(re.findall(r"^  (\w+): N\(", names.group(1), re.M))
    named |= set(re.findall(r'"(\w+)"', base.group(1)))
    read = {c for task in registry.TASKS for c in (*task.context, *task.chain)}
    read |= {c for fn in functions.FUNCTIONS.values() for c in fn.context}
    assert not read - named
