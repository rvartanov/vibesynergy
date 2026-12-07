"""Signing in to an AI provider instead of an API key (#399).

Everything runs against a fake provider (``coach_signin_fake``) with made-up ids and tokens;
nothing reaches a real one.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from coach_signin_fake import (
    API,
    AUTH,
    ISSUED,
    FakeProvider,
    RequestsAdapter,
    Signer,
    completed,
)
from fastapi.testclient import TestClient
from sqlalchemy import select

from vibesynergy.coach_runner import runner, signin
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import (
    PLAN,
    PLAN_LIMIT,
    SIGNED_OUT,
    SIGNIN_UNREACHABLE,
    AnthropicClient,
    ModelError,
    OpenAICompatClient,
    ResponsesClient,
)
from vibesynergy.core import oauth_pkce
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log

REMOTE = "https://portal.example.test:8447"
LOOPBACK = "http://127.0.0.1:8447"
WRITE = {"x-vibesynergy": "portal", "origin": REMOTE}
CALLBACK = "http://127.0.0.1:8447/auth/callback"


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


def _sign_in(fake: FakeProvider, url: str) -> str:
    """Let the fake sign-in agree; the address the browser lands on."""
    back = fake.client().get(url).headers["location"]
    assert back.startswith(CALLBACK + "?")
    return back


def _audits(rt, action: str) -> list:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(audit_log).where(audit_log.c.action == action))
        return list(rows.mappings())


def _link(portal, fake) -> str:
    started = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE
    )
    assert started.status_code == 200, started.text
    landed = _sign_in(fake, started.json()["data"]["url"])
    done = portal.post("/api/coach-runner/signin/paste", json={"address": landed}, headers=WRITE)
    assert done.status_code == 200, done.text
    return done.text


# -- linking --------------------------------------------------------------------------------


def test_linking_registers_once_and_never_shows_a_token(rt, portal, fake, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    started = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE
    ).json()["data"]
    # The portal runs on another address than the loopback callback: paste the address.
    assert started["mode"] == "paste"
    url = urlsplit(started["url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{AUTH}/authorize"
    query = parse_qs(url.query)
    assert query["client_id"] == ["dynamic_agent_client"]
    assert query["redirect_uri"] == [CALLBACK]
    assert query["code_challenge_method"] == ["S256"] and query["code_challenge"][0]
    assert query["agent_name_hint"] == ["VibeSynergy"]
    assert query["ext_agent_host_id"][0].startswith("urn:uuid:")
    assert "chatgpt.tokens.use.direct" in query["scope"][0].split()
    page = portal.post(
        "/api/coach-runner/signin/paste",
        json={"address": _sign_in(fake, started["url"])},
        headers=WRITE,
    )
    data = page.json()["data"]
    assert data["signin"]["openai"]["linked"] is True and data["api_key_set"] is True
    tokens = runner_settings.store(rt).get("signin_openai")
    assert tokens["client_id"] == ISSUED and tokens["refresh_token"]
    for text in (page.text, portal.get("/api/coach-runner").text, caplog.text):
        assert tokens["access_token"] not in text and tokens["refresh_token"] not in text
        assert ISSUED not in text
    assert _audits(rt, "coach_runner.signin.linked")
    # The issued client id is reused: no second registration.
    again = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE
    ).json()["data"]
    query = parse_qs(urlsplit(again["url"]).query)
    assert query["client_id"] == [ISSUED] and "agent_name_hint" not in query
    assert (
        query["ext_agent_host_id"] == parse_qs(urlsplit(started["url"]).query)["ext_agent_host_id"]
    )


def test_on_the_loopback_address_the_callback_comes_back_by_itself(rt, fake) -> None:
    portal = TestClient(create_portal_app(rt), base_url=LOOPBACK)
    headers = {"x-vibesynergy": "portal", "origin": LOOPBACK}
    started = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=headers
    ).json()["data"]
    assert started["mode"] == "auto"
    landed = _sign_in(fake, started["url"])
    back = portal.get(landed.removeprefix(LOOPBACK), follow_redirects=False)
    assert back.status_code == 303
    assert back.headers["location"] == "/#/coach/settings?signin=ok"
    assert signin.linked(rt, "openai")


def test_a_callback_with_another_state_is_refused(rt, fake) -> None:
    portal = TestClient(create_portal_app(rt), base_url=LOOPBACK)
    headers = {"x-vibesynergy": "portal", "origin": LOOPBACK}
    started = portal.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=headers
    ).json()["data"]
    landed = _sign_in(fake, started["url"])
    forged = landed.replace("state=", "state=x")
    back = portal.get(forged.removeprefix(LOOPBACK), follow_redirects=False)
    assert back.headers["location"].endswith("signin=state_invalid")
    assert not signin.linked(rt, "openai")
    # The attempt is used up: the real answer no longer works either (one use).
    back = portal.get(landed.removeprefix(LOOPBACK), follow_redirects=False)
    assert back.headers["location"].endswith("signin=state_invalid")
    assert not signin.linked(rt, "openai")


def test_a_sign_in_belongs_to_the_session_that_started_it(rt, fake) -> None:
    started = signin.start(rt, "openai", session_id="session-a", page_origin=REMOTE)
    landed = _sign_in(fake, started["url"])
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.paste(rt, landed, session_id="session-b")
    assert caught.value.code == "state_invalid"
    assert not signin.linked(rt, "openai")


def test_an_old_attempt_expires(rt, fake, monkeypatch) -> None:
    started = signin.start(rt, "openai", session_id=None, page_origin=REMOTE)
    landed = _sign_in(fake, started["url"])
    later = time.time() + oauth_pkce.LOGIN_TTL_S + 5
    monkeypatch.setattr(oauth_pkce.time, "time", lambda: later)
    with pytest.raises(oauth_pkce.OAuthError):
        signin.paste(rt, landed, session_id=None)


def test_a_refused_plan_permission_does_not_link(rt, fake) -> None:
    fake.grant_scope = "openid profile email offline_access"
    started = signin.start(rt, "openai", session_id=None, page_origin=REMOTE)
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.paste(rt, _sign_in(fake, started["url"]), session_id=None)
    assert caught.value.code == "no_plan"
    assert not signin.linked(rt, "openai")


def _paste_fails(rt, fake, code: str) -> None:
    started = signin.start(rt, "openai", session_id=None, page_origin=REMOTE)
    with pytest.raises(oauth_pkce.OAuthError) as caught:
        signin.paste(rt, _sign_in(fake, started["url"]), session_id=None)
    assert caught.value.code == code
    assert not signin.linked(rt, "openai")


def test_another_account_signs_in_after_unlink(rt, portal, fake) -> None:
    _link(portal, fake)
    portal.post("/api/coach-runner/signin/unlink", json={"provider": "openai"}, headers=WRITE)
    fake.account = "user-2"
    started = signin.start(rt, "openai", session_id=None, page_origin=REMOTE)
    # The kept registration went with the unlink: this sign-in registers again.
    assert parse_qs(urlsplit(started["url"]).query)["client_id"] == ["dynamic_agent_client"]
    signin.paste(rt, _sign_in(fake, started["url"]), session_id=None)
    tokens = runner_settings.store(rt).get("signin_openai")
    assert tokens["sub"] == "user-2" and tokens["client_id"] == fake.registrations["user-2"]
    assert tokens["client_id"] != ISSUED


def test_another_account_without_unlink_registers_on_the_next_try(rt, portal, fake) -> None:
    _link(portal, fake)
    store = runner_settings.store(rt)
    store.delete("signin_openai")  # signed out at the provider's side, say
    fake.account = "user-2"
    _paste_fails(rt, fake, "state_invalid")  # came back for user-2's own registration
    started = signin.start(rt, "openai", session_id=None, page_origin=REMOTE)
    assert parse_qs(urlsplit(started["url"]).query)["client_id"] == ["dynamic_agent_client"]
    signin.paste(rt, _sign_in(fake, started["url"]), session_id=None)
    assert store.get("signin_openai")["sub"] == "user-2"


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": None},  # no nonce at all
        {"nonce": "another-attempt"},
        {"aud": "oaiapp_someone_else"},
        {"iss": "https://elsewhere.example.test"},
        {"exp": 1},
    ],
)
def test_an_id_token_that_does_not_match_is_refused(rt, fake, claims) -> None:
    fake.id_token_claims = claims
    _paste_fails(rt, fake, "token_failed")


def test_an_id_token_signed_with_another_key_is_refused(rt, fake) -> None:
    forger = Signer()
    forger.kid = fake.signer.kid  # same key id, other key
    fake.signer.sign = forger.sign
    _paste_fails(rt, fake, "token_failed")


def test_an_unsigned_id_token_is_refused(rt, fake) -> None:
    original = fake.signer.sign
    fake.signer.sign = lambda claims: original(claims, alg="none")
    _paste_fails(rt, fake, "token_failed")


def test_a_pasted_address_must_be_the_callback(rt, portal, fake) -> None:
    portal.post("/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE)
    refused = portal.post(
        "/api/coach-runner/signin/paste",
        json={"address": "https://elsewhere.example.test/?code=x&state=y"},
        headers=WRITE,
    )
    assert refused.status_code == 400
    assert "address" in refused.json()["error"]


# -- tokens ----------------------------------------------------------------------------------


def test_the_token_is_refreshed_before_it_expires_and_rotated(rt, portal, fake) -> None:
    _link(portal, fake)
    store = runner_settings.store(rt)
    before = store.get("signin_openai")
    store.set("signin_openai", {**before, "expires_at": time.time() + 30})
    token = signin.access_token(rt, "openai")
    after = store.get("signin_openai")
    assert token == after["access_token"] != before["access_token"]
    assert after["refresh_token"] != before["refresh_token"]
    assert after["client_id"] == ISSUED
    form = fake.token_forms[-1]
    assert form["grant_type"] == "refresh_token" and form["client_id"] == ISSUED
    assert form["resource"] == "https://api.openai.com/v1"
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
    assert isinstance(runner._client(rt, None, "openai"), OpenAICompatClient)
    _link(portal, fake)
    client = runner._client(rt, None, "openai")
    assert isinstance(client, ResponsesClient) and client.billing == PLAN
    counts = {"input": 1_000_000, "output": 1_000_000}
    assert runner.run_cost("openai", client, counts, "model-made-up-1") == 0.0
    assert runner_settings.load(rt).usable("openai")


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

    def get(url, headers=None, timeout=None):
        return adapter.get(url, headers=headers)

    import requests

    monkeypatch.setattr(requests, "get", get)
    view = catalog.refresh(rt, "openai")
    assert [m["id"] for m in view["models"]] == ["model-made-up-1"]
    assert view["error"] is None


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
        started = signin.start(rt, "anthropic", session_id=None, page_origin=own)
        assert started["mode"] == "auto"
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
        client = runner._client(rt, None, "anthropic")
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
def test_with_the_login_on_only_the_starting_session_completes(rt, fake) -> None:
    account = auth.create_account(rt.engine, "athlete@example.test")
    mine, my_id = _session(rt, account)
    other, _ = _session(rt, account)
    started = signin.start(rt, "openai", session_id=my_id, page_origin=LOOPBACK)
    landed = _sign_in(fake, started["url"]).removeprefix(LOOPBACK)
    portal = TestClient(create_portal_app(rt), base_url=LOOPBACK)
    # No session: refused, and the attempt is still there.
    back = portal.get(landed, follow_redirects=False)
    assert back.headers["location"].endswith("signin=state_invalid")
    # Another session: refused, and the attempt is still there.
    portal.cookies.set("vs_session", other)
    back = portal.get(landed, follow_redirects=False)
    assert back.headers["location"].endswith("signin=state_invalid")
    assert not signin.linked(rt, "openai")
    # The session that started it completes it.
    portal.cookies.set("vs_session", mine)
    back = portal.get(landed, follow_redirects=False)
    assert back.headers["location"].endswith("signin=ok")
    assert signin.linked(rt, "openai")


# -- where the routes are not --------------------------------------------------------------------


def test_share_mode_has_no_sign_in_routes(rt) -> None:
    shared = TestClient(create_portal_app(rt, share_mode=True), base_url=REMOTE)
    assert shared.post(
        "/api/coach-runner/signin/start", json={"provider": "openai"}, headers=WRITE
    ).status_code in (403, 404)
    assert shared.get("/auth/callback?code=x&state=y").status_code in (403, 404)


def test_a_write_without_the_portal_header_is_refused(portal) -> None:
    refused = portal.post(
        "/api/coach-runner/signin/start",
        json={"provider": "openai"},
        headers={"origin": "https://evil.example.test"},
    )
    assert refused.status_code == 403
