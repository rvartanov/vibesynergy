"""OAuth 2 sign-in as a client: authorization code with PKCE, shared by every link (#399).

VibeSynergy signs in to other services in more than one place: RunSynergy's MCP
(``sources.runsynergy.mcp_link``, #166) and the AI coach's providers
(``coach_runner.signin``). What is the same for all of them lives here, once:

- a fresh ``state`` and PKCE pair (S256) per attempt;
- the pending attempt, checked once and then gone (one use, a short lifetime, the exact
  redirect address, and the portal session that started it);
- the token request and the saved token set, where a rotated refresh token replaces the old
  one in the same write;
- a valid access token, refreshed under the secret store's file lock shortly before it
  expires or when the provider just refused the current one, so two processes never race a
  rotating refresh token;
- revocation at the provider, best effort.

Codes, verifiers and tokens never leave the encrypted secret store: not to a page, a log line,
an error message or an address. Error messages are plain sentences without them.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets as pysecrets
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx2

from vibesynergy.core.secrets import SecretStore

LOGIN_TTL_S = 15 * 60
REFRESH_MARGIN_S = 120
TIMEOUT_S = 20.0
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class OAuthError(ValueError):
    """A step of signing in failed. ``code`` is what the page translates; the message is a
    plain sentence without any code or token."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


def http_client() -> httpx2.Client:
    """The HTTP client for tokens and revocation (tests pass their own)."""
    return httpx2.Client(timeout=TIMEOUT_S, follow_redirects=False)


def json_body(response: httpx2.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def secure_url(value: Any) -> bool:
    """An endpoint VibeSynergy may send a browser or a code to: https, or plain http on
    this machine only (a local test server)."""
    if not isinstance(value, str):
        return False
    parts = urlsplit(value)
    if not parts.hostname or parts.username or parts.password:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS)


def pkce_pair() -> tuple[str, str]:
    """(verifier, S256 challenge), base64url without padding."""
    verifier = pysecrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def new_state() -> str:
    return pysecrets.token_urlsafe(32)


def session_tag(session_id: str | None) -> str:
    """What a pending attempt keeps of the portal session that started it: a hash, so the
    store never holds the session's own id. No session (the login is switched off): ""."""
    if not session_id:
        return ""
    return hashlib.sha256(f"oauth-pending/{session_id}".encode()).hexdigest()


def begin(
    store: SecretStore,
    name: str,
    *,
    redirect_uri: str,
    session_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Start one attempt: a fresh state, nonce and PKCE pair, kept as the pending attempt
    ``name`` (a new attempt replaces an older one). Returns it, with ``challenge``."""
    verifier, challenge = pkce_pair()
    pending = {
        "state": new_state(),
        "nonce": new_state(),
        "verifier": verifier,
        "redirect_uri": redirect_uri,
        "session": session_tag(session_id),
        "created": time.time(),
        **(extra or {}),
    }
    store.set(name, pending)
    return {**pending, "challenge": challenge}


def take_pending(
    store: SecretStore,
    name: str,
    state: str,
    *,
    redirect_uri: str | None = None,
    session_id: str | None = None,
    check_session: bool = False,
    ttl_s: float = LOGIN_TTL_S,
) -> dict[str, Any]:
    """The pending attempt for ``state``, used up whatever happens next. Refused when there
    is none, the state differs, it is older than ``ttl_s``, it was made for another redirect
    address, or (``check_session``) another portal session started it."""
    pending = store.get(name)
    store.delete(name)  # one use
    if (
        not isinstance(pending, dict)
        or not state
        or not hmac.compare_digest(str(pending.get("state") or ""), state)
        or time.time() - float(pending.get("created") or 0) > ttl_s
        or (redirect_uri is not None and pending.get("redirect_uri") != redirect_uri)
        or (
            check_session
            and not hmac.compare_digest(str(pending.get("session") or ""), session_tag(session_id))
        )
    ):
        raise OAuthError("state_invalid", "This sign-in has expired; start again")
    return pending


def token_request(
    url: str, form: dict[str, str], client: httpx2.Client, *, who: str = "The provider"
) -> dict[str, Any]:
    """One form POST to a token endpoint. A refused grant is ``reauth`` (sign in again)."""
    try:
        reply = client.post(url, data=form)
    except httpx2.HTTPError:
        raise OAuthError("network", f"{who} could not be reached") from None
    body = json_body(reply)
    if reply.status_code != 200 or not body.get("access_token"):
        if reply.status_code in (400, 401) or str(body.get("error") or "").startswith(
            ("invalid_grant", "invalid_refresh_token", "refresh_token_", "token_expired")
        ):
            raise OAuthError("reauth", "Sign in again")
        raise OAuthError("token_failed", f"{who} did not hand out a token")
    return body


def save_tokens(
    store: SecretStore,
    name: str,
    body: dict[str, Any],
    previous: dict[str, Any] | None = None,
    *,
    keep: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save a token response as the token set ``name``. A rotated refresh token replaces
    the old one in the same write; ``keep`` adds fields (client id, account) to the set."""
    previous = previous or {}
    tokens = {
        **{k: v for k, v in previous.items() if k not in ("access_token", "expires_at")},
        **(keep or {}),
        "access_token": body["access_token"],
        "refresh_token": body.get("refresh_token") or previous.get("refresh_token"),
        "expires_at": time.time() + float(body.get("expires_in") or 3600),
    }
    if body.get("scope"):
        tokens["scope"] = str(body["scope"])
    store.set(name, tokens)
    return tokens


def access_token(
    store: SecretStore,
    name: str,
    refresh: Callable[[dict[str, Any]], dict[str, Any]],
    *,
    rejected: str | None = None,
    margin_s: float = REFRESH_MARGIN_S,
    missing: OAuthError | None = None,
) -> str:
    """A valid access token from the token set ``name``. Refreshed (and saved, with the
    rotated refresh token) under the store's lock when it is about to expire, or when the
    provider just ``rejected`` this one. ``refresh`` gets the token set and returns the token
    response; it raises ``OAuthError`` when the refresh is refused."""
    with store.lock(name):
        tokens = store.get(name)
        if not isinstance(tokens, dict) or not tokens.get("access_token"):
            raise missing or OAuthError("not_linked", "Not signed in")
        fresh = float(tokens.get("expires_at") or 0) - time.time() > margin_s
        # Another process may have refreshed already: only a rejected *current* token counts.
        if fresh and (rejected is None or rejected != tokens["access_token"]):
            return str(tokens["access_token"])
        if not tokens.get("refresh_token"):
            raise OAuthError("reauth", "Sign in again")
        return str(save_tokens(store, name, refresh(tokens), tokens)["access_token"])


def revoke(
    url: str | None, token: str | None, client_id: str | None, client: httpx2.Client
) -> bool:
    """Revoke a refresh token at the provider (RFC 7009). True when the provider confirmed
    it (an empty 200 counts, also for a token it no longer knew); False when there is no
    endpoint, no token, or the provider could not be reached."""
    if not url or not token or not secure_url(url):
        return False
    form = {"token": token, "token_type_hint": "refresh_token"}
    if client_id:
        form["client_id"] = client_id
    try:
        reply = client.post(url, data=form)
    except httpx2.HTTPError:
        return False
    return reply.status_code == 200
