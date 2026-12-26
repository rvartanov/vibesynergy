"""Signing in to an AI provider instead of an API key (#399).

Everything runs against a fake provider (``coach_signin_fake``) with made-up ids and tokens;
nothing reaches a real one.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from coach_signin_fake import (
    API,
    AUTH,
    FakeProvider,
    RequestsAdapter,
    Signer,
    completed,
)
from fastapi.testclient import TestClient
from sqlalchemy import select

from vibesynergy import ai_view
from vibesynergy.coach_runner import runner, signin
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import (
    PLAN,
    PLAN_LIMIT,
    SIGNED_OUT,
    SIGNIN_UNREACHABLE,
    AnthropicClient,
    ModelError,
    OpenAIClient,
    ResponsesClient,
)
from vibesynergy.core import oauth_pkce
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log

REMOTE = "https://portal.example.test:8447"
WRITE = {"x-vibesynergy": "portal", "origin": REMOTE}


@pytest.fixture
def fake(monkeypatch) -> FakeProvider:
    provider = FakeProvider()
    monkeypatch.setattr(oauth_pkce, "http_client", provider.client)
    return provider


def _settings(runtime, **signin_sections):
    from coach_signin_fake import signin_config

    sections = {"openai": signin_config(), **signin_sections}
    return replace(
        runtime.settings,
        server={"public_url": "https://portal.example.test"},
        portal={**runtime.settings.portal, "hosts": ["portal.example.test"]},
        coach_runner={"signin": sections},
    )


@pytest.fixture
def rt(runtime):
    rt = Runtime.open(_settings(runtime))
    yield rt
    rt.close()


@pytest.fixture
def portal(rt):
    return TestClient(create_portal_app(rt), base_url=REMOTE)


def _audits(rt, action: str) -> list:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(audit_log).where(audit_log.c.action == action))
        return list(rows.mappings())


CLIENT = signin.OPENAI_DEVICE_CLIENT_ID


def _start(portal) -> dict:
    started = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE
    )
    assert started.status_code == 200, started.text
    return started.json()["data"]


def _poll(portal):
    return portal.post("/api/coach-runner/signin/poll", json={"provider": "openai"}, headers=WRITE)


def _link(portal, fake) -> str:
    """The whole device sign-in: start, the person agrees at the provider, the page polls."""
    started = _start(portal)
    fake.decide(started["code"])
    done = _poll(portal)
    assert done.status_code == 200 and done.json()["data"]["state"] == "linked", done.text
    return done.text


# -- linking (the device code) ---------------------------------------------------------------


def test_start_shows_a_code_and_the_page_waits_then_links(rt, portal, fake, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    started = _start(portal)
    assert started["mode"] == "device" and started["code"].startswith("MADE-")
    assert started["url"] == f"{AUTH}/device" and started["interval"] == 5
    assert 0 < started["expires_in"] <= signin.DEVICE_TTL_S
    # Waiting: the card shows the same code again after a reload.
    waiting = _poll(portal).json()["data"]
    assert waiting == {"state": "waiting"}
    shown = portal.get("/api/coach-runner").json()["data"]["signin"]["openai"]
    assert shown["pending"]["code"] == started["code"] and shown["linked"] is False
    # The person types the code at the provider's page.
    fake.decide(started["code"])
    done = _poll(portal).json()["data"]
    assert done["state"] == "linked"
    assert done["overview"]["signin"]["openai"]["linked"] is True
    assert done["overview"]["signin"]["openai"]["pending"] is None
    assert done["overview"]["api_key_set"] is True
    tokens = runner_settings.store(rt).get("signin_openai")
    assert tokens["client_id"] == CLIENT and tokens["refresh_token"]
    assert tokens["account_id"] == "acct-user-1"
    for text in (
        json.dumps(done),
        portal.get("/api/coach-runner").text,
        caplog.text,
    ):
        assert tokens["access_token"] not in text and tokens["refresh_token"] not in text
    assert _audits(rt, "coach_runner.signin.linked")
    # Nothing is left to poll for.
    assert _poll(portal).json()["data"]["state"] == "linked"


def test_a_refusal_at_the_provider_is_denied_and_does_not_link(rt, portal, fake) -> None:
    started = _start(portal)
    fake.decide(started["code"], "denied")
    refused = _poll(portal)
    assert refused.status_code == 400 and refused.json()["code"] == "denied"
    assert not signin.linked(rt, "openai")
    assert _poll(portal).json()["data"]["state"] == "expired"  # the attempt is gone


def test_an_old_code_expires(rt, portal, fake, monkeypatch) -> None:
    started = _start(portal)
    fake.decide(started["code"])
    later = time.time() + signin.DEVICE_TTL_S + 5
    monkeypatch.setattr(signin.time, "time", lambda: later)
    assert _poll(portal).json()["data"]["state"] == "expired"
    assert not signin.linked(rt, "openai")
    assert portal.get("/api/coach-runner").json()["data"]["signin"]["openai"]["pending"] is None


def test_a_code_belongs_to_the_session_that_started_it(rt, fake) -> None:
    started = signin.start(rt, "openai", session_id="session-a")
    fake.decide(started["code"])
    assert signin.poll(rt, "openai", session_id="session-b") == "expired"
    assert not signin.linked(rt, "openai")
    assert signin.poll(rt, "openai", session_id="session-a") == "linked"


def test_a_code_is_exchanged_once_when_the_page_asks_twice_at_once(rt, fake) -> None:
    started = signin.start(rt, "openai", session_id=None)
    fake.decide(started["code"])
    answers: list[str] = []
    gate = threading.Barrier(4)

    def ask() -> None:
        gate.wait()
        answers.append(signin.poll(rt, "openai", session_id=None))

    threads = [threading.Thread(target=ask) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert sorted(answers) == ["linked"] * 4
    assert len([f for f in fake.token_forms if f["grant_type"] == "authorization_code"]) == 1


def test_the_provider_that_cannot_be_reached_keeps_waiting(rt, fake, monkeypatch) -> None:
    started = signin.start(rt, "openai", session_id=None)
    fake.decide(started["code"])

    class Down:
        def post(self, *args, **kwargs):
            raise httpx2.ConnectError("down")

        def close(self) -> None:
            pass

    assert signin.poll(rt, "openai", session_id=None, client=Down()) == "waiting"
    assert signin.poll(rt, "openai", session_id=None) == "linked"  # and then it works


def test_a_start_the_provider_refuses_is_a_plain_error(rt, portal, fake) -> None:
    fake.app.router.routes[:] = [r for r in fake.app.router.routes if r.path != "/usercode"]
    refused = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE
    )
    assert refused.status_code == 400 and refused.json()["code"] == "token_failed"


def _link_fails(rt, fake, code: str) -> None:
    started = signin.start(rt, "openai", session_id=None)
    fake.decide(started["code"])
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.poll(rt, "openai", session_id=None)
    assert caught.value.code == code
    assert not signin.linked(rt, "openai")


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "app_someone_else"},
        {"iss": "https://elsewhere.example.test"},
        {"exp": 1},
    ],
)
def test_an_id_token_that_does_not_match_is_refused(rt, fake, claims) -> None:
    fake.id_token_claims = claims
    _link_fails(rt, fake, "token_failed")


def test_an_id_token_signed_with_another_key_is_refused(rt, fake) -> None:
    forger = Signer()
    forger.kid = fake.signer.kid  # same key id, other key
    fake.signer.sign = forger.sign
    _link_fails(rt, fake, "token_failed")


def test_an_unsigned_id_token_is_refused(rt, fake) -> None:
    original = fake.signer.sign
    fake.signer.sign = lambda claims: original(claims, alg="none")
    _link_fails(rt, fake, "token_failed")


def test_another_account_signs_in_after_unlink(rt, portal, fake) -> None:
    _link(portal, fake)
    portal.post("/api/coach-runner/signin/unlink", json={"provider": "openai"}, headers=WRITE)
    fake.account = "user-2"
    _link(portal, fake)
    assert runner_settings.store(rt).get("signin_openai")["account_id"] == "acct-user-2"


OLD_SET = {
    "access_token": "made-up-old-access",
    "refresh_token": "made-up-old-refresh",
    "expires_at": time.time() + 3600,
    "client_id": "oaiapp_made_up_old_registration",
    "sub": "user-1",
    "linked_at": "2026-12-01T08:00:00+00:00",
}


def _old_route(rt) -> None:
    store = runner_settings.store(rt)
    store.set("signin_openai", OLD_SET)
    store.set("signin_host", {"id": "urn:uuid:made-up"})
    store.set("signin_openai_client", {"client_id": OLD_SET["client_id"]})


def test_a_token_set_from_the_old_route_is_dropped_and_asks_to_sign_in_again(
    rt, portal, fake
) -> None:
    _old_route(rt)
    store = runner_settings.store(rt)
    shown = portal.get("/api/coach-runner").json()["data"]["signin"]["openai"]
    assert shown["linked"] is False and shown["reauth"] is True
    assert store.get("signin_openai") is None
    assert store.get("signin_host") is None and store.get("signin_openai_client") is None
    assert not signin.linked(rt, "openai")
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.access_token(rt, "openai")
    assert caught.value.code == "reauth"
    assert _audits(rt, "coach_runner.signin.expired")
    # Signing in again clears the note.
    _link(portal, fake)
    shown = portal.get("/api/coach-runner").json()["data"]["signin"]["openai"]
    assert shown["linked"] is True and shown["reauth"] is False


def test_a_run_on_an_old_route_set_is_signed_out_not_stuck(rt, fake) -> None:
    _old_route(rt)
    assert runner.signed_in_client(rt, "openai") is None
    assert runner_settings.store(rt).get("signin_openai") is None


@pytest.mark.parametrize("error", ["invalid_client", "unauthorized_client"])
def test_a_refresh_refused_for_the_client_ends_the_link(rt, portal, fake, error) -> None:
    _link(portal, fake)
    store = runner_settings.store(rt)
    store.set("signin_openai", {**store.get("signin_openai"), "expires_at": 0})
    fake.token_error = (error, 401)
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.access_token(rt, "openai")
    assert caught.value.code == "reauth"
    assert not signin.linked(rt, "openai")


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_busy_provider_while_polling_keeps_waiting(rt, fake, status) -> None:
    started = signin.start(rt, "openai", session_id=None)
    fake.decide(started["code"])

    class Busy:
        def post(self, *args, **kwargs):
            return httpx2.Response(status, headers={"retry-after": "30"}, json={})

        def close(self) -> None:
            pass

    assert signin.poll(rt, "openai", session_id=None, client=Busy()) == "waiting"
    pending = signin.pending_view(rt, "openai")
    assert pending and pending["code"] == started["code"]
    # Within the pause the provider is not asked again, afterwards it is.
    assert signin.poll(rt, "openai", session_id=None) == "waiting"
    later = time.time() + 40
    from unittest import mock

    with mock.patch.object(signin.time, "time", lambda: later):
        assert signin.poll(rt, "openai", session_id=None) == "linked"


def test_the_device_page_address_must_be_https(runtime) -> None:
    from coach_signin_fake import signin_config

    section = {**signin_config(), "device_url": "http://auth.example.test/device"}
    rt = Runtime.open(_settings(runtime, openai=section))
    try:
        assert signin.missing(rt, "openai") == "no_endpoints"
    finally:
        rt.close()


def test_the_redirect_and_paste_routes_for_openai_are_gone(rt, portal) -> None:
    assert portal.post(
        "/api/coach-runner/signin/paste", json={"address": "x"}, headers=WRITE
    ).status_code in (404, 405)
    assert signin.config(rt, "openai")["flow"] == "device"
    assert "authorize_url" not in signin.PROVIDERS["openai"]


def test_the_token_is_refreshed_before_it_expires_and_rotated(rt, portal, fake) -> None:
    _link(portal, fake)
    store = runner_settings.store(rt)
    before = store.get("signin_openai")
    store.set("signin_openai", {**before, "expires_at": time.time() + 30})
    token = signin.access_token(rt, "openai")
    after = store.get("signin_openai")
    assert token == after["access_token"] != before["access_token"]
    assert after["refresh_token"] != before["refresh_token"]
    assert after["client_id"] == CLIENT and after["account_id"] == before["account_id"]
    form = fake.token_forms[-1]
    assert form["grant_type"] == "refresh_token" and form["client_id"] == CLIENT
    assert fake.token_as_json[-1] is True  # OpenAI takes the refresh as JSON
    # A fresh token is handed out as is.
    assert signin.access_token(rt, "openai") == token
    assert signin.status(rt, "openai")["last_used"]


def test_a_refused_refresh_ends_the_link(rt, portal, fake) -> None:
    _link(portal, fake)
    store = runner_settings.store(rt)
    store.set("signin_openai", {**store.get("signin_openai"), "expires_at": 0})
    fake.refresh_tokens.clear()  # the provider no longer knows it
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.access_token(rt, "openai")
    assert caught.value.code == "reauth"
    assert not signin.linked(rt, "openai")
    assert _audits(rt, "coach_runner.signin.expired")


def test_another_refusal_of_the_token_endpoint_keeps_the_link(rt, portal, fake) -> None:
    _link(portal, fake)
    store = runner_settings.store(rt)
    store.set("signin_openai", {**store.get("signin_openai"), "expires_at": 0})
    fake.token_error = ("invalid_request", 400)
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.access_token(rt, "openai")
    assert caught.value.code == "token_failed"
    assert signin.linked(rt, "openai")
    # For a run that is a try-again-later, not "signed out".
    fake.token_error = ("server_error", 500)
    with pytest.raises(ModelError) as failed:
        _responses(rt, fake).create(REQUEST)
    assert str(failed.value) == SIGNIN_UNREACHABLE and failed.value.retry is True
    assert signin.linked(rt, "openai")


def test_six_threads_refreshing_at_once_refresh_once(rt, portal, fake) -> None:
    _link(portal, fake)
    store = runner_settings.store(rt)
    store.set("signin_openai", {**store.get("signin_openai"), "expires_at": 0})
    before = len(fake.token_forms)
    tokens: list[str] = []
    errors: list[BaseException] = []
    gate = threading.Barrier(6)

    def take() -> None:
        try:
            gate.wait()
            tokens.append(signin.access_token(rt, "openai"))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=take) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors
    refreshes = [f for f in fake.token_forms[before:] if f["grant_type"] == "refresh_token"]
    assert len(refreshes) == 1
    assert len(set(tokens)) == 1 and len(tokens) == 6


def test_an_api_address_without_tls_is_refused(runtime) -> None:
    from coach_signin_fake import signin_config

    section = {**signin_config(), "base_url": "http://api.example.test/v1"}
    rt = Runtime.open(_settings(runtime, openai=section))
    try:
        assert signin.missing(rt, "openai") == "no_endpoints"
    finally:
        rt.close()


def test_unlink_revokes_and_switches_off_without_another_way(rt, portal, fake) -> None:
    _link(portal, fake)
    runner_settings.save(rt, {"enabled": True})
    refresh = runner_settings.store(rt).get("signin_openai")["refresh_token"]
    done = portal.post(
        "/api/coach-runner/signin/unlink", json={"provider": "openai"}, headers=WRITE
    ).json()["data"]
    assert fake.revoked == [refresh]
    assert done["unlinked"] == {"provider": "openai", "revoked": True}
    assert done["signin"]["openai"]["linked"] is False and done["enabled"] is False
    assert _audits(rt, "coach_runner.signin.unlinked")[0]["detail"]["revoked"] is True


# -- the model clients -------------------------------------------------------------------------


def test_a_linked_account_wins_over_the_key(rt, portal, fake) -> None:
    runner_settings.set_api_key(rt, "sk-made-up-openai-key", provider="openai")
    assert isinstance(runner._client(ai_view.runtime(rt), None, "openai"), OpenAIClient)
    _link(portal, fake)
    client = runner._client(ai_view.runtime(rt), None, "openai")
    assert isinstance(client, ResponsesClient) and client.billing == PLAN
    counts = {"input": 1_000_000, "output": 1_000_000}
    assert runner.run_cost("openai", client, counts, "model-made-up-1") == 0.0
    assert runner_settings.load(rt).usable("openai")


def test_the_signed_in_client_sends_the_backends_headers_and_plain_tools(rt, portal, fake) -> None:
    _link(portal, fake)
    client = runner._client(ai_view.runtime(rt), None, "openai")
    client._http = RequestsAdapter(fake)
    client.create(REQUEST)
    sent = fake.requests[-1]
    assert sent["tools"][0]["type"] == "function"
    headers = fake.headers[-1]
    assert headers["chatgpt-account-id"] == "acct-user-1" and headers["originator"] == "vibesynergy"


def _responses(rt, fake) -> ResponsesClient:
    return ResponsesClient(API, signin.token_source(rt, "openai"), http=RequestsAdapter(fake))


REQUEST = {
    "model": "model-made-up-1",
    "max_tokens": 1000,
    "system": [{"type": "text", "text": "You are the coach."}],
    "tools": [
        {"name": "vibesynergy_today", "description": "Today.", "input_schema": {"type": "object"}}
    ],
    "reasoning_effort": "medium",
    "messages": [
        {"role": "user", "content": "Hoe gaat het?"},
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "call_1", "name": "vibesynergy_today", "input": {}}
            ],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "ok"}],
        },
    ],
}


def test_the_responses_client_maps_tools_text_and_usage(rt, portal, fake) -> None:
    _link(portal, fake)
    fake.replies = [
        completed(
            "Even kijken.",
            calls=[{"call_id": "call_2", "name": "vibesynergy_today", "arguments": '{"day": "x"}'}],
            inp=500,
            cached=200,
            out=30,
        )
    ]
    seen: list[str] = []
    answer = _responses(rt, fake).stream(REQUEST, seen.append)
    sent = fake.requests[0]
    assert sent["store"] is False and sent["stream"] is True
    assert sent["instructions"] == "You are the coach."
    assert "max_output_tokens" not in sent and "max_tokens" not in sent
    assert sent["reasoning"] == {"effort": "medium"}
    assert sent["tools"][0]["type"] == "namespace"
    assert sent["tools"][0]["tools"][0]["name"] == "vibesynergy_today"
    assert [i.get("type", "message") for i in sent["input"]] == [
        "message",
        "function_call",
        "function_call_output",
    ]
    assert not any(i.get("role") == "system" for i in sent["input"])
    assert seen == ["Even kijken."]
    assert answer["stop_reason"] == "tool_use"
    assert answer["content"][1] == {
        "type": "tool_use",
        "id": "call_2",
        "name": "vibesynergy_today",
        "input": {"day": "x"},
    }
    assert answer["usage"] == {
        "input_tokens": 300,
        "output_tokens": 30,
        "cache_read_input_tokens": 200,
    }


class _Http:
    """One canned answer; keeps what was sent."""

    def __init__(self, status: int = 200, body: dict | None = None, text: str = "") -> None:
        self.status_code, self._body, self.text, self.sent = status, body or {}, text, []

    def __call__(self, url, **kw):
        self.sent.append((url, kw["json"], kw["headers"]))
        return self

    def json(self):
        return self._body

    def iter_content(self, chunk_size=0):
        yield self.text.encode()


def _event(kind: str, **more) -> str:
    return f"data: {json.dumps({'type': kind, **more})}\n\n"


def test_an_openai_key_uses_the_responses_api_for_the_newer_models() -> None:
    done = {"output": [], "usage": {"input_tokens": 10, "output_tokens": 5}}
    http = _Http(text=_event("response.completed", response=done))
    client = OpenAIClient(API, "sk-made-up", cache_key="made-up", http=http)
    assert client.create({**REQUEST, "model": "gpt-6.2-sol"})["usage"]["output_tokens"] == 5
    url, body, headers = http.sent[-1]
    assert url.endswith("/responses") and headers["Authorization"] == "Bearer sk-made-up"
    assert body["tools"][0]["type"] == "function" and body["prompt_cache_key"] == "made-up"
    assert body["reasoning"] == {"effort": "medium"} and client.billing == "api"
    chat = _Http(body={"choices": [{"message": {"content": "Hoi"}}], "usage": {}})
    OpenAIClient(API, "sk-made-up", http=chat).create({**REQUEST, "model": "gpt-5.4"})
    assert chat.sent[-1][0].endswith("/chat/completions")


def test_a_paid_responses_call_never_counts_as_free() -> None:
    request = {**REQUEST, "model": "gpt-6.2-sol"}
    half = _Http(text=_event("response.output_text.delta", delta="Even"))
    client = OpenAIClient(API, "sk-made-up", http=half)
    stopped = client.stream(request, lambda _t: None, lambda: True)
    assert stopped["stop_reason"] == "stopped" and stopped["usage"]["cost_usd"] > 0
    with pytest.raises(ModelError) as broke:  # the stream ends without an answer
        client.create(request)
    assert broke.value.retry and broke.value.cost_unknown and broke.value.usage
    # Failed at the provider halfway: what it reports counts, and without that a high estimate.
    error = {"code": "server_error"}
    for usage, unknown in (({"input_tokens": 70, "output_tokens": 9}, False), (None, True)):
        event = _event("response.failed", response={"error": error, "usage": usage})
        with pytest.raises(ModelError, match="server_error") as failed:
            OpenAIClient(API, "sk-made-up", http=_Http(text=event)).create(request)
        assert failed.value.usage and failed.value.cost_unknown is unknown
        assert unknown or failed.value.usage["output_tokens"] == 9
    refused = _Http(status=401)
    with pytest.raises(ModelError, match="the API key was refused"):
        OpenAIClient(API, "sk-made-up", http=refused).create(request)
    assert len(refused.sent) == 1  # a key has nothing to refresh


def test_a_refused_token_is_refreshed_once(rt, portal, fake) -> None:
    _link(portal, fake)
    adapter = RequestsAdapter(fake)
    client = ResponsesClient(API, signin.token_source(rt, "openai"), http=adapter)
    assert client.create(REQUEST)["stop_reason"] == "end_turn"
    fake.access_tokens = set()  # the provider dropped the token early
    fake.replies = [completed("Weer goed.")]
    # The refresh hands out a new access token, which the fake accepts again.
    answer = client.create(REQUEST)
    assert answer["content"] == [{"type": "text", "text": "Weer goed."}]
    assert fake.token_forms[-1]["grant_type"] == "refresh_token"
    # The refused answer was closed before the retry; no call follows a redirect.
    assert [r.status_code for r in adapter.replies] == [200, 401, 200]
    assert all(r.closed for r in adapter.replies)
    assert all(call["allow_redirects"] is False for call in adapter.calls)


def test_an_endless_event_line_is_cut_off(rt, portal, fake, monkeypatch) -> None:
    _link(portal, fake)
    monkeypatch.setattr(ResponsesClient, "MAX_LINE", 64)
    fake.replies = [completed("x" * 500)]
    with pytest.raises(ModelError) as caught:
        _responses(rt, fake).create(REQUEST)
    assert caught.value.retry is True


def test_a_stream_past_its_deadline_is_cut_off(rt, portal, fake, monkeypatch) -> None:
    _link(portal, fake)
    monkeypatch.setattr(ResponsesClient, "DEADLINE_S", -1.0)
    with pytest.raises(ModelError) as caught:
        _responses(rt, fake).create(REQUEST)
    assert caught.value.retry is True


def test_the_plan_limit_mid_stream_is_a_plain_message(rt, portal, fake) -> None:
    _link(portal, fake)
    fake.replies = [
        [
            {"type": "response.output_text.delta", "delta": "Eh"},
            {
                "type": "response.failed",
                "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}},
            },
        ]
    ]
    with pytest.raises(ModelError) as caught:
        _responses(rt, fake).create(REQUEST)
    assert str(caught.value) == PLAN_LIMIT and caught.value.retry is False


def test_a_field_the_plan_path_does_not_take_is_left_out(rt, portal, fake) -> None:
    from starlette.responses import JSONResponse

    _link(portal, fake)
    fake.replies = [
        JSONResponse(
            {
                "error": {
                    "code": "subscription_sharing_unsupported_capability",
                    "param": "reasoning",
                }
            },
            status_code=400,
        ),
        completed("Klaar."),
    ]
    answer = _responses(rt, fake).create(REQUEST)
    assert answer["content"][0]["text"] == "Klaar."
    assert "reasoning" in fake.requests[0] and "reasoning" not in fake.requests[1]


def test_no_link_is_a_plain_message(rt, fake) -> None:
    with pytest.raises(ModelError) as caught:
        _responses(rt, fake).create(REQUEST)
    assert str(caught.value) == SIGNED_OUT


def test_the_linked_account_lists_its_own_models(rt, portal, fake, monkeypatch) -> None:
    from vibesynergy.coach_runner import catalog

    _link(portal, fake)
    adapter = TestClient(fake.app, base_url=API)

    def get(url, headers=None, timeout=None, params=None, allow_redirects=True):
        assert allow_redirects is False  # the token goes to this address only
        return adapter.get(url, headers=headers, params=params)

    import requests

    monkeypatch.setattr(requests, "get", get)
    view = catalog.refresh(rt, "openai")
    assert [m["id"] for m in view["models"]] == ["model-made-up-1"]
    assert view["error"] is None
    call = fake.model_calls[-1]
    assert call["headers"]["chatgpt-account-id"] == "acct-user-1"
    assert call["headers"]["originator"] == "vibesynergy"
    assert call["query"] == {"client_version": "0.157.1"}


# -- Anthropic: only with an installer's own registration ---------------------------------------


def test_anthropic_sign_in_needs_the_installers_registration(rt, portal) -> None:
    status = portal.get("/api/coach-runner").json()["data"]["signin"]["anthropic"]
    assert status == {**status, "available": False, "missing": "no_client_id", "linked": False}
    refused = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "anthropic"}, headers=WRITE
    )
    assert refused.status_code == 400


def test_anthropic_with_a_registration_uses_the_portal_callback_and_a_bearer_token(
    runtime, fake, monkeypatch
) -> None:
    section = {
        "client_id": "made-up-client",
        "authorize_url": f"{AUTH}/authorize",
        "token_url": f"{AUTH}/token",
        "issuer": AUTH,
        "scopes": "inference",
    }
    rt = Runtime.open(_settings(runtime, anthropic=section))
    try:
        from vibesynergy.portal.hosts import canonical_url

        own = canonical_url(rt.settings)
        started = signin.start(rt, "anthropic", session_id=None)
        assert started["mode"] == "redirect"
        query = parse_qs(urlsplit(started["url"]).query)
        assert query["client_id"] == ["made-up-client"]
        assert query["redirect_uri"] == [f"{own}/auth/callback"]
        assert "ext_agent_host_id" not in query
        back = fake.client().get(started["url"]).headers["location"]
        params = {k: v[0] for k, v in parse_qs(urlsplit(back).query).items()}
        signin.complete(rt, params, session_id=None)
        made: dict = {}

        class FakeSdk:
            def __init__(self, **kwargs) -> None:
                made.update(kwargs)

        import anthropic

        monkeypatch.setattr(anthropic, "Anthropic", FakeSdk)
        client = runner._client(ai_view.runtime(rt), None, "anthropic")
        assert isinstance(client, AnthropicClient) and client.billing == PLAN
        assert made["auth_token"] in fake.access_tokens and made["api_key"] is None
    finally:
        rt.close()


# -- with the portal login on ---------------------------------------------------------------------


def _session(rt, account: dict) -> tuple[str, str]:
    """A signed-in session of the made-up account: (cookie value, session id)."""
    token = auth.new_session(rt.engine, account["id"], mfa_ok=True)
    found = auth.session(rt.engine, token)
    assert found is not None
    return token, found.id


@pytest.mark.auth
def test_with_the_login_on_only_the_starting_session_polls(rt, fake) -> None:
    account = auth.create_account(rt.engine, "athlete@example.test")
    mine, my_id = _session(rt, account)
    other, _ = _session(rt, account)
    portal = TestClient(create_portal_app(rt), base_url=REMOTE)
    portal.cookies.set("vs_session", mine)
    started = _start(portal)
    fake.decide(started["code"])
    portal.cookies.set("vs_session", other)
    assert _poll(portal).json()["data"]["state"] == "expired"  # not its sign-in
    assert not signin.linked(rt, "openai")
    portal.cookies.set("vs_session", mine)
    assert _poll(portal).json()["data"]["state"] == "linked"
    assert my_id


# -- where the routes are not --------------------------------------------------------------------


def test_share_mode_has_no_sign_in_routes(rt) -> None:
    shared = TestClient(create_portal_app(rt, share_mode=True), base_url=REMOTE)
    assert shared.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE
    ).status_code in (403, 404)
    assert shared.post(
        "/api/coach-runner/signin/poll", json={"provider": "openai"}, headers=WRITE
    ).status_code in (403, 404)
    assert shared.get("/auth/callback?code=x&state=y").status_code in (403, 404)


def test_a_write_without_the_portal_header_is_refused(portal) -> None:
    refused = portal.post(
        "/api/coach-runner/signin/start",
        json={"provider": "openai"},
        headers={"origin": "https://evil.example.test"},
    )
    assert refused.status_code == 403
