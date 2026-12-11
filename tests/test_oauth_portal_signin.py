"""Approving an MCP app with the portal account instead of a passphrase (#298).

Made-up account only. The approve page reuses the portal sign-in: password, link by mail,
second factor and the same brake on failed attempts.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select
from test_oauth import (
    HOST,
    PASSPHRASE,
    REDIRECT_HTTPS,
    _authorize,
    _pkce,
    _register,
    _request_id,
)

from vibesynergy.query import auth
from vibesynergy.store.schema import audit_log

pytest_plugins = ["test_oauth"]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"
_CODE_INPUT = re.compile(r'<label>Code<br><input readonly[^>]*value="([^"]+)"')
_CSRF = re.compile(r'name=csrf value="([^"]+)"')


@pytest.fixture
def mail(monkeypatch):
    from vibesynergy import mailer

    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mailer, "configured", lambda settings: True)
    monkeypatch.setattr(
        mailer,
        "send",
        lambda settings, to, subject, body, html=None: sent.append((to, subject, body)),
    )
    return sent


@pytest.fixture
def account(setup):
    rt, _ = setup
    acc = auth.create_account(rt.engine, EMAIL)
    auth.set_password(rt.engine, acc["id"], GOOD)
    return acc


def _start(client) -> tuple[str, str, str]:
    client_id = _register(client, name="Test coach")
    verifier, challenge = _pkce()
    request_id = _request_id(_authorize(client, client_id, challenge))
    return client_id, verifier, request_id


def _page(client, request_id: str):
    return client.get(f"/vibesynergy/approve?request={request_id}")


def _post(client, request_id: str, **data):
    return client.post("/vibesynergy/approve", data={"request": request_id, **data})


def _sign_in(client, request_id: str, password: str = GOOD):
    return _post(client, request_id, action="signin", email=EMAIL, password=password)


def _confirm(client, request_id: str, csrf: str | None = None):
    if csrf is None:
        match = _CSRF.search(_page(client, request_id).text)
        assert match, "no confirm step"
        csrf = match.group(1)
    return _post(client, request_id, action="approve", csrf=csrf)


def _exchange(client, client_id: str, verifier: str, code: str):
    return client.post(
        "/vibesynergy/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_HTTPS,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )


def _audit_actions(rt) -> list[tuple[str, dict]]:
    with rt.engine.connect() as conn:
        return [(r.action, r.detail or {}) for r in conn.execute(select(audit_log))]


def test_signed_in_browser_only_confirms(setup, account, mail) -> None:
    rt, client = setup
    token = auth.new_session(rt.engine, account["id"], mfa_ok=True)
    client.cookies.set("vs_session", token)
    client_id, verifier, request_id = _start(client)
    page = _page(client, request_id)
    assert page.status_code == 200
    assert "Test coach" in page.text and "type=checkbox name=scope" in page.text
    assert "password" not in page.text.lower()  # no credentials typed again
    assert "passphrase" not in page.text.lower()
    reply = _confirm(client, request_id)
    assert reply.status_code == 200 and "Approved" in reply.text
    code = _CODE_INPUT.search(reply.text).group(1)
    assert _exchange(client, client_id, verifier, code).status_code == 200
    approved = [d for a, d in _audit_actions(rt) if a == "oauth.approved"]
    assert approved and approved[-1]["by"] == "account"


def test_sign_in_with_password_then_confirm(setup, account, mail) -> None:
    rt, client = setup
    client_id, verifier, request_id = _start(client)
    page = _page(client, request_id)
    assert "name=email" in page.text and "name=password" in page.text
    assert "name=passphrase" not in page.text  # an account exists: no passphrase
    assert "script-src 'nonce-" in page.headers["content-security-policy"]
    reply = _sign_in(client, request_id)
    assert reply.status_code == 303
    assert reply.headers["location"] == f"approve?request={request_id}"
    cookie = reply.headers["set-cookie"].lower()
    assert "vs_session=" in cookie and "httponly" in cookie and "secure" in cookie
    reply = _confirm(client, request_id)
    assert "Approved" in reply.text
    code = _CODE_INPUT.search(reply.text).group(1)
    assert _exchange(client, client_id, verifier, code).status_code == 200
    assert ("auth.login", {"client": "testclient"}) in _audit_actions(rt)


def test_sign_in_rotates_the_session(setup, account, mail) -> None:
    rt, client = setup
    planted = auth.new_session(rt.engine, account["id"], mfa_ok=False)
    client.cookies.set("vs_session", planted)
    _, _, request_id = _start(client)
    assert "name=code" in _page(client, request_id).text  # a waiting session: the code step
    client.cookies.clear()
    client.cookies.set("vs_session", planted)
    reply = _post(client, request_id, action="deny")  # deny needs no sign-in
    assert "Access denied" in reply.text
    _, _, request_id = _start(client)
    client.cookies.clear()
    client.cookies.set("vs_session", planted)
    reply = _sign_in(client, request_id)
    new = reply.cookies.get("vs_session")
    assert new and new != planted
    assert auth.session(rt.engine, planted) is None  # the brought session is ended
    assert auth.session(rt.engine, new).mfa_ok


def test_sign_in_with_second_factor(setup, account, mail) -> None:
    rt, client = setup
    auth.set_mail_mfa(rt.engine, rt.settings, account["id"], True)
    _, _, request_id = _start(client)
    reply = _sign_in(client, request_id)
    assert reply.status_code == 303
    page = _page(client, request_id)
    assert "name=code" in page.text and "We mailed you a code" in page.text
    assert "name=csrf" not in page.text  # not signed in yet
    code = re.search(r"Your code: (\d{6})", mail[-1][2]).group(1)
    wrong = _post(client, request_id, action="code", code="000000" if code != "000000" else "1")
    assert wrong.status_code == 401 and "That code is not right." in wrong.text
    assert _post(client, request_id, action="code", code=code).status_code == 303
    reply = _confirm(client, request_id)
    assert "Approved" in reply.text


def test_sign_in_with_a_link_by_mail(setup, account, mail) -> None:
    _, client = setup
    _, _, request_id = _start(client)
    reply = _post(client, request_id, action="link", email=EMAIL)
    assert "a link is on its way" in reply.text
    body = mail[-1][2]
    link = body.split("\n\n")[1].strip()
    assert link.startswith(f"{HOST}/vibesynergy/approve?request={request_id}#link=")
    token = link.split("#link=", 1)[1]
    # The page posts the token from "#" (never in a log); here the test posts it.
    reply = _post(client, request_id, action="link_use", token=token)
    assert reply.status_code == 303
    assert "Approved" in _confirm(client, request_id).text
    _, _, again = _start(client)
    client.cookies.clear()
    used = _post(client, again, action="link_use", token=token)
    assert used.status_code == 401 and "expired or was used" in used.text


def test_unknown_address_gets_no_link_and_the_same_answer(setup, account, mail) -> None:
    _, client = setup
    _, _, request_id = _start(client)
    reply = _post(client, request_id, action="link", email="someone@example.org")
    assert "a link is on its way" in reply.text and mail == []


def test_failed_attempts_share_the_portal_limit(setup, account, mail) -> None:
    rt, client = setup
    _, _, request_id = _start(client)
    for _ in range(auth.MAX_FAILURES_EMAIL):
        reply = _sign_in(client, request_id, password="wrong-wrong-wrong")
        assert reply.status_code in (401, 429)
    # The same counter as /login: the portal's own check now refuses this address too.
    assert auth.locked(rt.engine, EMAIL, "elsewhere")
    reply = _sign_in(client, request_id)  # even the right password waits
    assert reply.status_code == 429 and "Too many attempts" in reply.text
    actions = _audit_actions(rt)
    assert any(a == "auth.login" and True for a, _ in actions)
    assert any(a == "oauth.denied" and d.get("reason") == "sign-in refused" for a, d in actions)


def test_portal_failures_count_on_the_approve_page(setup, account, mail) -> None:
    rt, client = setup
    for _ in range(auth.MAX_FAILURES_EMAIL):
        auth.note_attempt(rt.engine, EMAIL, "testclient", ok=False)
    _, _, request_id = _start(client)
    reply = _sign_in(client, request_id)
    assert reply.status_code == 429


def test_confirm_without_or_with_a_wrong_csrf_token_is_refused(setup, account, mail) -> None:
    rt, client = setup
    client.cookies.set("vs_session", auth.new_session(rt.engine, account["id"], mfa_ok=True))
    _, _, request_id = _start(client)
    for csrf in ("", "0" * 64, "é" * 64):
        reply = _confirm(client, request_id, csrf=csrf)
        assert reply.status_code == 403 and "Approved" not in reply.text
    # A token of another session does not fit this one.
    other = auth.new_session(rt.engine, account["id"], mfa_ok=True)
    from vibesynergy.api.oauth import _csrf

    assert _confirm(client, request_id, csrf=_csrf(other, request_id)).status_code == 403
    assert any(d.get("reason") == "csrf" for a, d in _audit_actions(rt) if a == "oauth.denied")
    assert "Approved" in _confirm(client, request_id).text  # the real one still works


def test_confirm_without_a_session_is_refused(setup, account, mail) -> None:
    _, client = setup
    _, _, request_id = _start(client)
    reply = _post(client, request_id, action="approve", csrf="x", passphrase=PASSPHRASE)
    assert reply.status_code == 401 and "Approved" not in reply.text


def test_passphrase_is_refused_once_an_account_exists(setup, account) -> None:
    _, client = setup
    _, _, request_id = _start(client)
    reply = _post(client, request_id, action="approve", passphrase=PASSPHRASE)
    assert "Approved" not in reply.text


def test_passphrase_fallback_without_an_account(setup) -> None:
    _, client = setup
    _, _, request_id = _start(client)
    page = _page(client, request_id)
    assert "name=passphrase" in page.text and "name=email" not in page.text
    reply = _post(client, request_id, action="approve", passphrase=PASSPHRASE)
    assert "Approved" in reply.text


def test_tokens_from_before_the_account_keep_working(setup) -> None:
    rt, client = setup
    from test_oauth import INIT, MCP_HEADERS, _login

    tokens = _login(client)  # approved with the passphrase, before any account
    acc = auth.create_account(rt.engine, EMAIL)
    auth.set_password(rt.engine, acc["id"], GOOD)
    bearer = {**MCP_HEADERS, "authorization": f"Bearer {tokens['access_token']}"}
    assert client.post("/vibesynergy/mcp", json=INIT, headers=bearer).status_code == 200
    refreshed = client.post(
        "/vibesynergy/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
        },
    )
    assert refreshed.status_code == 200, refreshed.text


def test_no_account_and_no_passphrase_says_how(setup) -> None:
    rt, client = setup
    from test_oauth import mark_approved

    from vibesynergy.core.secrets import SecretStore

    SecretStore(rt.settings.secrets_dir, "mcp").delete("passphrase")
    client_id = _register(client)
    mark_approved(rt.engine, client_id)  # error redirects go only to an approved app
    _, challenge = _pkce()
    reply = client.get(
        "/vibesynergy/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT_HTTPS,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "s",
            "resource": f"{HOST}/vibesynergy/mcp",
        },
    )
    assert reply.status_code == 302
    assert "temporarily_unavailable" in reply.headers["location"]
    assert "portal+account" in reply.headers["location"]


def test_dutch_sign_in_step(setup, account) -> None:
    _, client = setup
    _, _, request_id = _start(client)
    page = client.get(
        f"/vibesynergy/approve?request={request_id}", headers={"Accept-Language": "nl"}
    )
    assert "Log in met je VibeSynergy-account om verder te gaan." in page.text
    assert "E-mailadres" in page.text and "Wachtwoord" in page.text


def test_settings_token_is_confirmed_with_the_portal_password(runtime) -> None:
    """With an account, Settings asks its password for a new token, not the passphrase."""
    from test_coach_apps import WRITE, _portal

    rt, client = _portal(runtime)
    try:
        acc = auth.create_account(rt.engine, EMAIL)
        auth.set_password(rt.engine, acc["id"], GOOD)
        access = client.get("/api/mcp_clients").json()["data"]
        assert access["account"] is True and access["confirm"] in ("password", "none")
        if access["confirm"] == "none":
            pytest.skip("the portal login is on in this fixture: the session is the check")
        body = {"name": "Coach", "scopes": ["read"], "days": 30}
        wrong = client.post("/api/mcp/pats", json={**body, "passphrase": PASSPHRASE}, headers=WRITE)
        assert wrong.status_code == 400 and "password is not right" in wrong.text
        created = client.post("/api/mcp/pats", json={**body, "passphrase": GOOD}, headers=WRITE)
        assert created.status_code == 200, created.text
        assert GOOD not in created.text
    finally:
        rt.close()


def test_settings_without_an_account_still_uses_the_passphrase(runtime) -> None:
    from test_coach_apps import _portal

    rt, client = _portal(runtime)
    try:
        access = client.get("/api/mcp_clients").json()["data"]
        assert access["account"] is False and access["confirm"] == "passphrase"
    finally:
        rt.close()


def _request_from(peer: str, forwarded: str):
    from starlette.requests import Request

    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


def test_client_address_is_the_one_the_local_proxy_added() -> None:
    from types import SimpleNamespace

    from vibesynergy.portal.auth_api import _client

    rt = SimpleNamespace(settings=SimpleNamespace(server={}))
    header = "198.51.100.9, 203.0.113.5"
    assert _client(_request_from("127.0.0.1", header), rt) == "203.0.113.5"
    assert _client(_request_from("::1", header), rt) == "203.0.113.5"
    assert _client(_request_from("192.0.2.7", header), rt) == "192.0.2.7"  # not trusted
    assert _client(_request_from("127.0.0.1", ""), rt) == "127.0.0.1"


def test_account_without_password_and_login_off_keeps_the_passphrase(runtime) -> None:
    """The token form still needs the passphrase then, so Settings must offer it."""
    from test_coach_apps import _portal

    rt, client = _portal(runtime)
    try:
        auth.create_account(rt.engine, EMAIL)  # no password; the login is off in tests
        access = client.get("/api/mcp_clients").json()["data"]
        assert access["account"] is True and access["confirm"] == "passphrase"
    finally:
        rt.close()
