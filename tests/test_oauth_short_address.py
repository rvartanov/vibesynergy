"""The MCP connector on the short address /mcp (#605), next to the former /vibesynergy/mcp.

Synthetic hosts and clients only. A token is bound to the resource it was requested for and
is accepted only where that resource is served.
"""

from __future__ import annotations

import base64
import hashlib
import html as html_lib
import re
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from vibesynergy.api import oauth
from vibesynergy.api.app import create_app
from vibesynergy.core.secrets import SecretStore
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import oauth_grant

HOST = "https://app.example.test"
ISSUER = f"{HOST}/vibesynergy"
SHORT = f"{HOST}/mcp"
LONG = f"{HOST}/vibesynergy/mcp"
REDIRECT = "https://client.example/callback"
PASSPHRASE = "synthetic passphrase for tests"
VERIFIER = "synthetic-verifier-with-at-least-43-safe-characters-12345"
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    },
}
HEADERS = {"accept": "application/json, text/event-stream"}


@pytest.fixture
def setup(runtime):
    settings = replace(runtime.settings, server={"public_url": HOST})
    rt = Runtime.open(settings)
    oauth.set_passphrase(SecretStore(settings.secrets_dir, "mcp"), PASSPHRASE)
    with TestClient(create_app(rt), base_url=HOST, follow_redirects=False) as client:
        yield rt, client
    rt.close()


def _tokens(client, resource: str | None) -> dict:
    """The whole flow as a client does it: register, authorize, approve, exchange."""
    client_id = client.post(
        "/vibesynergy/register",
        json={
            "client_name": "Synthetic",
            "redirect_uris": [REDIRECT],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
    ).json()["client_id"]
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT,
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "s",
    }
    if resource:
        params["resource"] = resource
    reply = client.get("/vibesynergy/authorize", params=params)
    assert reply.status_code == 302, reply.text
    request_id = parse_qs(urlparse(reply.headers["location"]).query)["request"][0]
    approval = client.post(
        "/vibesynergy/approve",
        data={"request": request_id, "passphrase": PASSPHRASE, "action": "approve"},
    )
    callback = re.search(
        r'<label>Callback URL<br><input readonly[^>]*value="([^"]+)"', approval.text
    )
    assert callback
    code = parse_qs(urlparse(html_lib.unescape(callback.group(1))).query)["code"][0]
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT,
        "client_id": client_id,
        "code_verifier": VERIFIER,
    }
    if resource:
        data["resource"] = resource
    token = client.post("/vibesynergy/token", data=data)
    assert token.status_code == 200, token.text
    return {**token.json(), "client_id": client_id}


def _call(client, path: str, token: str):
    return client.post(path, json=INIT, headers={**HEADERS, "authorization": f"Bearer {token}"})


def test_short_resource_metadata_and_issuer(setup):
    _, client = setup
    short = client.get("/.well-known/oauth-protected-resource/mcp")
    assert short.status_code == 200
    assert short.json()["resource"] == SHORT
    assert short.json()["authorization_servers"] == [ISSUER]
    # The issuer's metadata is where RFC 8414 puts it for an issuer with a path.
    server = client.get("/.well-known/oauth-authorization-server/vibesynergy")
    assert server.status_code == 200 and server.json()["issuer"] == ISSUER
    assert server.json()["authorization_endpoint"] == f"{ISSUER}/authorize"
    # The former address keeps its own document, unchanged.
    for path in (
        "/.well-known/oauth-protected-resource/vibesynergy/mcp",
        "/vibesynergy/.well-known/oauth-protected-resource",
    ):
        assert client.get(path).json()["resource"] == LONG


def test_challenge_names_the_metadata_of_the_path_used(setup):
    _, client = setup
    short = client.post("/mcp", json=INIT, headers=HEADERS)
    assert short.status_code == 401
    assert (
        f'resource_metadata="{HOST}/.well-known/oauth-protected-resource/mcp"'
        in short.headers["www-authenticate"]
    )
    long = client.post("/vibesynergy/mcp", json=INIT, headers=HEADERS)
    assert long.status_code == 401
    assert (
        f'resource_metadata="{ISSUER}/.well-known/oauth-protected-resource"'
        in long.headers["www-authenticate"]
    )


def test_full_flow_on_the_short_address(setup):
    rt, client = setup
    tokens = _tokens(client, SHORT)
    assert _call(client, "/mcp", tokens["access_token"]).status_code == 200
    # Bound to /mcp: refused on the former address.
    assert _call(client, "/vibesynergy/mcp", tokens["access_token"]).status_code == 401
    # A refresh keeps the binding.
    refreshed = client.post(
        "/vibesynergy/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
            "resource": SHORT,
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    assert _call(client, "/mcp", refreshed.json()["access_token"]).status_code == 200
    assert _call(client, "/vibesynergy/mcp", refreshed.json()["access_token"]).status_code == 401
    digest = hashlib.sha256(refreshed.json()["access_token"].encode()).hexdigest()
    with rt.engine.begin() as conn:
        data = conn.execute(
            select(oauth_grant.c.data).where(oauth_grant.c.token_hash == digest)
        ).scalar_one()
    assert data["resource"] == SHORT


def test_former_address_flow_is_unchanged(setup):
    _, client = setup
    tokens = _tokens(client, LONG)
    assert _call(client, "/vibesynergy/mcp", tokens["access_token"]).status_code == 200
    # The Funnel strips the prefix, so the former address can arrive as /mcp.
    assert _call(client, "/mcp", tokens["access_token"]).status_code == 200
    # No resource indicator: bound to the former address, as before.
    plain = _tokens(client, None)
    assert _call(client, "/vibesynergy/mcp", plain["access_token"]).status_code == 200


def test_token_for_another_resource_is_refused(setup):
    rt, client = setup
    tokens = _tokens(client, SHORT)
    digest = hashlib.sha256(tokens["access_token"].encode()).hexdigest()
    with rt.engine.begin() as conn:
        conn.execute(
            update(oauth_grant)
            .where(oauth_grant.c.token_hash == digest)
            .values(data={"scopes": ["read"], "resource": "https://other.example.test/mcp"})
        )
    assert _call(client, "/mcp", tokens["access_token"]).status_code == 401
    assert _call(client, "/vibesynergy/mcp", tokens["access_token"]).status_code == 401


def test_resource_indicator_must_be_served_and_match_the_grant(setup):
    _, client = setup
    # An unknown resource is refused at authorize.
    reply = client.get(
        "/vibesynergy/authorize",
        params={
            "response_type": "code",
            "client_id": "x",
            "redirect_uri": REDIRECT,
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "resource": f"{HOST}/other",
        },
    )
    assert reply.status_code == 400 and reply.json()["error"] == "invalid_target"
    # A code issued for /mcp cannot be redeemed for the former address, nor the reverse.
    for issued, asked in ((SHORT, LONG), (LONG, SHORT)):
        client_id = client.post(
            "/vibesynergy/register",
            json={
                "client_name": "Synthetic",
                "redirect_uris": [REDIRECT],
                "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        ).json()["client_id"]
        authorization = client.get(
            "/vibesynergy/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": REDIRECT,
                "code_challenge": CHALLENGE,
                "code_challenge_method": "S256",
                "resource": issued,
            },
        )
        request_id = parse_qs(urlparse(authorization.headers["location"]).query)["request"][0]
        approval = client.post(
            "/vibesynergy/approve",
            data={"request": request_id, "passphrase": PASSPHRASE, "action": "approve"},
        )
        callback = re.search(
            r'<label>Callback URL<br><input readonly[^>]*value="([^"]+)"', approval.text
        )
        code = parse_qs(urlparse(html_lib.unescape(callback.group(1))).query)["code"][0]
        wrong = client.post(
            "/vibesynergy/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT,
                "client_id": client_id,
                "code_verifier": VERIFIER,
                "resource": asked,
            },
        )
        assert wrong.status_code == 400 and wrong.json()["error"] == "invalid_target"


def test_refresh_cannot_move_to_the_other_resource(setup):
    _, client = setup
    for issued, asked in ((SHORT, LONG), (LONG, SHORT)):
        tokens = _tokens(client, issued)
        wrong = client.post(
            "/vibesynergy/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "client_id": tokens["client_id"],
                "resource": asked,
            },
        )
        assert wrong.status_code == 400 and wrong.json()["error"] == "invalid_target"


def test_refresh_without_resource_keeps_the_binding(setup):
    _, client = setup
    tokens = _tokens(client, SHORT)
    refreshed = client.post(
        "/vibesynergy/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    assert _call(client, "/mcp", refreshed.json()["access_token"]).status_code == 200
    assert _call(client, "/vibesynergy/mcp", refreshed.json()["access_token"]).status_code == 401


@pytest.mark.parametrize(
    "extra",
    [
        [("grant_type", "authorization_code")],
        [("code", "other")],
        [("refresh_token", "other")],
        [("client_id", "other")],
    ],
)
def test_repeated_token_parameters_are_refused(setup, extra):
    _, client = setup
    tokens = _tokens(client, SHORT)
    base = [
        ("grant_type", "refresh_token"),
        ("refresh_token", tokens["refresh_token"]),
        ("client_id", tokens["client_id"]),
        ("code", "x"),
    ]
    reply = client.post(
        "/vibesynergy/token",
        content="&".join(f"{k}={v}" for k, v in [*base, *extra]),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert reply.status_code == 400 and reply.json()["error"] == "invalid_request"
    # The refresh token was not consumed by the refused request.
    again = client.post(
        "/vibesynergy/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
        },
    )
    assert again.status_code == 200, again.text


def test_multipart_token_request_is_refused(setup):
    _, client = setup
    tokens = _tokens(client, SHORT)
    reply = client.post(
        "/vibesynergy/token",
        files=[
            ("grant_type", (None, "refresh_token")),
            ("client_id", (None, tokens["client_id"])),
            ("refresh_token", (None, "other")),
            ("refresh_token", (None, tokens["refresh_token"])),
            ("resource", (None, LONG)),
        ],
    )
    assert reply.status_code == 400 and reply.json()["error"] == "invalid_request"
    # Not consumed: the same refresh token still works in a form-encoded request.
    again = client.post(
        "/vibesynergy/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
        },
    )
    assert again.status_code == 200, again.text


def test_metadata_under_the_mcp_address_follows_the_address(setup):
    _, client = setup
    assert client.get("/mcp/.well-known/oauth-protected-resource").json()["resource"] == SHORT
    for path in (
        "/vibesynergy/mcp/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/vibesynergy/mcp",
    ):
        assert client.get(path).json()["resource"] == LONG


def test_foreign_host_header_does_not_reach_the_challenge_or_a_redirect(setup):
    _, client = setup
    reply = client.post("/mcp", json=INIT, headers={**HEADERS, "host": "evil.example"})
    assert "evil.example" not in reply.headers.get("www-authenticate", "")
    assert "evil.example" not in reply.headers.get("location", "")
    for path in ("/mcp/", "/vibesynergy/mcp/"):
        slash = client.get(path, headers={"host": "evil.example"})
        assert "location" not in slash.headers
        assert slash.status_code in (404, 421)


@pytest.mark.parametrize("path", ["/mcpx", "/mcp/x", "/vibesynergy/mcpx", "/vibesynergy/mcp/x"])
def test_neighbouring_paths_are_not_the_endpoint(setup, path):
    _, client = setup
    reply = client.post(path, json=INIT, headers=HEADERS)
    assert reply.status_code == 404


def test_personal_token_works_on_both_addresses(setup):
    rt, client = setup
    secret = oauth.create_personal_access_token(rt.engine, "Synthetic token")
    assert _call(client, "/mcp", secret).status_code == 200
    assert _call(client, "/vibesynergy/mcp", secret).status_code == 200
