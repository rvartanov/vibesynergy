"""Linking RunSynergy's MCP server (#166): OAuth 2.1 with PKCE, VibeSynergy as the client.

RunSynergy publishes its MCP server at ``<base>/mcp`` with the usual discovery documents
(``/.well-known/oauth-protected-resource`` and ``/.well-known/oauth-authorization-server``).
It knows no keys: VibeSynergy registers itself once as a public client (dynamic client
registration, RFC 7591, no secret), sends the browser to RunSynergy's sign-in (the user's own
login and two-factor step) and receives a code on its own callback. The code and the PKCE
verifier buy an access token (one hour) and a refresh token.

RunSynergy rotates refresh tokens and treats a reused one as stolen: it revokes the whole
link. So every refresh runs under the store's file lock and saves the new pair before the
lock is released (as Strava's tokens are). Disconnecting revokes the refresh token at
RunSynergy and deletes everything here.

Everything lives in the encrypted secret store ``runsynergy`` next to the calendar link. The
page only learns whether a link exists, its host and the roles per running group; never a
code or token.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx2

from vibesynergy.core import oauth_pkce
from vibesynergy.core.oauth_pkce import secure_url
from vibesynergy.core.secrets import SecretStore

STORE = "runsynergy"
SERVER, CLIENT, TOKENS, LOGIN, ACCOUNT = (
    "mcp_server",
    "mcp_client",
    "mcp_tokens",
    "mcp_login",
    "mcp_account",
)
CLIENT_NAME = "VibeSynergy"
TIMEOUT_S = 20.0

# A step of linking failed; ``code`` is what the page translates. The shared sign-in
# machinery (``core.oauth_pkce``, #399) raises the same class.
LinkError = oauth_pkce.OAuthError


def store_for(secrets_dir) -> SecretStore:
    return SecretStore(secrets_dir, STORE)


def http_client() -> httpx2.Client:
    """The HTTP client for discovery, registration and tokens (tests swap it)."""
    return httpx2.Client(timeout=TIMEOUT_S, follow_redirects=False)


def clean_server(url: str) -> str:
    """RunSynergy's address as typed: https and a host; path, query and fragment dropped."""
    text = (url or "").strip()
    if text and "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise LinkError("bad_server", "Enter RunSynergy's address, starting with https://")
    return f"https://{parts.netloc}"


_json = oauth_pkce.json_body


def discover(base: str, client: httpx2.Client) -> dict[str, Any]:
    """Where the MCP server, sign-in, token and revocation endpoints are."""
    try:
        resource = client.get(f"{base}/.well-known/oauth-protected-resource")
        meta = _json(resource) if resource.status_code == 200 else {}
        issuer = (meta.get("authorization_servers") or [base])[0]
        server = client.get(f"{str(issuer).rstrip('/')}/.well-known/oauth-authorization-server")
        auth = _json(server) if server.status_code == 200 else {}
    except httpx2.HTTPError:
        raise LinkError("network", "RunSynergy could not be reached") from None
    needed = ("authorization_endpoint", "token_endpoint", "registration_endpoint")
    if not all(isinstance(auth.get(k), str) for k in needed):
        raise LinkError("no_mcp", "This address does not offer RunSynergy's MCP link")
    if not all(secure_url(auth[k]) for k in needed):
        raise LinkError("no_mcp", "RunSynergy's sign-in addresses must start with https://")
    if "S256" not in (auth.get("code_challenge_methods_supported") or ["S256"]):
        raise LinkError("no_mcp", "This RunSynergy does not support PKCE")
    scopes = meta.get("scopes_supported") or auth.get("scopes_supported") or []
    return {
        "base": base,
        "resource": str(meta.get("resource") or f"{base}/mcp"),
        "issuer": str(auth.get("issuer") or issuer),
        "authorization_endpoint": auth["authorization_endpoint"],
        "token_endpoint": auth["token_endpoint"],
        "registration_endpoint": auth["registration_endpoint"],
        "revocation_endpoint": (
            auth["revocation_endpoint"] if secure_url(auth.get("revocation_endpoint")) else None
        ),
        "scope": " ".join(str(s) for s in scopes) or None,
    }


def _register(server: dict[str, Any], redirect_uri: str, client: httpx2.Client) -> dict[str, Any]:
    body = {
        "client_name": CLIENT_NAME,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    if server.get("scope"):
        body["scope"] = server["scope"]
    try:
        reply = client.post(server["registration_endpoint"], json=body)
    except httpx2.HTTPError:
        raise LinkError("network", "RunSynergy could not be reached") from None
    data = _json(reply)
    if reply.status_code not in (200, 201) or not data.get("client_id"):
        raise LinkError("register_failed", "RunSynergy did not accept VibeSynergy as an app")
    return {
        "client_id": data["client_id"],
        "redirect_uri": redirect_uri,
        "issuer": server["issuer"],
    }


def start(store: SecretStore, server_url: str, redirect_uri: str, client=None) -> str:
    """RunSynergy's sign-in address. Discovers the server, registers VibeSynergy once per
    server and callback, and remembers state and PKCE verifier (one sign-in at a time)."""
    base = clean_server(server_url)
    own = client is None
    client = client or http_client()
    try:
        server = discover(base, client)
        registered = store.get(CLIENT) or {}
        if (
            registered.get("redirect_uri") != redirect_uri
            or registered.get("issuer") != (server["issuer"])
        ):
            registered = _register(server, redirect_uri, client)
            store.set(CLIENT, registered)
    finally:
        if own:
            client.close()
    pending = oauth_pkce.begin(store, LOGIN, redirect_uri=redirect_uri, extra={"server": server})
    params = {
        "response_type": "code",
        "client_id": registered["client_id"],
        "redirect_uri": redirect_uri,
        "state": pending["state"],
        "code_challenge": pending["challenge"],
        "code_challenge_method": "S256",
        "resource": server["resource"],
    }
    if server.get("scope"):
        params["scope"] = server["scope"]
    return f"{server['authorization_endpoint']}?{urlencode(params)}"


def _token_request(
    server: dict[str, Any], form: dict[str, str], client: httpx2.Client
) -> dict[str, Any]:
    try:
        return oauth_pkce.token_request(server["token_endpoint"], form, client, who="RunSynergy")
    except LinkError as exc:
        if exc.code == "reauth":
            raise LinkError("reauth", "Link RunSynergy again under Settings → Sources") from None
        raise


def _save_tokens(store: SecretStore, body: dict[str, Any], previous: dict | None = None) -> dict:
    # A rotated refresh token replaces the old one, which RunSynergy no longer accepts.
    return oauth_pkce.save_tokens(store, TOKENS, body, previous)


def complete(
    store: SecretStore, redirect_uri: str, code: str, state: str, iss: str = "", client=None
) -> dict[str, Any]:
    """The callback: check state (and the issuer when sent), trade the code for tokens."""
    pending = oauth_pkce.take_pending(store, LOGIN, state, redirect_uri=redirect_uri)
    server = pending["server"]
    if iss and iss.rstrip("/") != str(server["issuer"]).rstrip("/"):
        raise LinkError("state_invalid", "The sign-in came back from another server")
    registered = store.get(CLIENT) or {}
    own = client is None
    client = client or http_client()
    try:
        body = _token_request(
            server,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": registered.get("client_id", ""),
                "code_verifier": pending["verifier"],
                "resource": server["resource"],
            },
            client,
        )
    finally:
        if own:
            client.close()
    if not body.get("refresh_token"):
        raise LinkError("token_failed", "RunSynergy did not hand out a refresh token")
    with store.lock(TOKENS):
        store.set(SERVER, server)
        _save_tokens(store, body)
    return server


def linked(store: SecretStore) -> bool:
    return bool(store.get(TOKENS) and store.get(SERVER))


def server_of(store: SecretStore) -> dict[str, Any] | None:
    return store.get(SERVER)


def access_token(store: SecretStore, *, rejected: str | None = None, client=None) -> str:
    """A valid access token. Refreshed (and saved, with the rotated refresh token) under the
    lock when it is about to expire, or when RunSynergy just ``rejected`` this one."""
    server = store.get(SERVER)
    if not server:
        raise LinkError("not_linked", "RunSynergy's MCP is not linked")

    def refresh(tokens: dict[str, Any]) -> dict[str, Any]:
        registered = store.get(CLIENT) or {}
        own = client is None
        http = client or http_client()
        try:
            return _token_request(
                server,
                {
                    "grant_type": "refresh_token",
                    "refresh_token": tokens["refresh_token"],
                    "client_id": registered.get("client_id", ""),
                    "resource": server["resource"],
                },
                http,
            )
        finally:
            if own:
                http.close()

    try:
        return oauth_pkce.access_token(
            store,
            TOKENS,
            refresh,
            rejected=rejected,
            missing=LinkError("not_linked", "RunSynergy's MCP is not linked"),
        )
    except LinkError as exc:
        if exc.code == "reauth":
            raise LinkError("reauth", "Link RunSynergy again under Settings → Sources") from None
        raise


def remember_account(store: SecretStore, clubs: list[dict[str, Any]]) -> None:
    """The running groups and the role in each, as the last sync read them (for the page)."""
    store.set(
        ACCOUNT,
        {
            "clubs": [
                {"name": str(c.get("naam") or ""), "roles": [str(r) for r in c.get("rollen") or []]}
                for c in clubs
            ],
            "at": time.time(),
        },
    )


def status(store: SecretStore) -> dict[str, Any]:
    """Whether the MCP is linked, on which host, and the roles per group; never a token."""
    server = store.get(SERVER) or {}
    account = store.get(ACCOUNT) or {}
    return {
        "linked": linked(store),
        "host": urlsplit(server["base"]).hostname if server.get("base") else None,
        "clubs": account.get("clubs") or [],
    }


def disconnect(store: SecretStore, client=None) -> None:
    """Revoke the refresh token at RunSynergy (best effort) and forget the link here."""
    with store.lock(TOKENS):
        tokens = store.get(TOKENS) or {}
        server = store.get(SERVER) or {}
        registered = store.get(CLIENT) or {}
        if tokens.get("refresh_token") and server.get("revocation_endpoint"):
            own = client is None
            http = client or http_client()
            try:
                # Best effort: forgotten here anyway; RunSynergy lets an unused link expire.
                oauth_pkce.revoke(
                    server["revocation_endpoint"],
                    tokens["refresh_token"],
                    registered.get("client_id", ""),
                    http,
                )
            finally:
                if own:
                    http.close()
        for name in (TOKENS, SERVER, LOGIN, ACCOUNT):
            store.delete(name)
