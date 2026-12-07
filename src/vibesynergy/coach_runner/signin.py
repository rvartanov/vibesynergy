"""Signing in to an AI provider instead of pasting an API key (#399).

One mechanism for every provider; what differs is a small table (``PROVIDERS``) that
``[coach_runner.signin.<provider>]`` in config.toml can complete or override. The OAuth steps
themselves (state, PKCE, the one-use pending attempt, the token set, refresh under a lock,
revocation) are ``core.oauth_pkce``, shared with RunSynergy's link.

OpenAI (ChatGPT plan usage): the device-code sign-in of OpenAI's own command-line tool. The
portal asks for a short code, the athlete opens a link on any device and types the code, and
the portal polls until OpenAI hands out the token. No redirect address and nothing to paste,
so it works whichever machine the browser is on. It is NOT an official route for other apps
and may stop working (docs/INSTALL.md says so). The token goes to the ChatGPT backend's
Responses endpoint (``model.ResponsesClient``) and the usage counts against the ChatGPT plan.

OpenRouter: OAuth with PKCE (S256) that hands out an API key (openrouter.ai/docs, OAuth PKCE,
read 07-12-2026). The browser goes to OpenRouter with the portal's own https address as the
callback and a ``state``; the athlete approves there and comes back to ``/auth/callback`` with
a code, which the portal trades (with the verifier) for a key. The state is bound to the
portal session that started it and used once. The key is kept here like a typed one, is used
like one (pay per token, the monthly limit counts it) and wins over a typed key; unlink
forgets it (OpenRouter has no revocation for it: the athlete deletes it in their OpenRouter
key settings).

Anthropic: Anthropic does not let other apps offer sign-in with a Claude account unless it
approved that beforehand (docs/INSTALL.md). Nothing is shipped for it: an installer with such
an approval fills in the client id and the endpoints Anthropic gave them, and only then is the
button usable. That one is the redirect flow (authorization code with PKCE, back to the
portal's own ``/auth/callback``); the token goes to the Messages API as a bearer token.

Codes, verifiers and tokens stay in the encrypted ``coach_runner`` secret store; the page
learns only linked or not, when it was linked and last used, and whether a sign-in can start
(plus, while a device sign-in waits, the short code the athlete types: it is useless alone).
"""

from __future__ import annotations

import base64
import hmac
import json
import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx2

from vibesynergy.core import oauth_pkce
from vibesynergy.core.oauth_pkce import OAuthError
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log

log = logging.getLogger(__name__)

CALLBACK_PATH = "/auth/callback"
PAGE = "/#/coach/settings"
LOGIN_DOC = "signin_login"
DEVICE_DOC = "signin_device"
USED_EVERY_S = 60  # "last used" is written at most once a minute
DEVICE_TTL_S = 15 * 60  # how long OpenAI keeps a device code
DEVICE_POLL_S = 5  # how often the page asks
OPENAI_ISSUER = "https://auth.openai.com"
# The public client of OpenAI's own command-line tool. This route is unofficial and may stop
# working; no other product's identifier is used anywhere else.
OPENAI_DEVICE_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
OPENAI_BACKEND = "https://chatgpt.com/backend-api/codex"

OPENROUTER = "https://openrouter.ai"

# What each provider offers. ``flow``: "device" (a short code typed at the provider),
# "redirect" (authorization code with PKCE, back to the portal's ``/auth/callback``; the
# installer fills in ``client_id``) or "key" (PKCE back to ``/auth/callback``, traded for an
# API key; no client id). ``api``: which client uses the token. ``plan``: the usage is part of
# the athlete's subscription, so it has no per-token price here.
PROVIDERS: dict[str, dict[str, Any]] = {
    "openai": {
        "flow": "device",
        "device_url": f"{OPENAI_ISSUER}/codex/device",
        "usercode_url": f"{OPENAI_ISSUER}/api/accounts/deviceauth/usercode",
        "poll_url": f"{OPENAI_ISSUER}/api/accounts/deviceauth/token",
        "device_redirect": f"{OPENAI_ISSUER}/deviceauth/callback",
        "token_url": f"{OPENAI_ISSUER}/oauth/token",
        "revocation_url": f"{OPENAI_ISSUER}/oauth/revoke",
        "issuer": OPENAI_ISSUER,
        "jwks_uri": "",  # from the issuer's discovery document
        "scopes": "",
        "required_scope": "",
        "resource": "",
        "base_url": OPENAI_BACKEND,
        "api": "responses",
        "plan": True,
        # The backend answers the model list only for a client version.
        "models_query": {"client_version": "0.157.1"},
        # Where the athlete sees and limits the plan's use (OpenAI's usage page).
        "manage_url": "https://chatgpt.com/settings/usage",
    },
    "openrouter": {
        "flow": "key",
        "authorize_url": f"{OPENROUTER}/auth",
        "token_url": f"{OPENROUTER}/api/v1/auth/keys",
        "revocation_url": "",
        "issuer": "",
        "jwks_uri": "",
        "scopes": "",
        "required_scope": "",
        "resource": "",
        "base_url": "",
        "api": "chat",
        "plan": False,
        # Where the athlete sees, limits and deletes the key (OpenRouter's key settings).
        "manage_url": f"{OPENROUTER}/settings/keys",
    },
    "anthropic": {
        "flow": "redirect",
        "authorize_url": "",
        "token_url": "",
        "revocation_url": "",
        "issuer": "",
        "jwks_uri": "",
        "scopes": "",
        "required_scope": "",
        "resource": "",
        "base_url": "",
        "api": "messages",
        "plan": True,
        "manage_url": "",
    },
}
# What config.toml may set per provider.
SETTABLE = (
    "enabled",
    "usercode_url",
    "poll_url",
    "device_url",
    "client_id",
    "authorize_url",
    "token_url",
    "revocation_url",
    "issuer",
    "jwks_uri",
    "scopes",
    "resource",
    "base_url",
)


def _tokens_doc(provider: str) -> str:
    return f"signin_{provider}"


def _used_doc(provider: str) -> str:
    return f"signin_{provider}_used"


def _store(rt):
    from vibesynergy.coach_runner import settings as runner_settings

    return runner_settings.store(rt)


def config(rt, provider: str) -> dict[str, Any]:
    """The provider's table with ``[coach_runner.signin.<provider>]`` on top. The device
    flow's client is the constant above, never a setting."""
    base = PROVIDERS.get(provider)
    if base is None:
        raise OAuthError("unknown_provider", "Choose one of the listed providers.")
    section = ((rt.settings.coach_runner or {}).get("signin") or {}).get(provider) or {}
    out = dict(base)
    if isinstance(section, dict):
        for key in SETTABLE:
            if key in section and section[key] is not None:
                out[key] = section[key]
    out["enabled"] = out.get("enabled", True) is not False
    if out["flow"] == "device":
        out["client_id"] = OPENAI_DEVICE_CLIENT_ID
    return out


def missing(rt, provider: str) -> str | None:
    """Why a sign-in cannot start, as a code the page translates; None when it can."""
    cfg = config(rt, provider)
    if not cfg["enabled"]:
        return "switched_off"
    if cfg["flow"] == "redirect" and not str(cfg.get("client_id") or "").strip():
        return "no_client_id"
    if cfg["flow"] == "key" and not redirect_uri(rt, provider).startswith("https://"):
        return "no_https_address"  # the portal's own https address is the callback
    keys = (
        ("token_url", "usercode_url", "poll_url", "device_url")
        if cfg["flow"] == "device"
        else (
            "authorize_url",
            "token_url",
        )
    )
    for key in keys:
        if not oauth_pkce.secure_url(cfg.get(key)):
            return "no_endpoints"
    for key in ("base_url", "revocation_url", "jwks_uri"):
        if cfg.get(key) and not oauth_pkce.secure_url(cfg[key]):
            return "no_endpoints"
    if cfg["api"] == "responses" and not cfg.get("base_url"):
        return "no_endpoints"
    return None


def redirect_uri(rt, provider: str) -> str:
    """Where a redirect-flow provider sends the browser back: the portal's own address."""
    from vibesynergy.core.config import DEFAULT_PORTAL_PORT
    from vibesynergy.portal.hosts import canonical_url

    settings = rt.settings
    port = settings.portal.get("port", DEFAULT_PORTAL_PORT)
    return (canonical_url(settings) or f"http://127.0.0.1:{port}") + CALLBACK_PATH


def start(rt, provider: str, *, session_id: str | None) -> dict:
    """Begin a sign-in. Device flow: the link and the short code to type there (the portal
    then polls with ``poll``). Redirect flow: the address to send the browser to."""
    reason = missing(rt, provider)
    if reason:
        raise OAuthError(reason, "Sign-in is not set up for this provider")
    cfg = config(rt, provider)
    if cfg["flow"] == "device":
        return _start_device(rt, provider, cfg, session_id)
    redirect = redirect_uri(rt, provider)
    if cfg["flow"] == "key":
        pending = oauth_pkce.begin(
            _store(rt),
            LOGIN_DOC,
            redirect_uri=redirect,
            session_id=session_id,
            extra={"provider": provider},
        )
        params = {
            "callback_url": redirect,
            "code_challenge": pending["challenge"],
            "code_challenge_method": "S256",
            "state": pending["state"],
        }
        return {"mode": "redirect", "url": f"{cfg['authorize_url']}?{urlencode(params)}"}
    pending = oauth_pkce.begin(
        _store(rt),
        LOGIN_DOC,
        redirect_uri=redirect,
        session_id=session_id,
        extra={"provider": provider, "client_id": str(cfg["client_id"])},
    )
    params = {
        "response_type": "code",
        "client_id": str(cfg["client_id"]),
        "redirect_uri": redirect,
        "state": pending["state"],
        "nonce": pending["nonce"],
        "code_challenge": pending["challenge"],
        "code_challenge_method": "S256",
    }
    if cfg.get("scopes"):
        params["scope"] = str(cfg["scopes"])
    if cfg.get("resource"):
        params["resource"] = str(cfg["resource"])
    return {"mode": "redirect", "url": f"{cfg['authorize_url']}?{urlencode(params)}"}


# -- the device code (OpenAI) ----------------------------------------------------------------

_poll_lock = threading.Lock()  # one check at a time: a code must not be exchanged twice


def _device_view(pending: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    left = DEVICE_TTL_S - (time.time() - float(pending.get("created") or 0))
    return {
        "mode": "device",
        "url": cfg["device_url"],
        "code": str(pending["user_code"]),
        "interval": DEVICE_POLL_S,
        "expires_in": max(0, int(left)),
    }


def _device_pending(rt, provider: str) -> dict[str, Any] | None:
    found = _store(rt).get(f"{DEVICE_DOC}_{provider}")
    if not isinstance(found, dict) or not found.get("device_auth_id"):
        return None
    if time.time() - float(found.get("created") or 0) > DEVICE_TTL_S:
        _store(rt).delete(f"{DEVICE_DOC}_{provider}")
        return None
    return found


def _start_device(rt, provider: str, cfg: dict[str, Any], session_id: str | None) -> dict:
    http = oauth_pkce.http_client()
    try:
        try:
            reply = http.post(cfg["usercode_url"], json={"client_id": cfg["client_id"]})
        except httpx2.HTTPError:
            raise OAuthError("network", "The provider could not be reached") from None
        body = oauth_pkce.json_body(reply)
    finally:
        http.close()
    code = body.get("user_code") or body.get("usercode")
    device_id = body.get("device_auth_id")
    if reply.status_code >= 400 or not isinstance(code, str) or not isinstance(device_id, str):
        raise OAuthError("token_failed", "The provider did not give a sign-in code")
    pending = {
        "device_auth_id": device_id,
        "user_code": code,
        "session": oauth_pkce.session_tag(session_id),
        "created": time.time(),
    }
    _store(rt).set(f"{DEVICE_DOC}_{provider}", pending)
    return _device_view(pending, cfg)


def poll(rt, provider: str, *, session_id: str | None, client: httpx2.Client | None = None) -> str:
    """One check on a started device sign-in: ``waiting``, ``linked`` or ``expired``. A
    refusal by the provider raises ``denied``. Only the portal session that started it may
    ask; checks run one at a time."""
    cfg = config(rt, provider)
    if cfg["flow"] != "device":
        raise OAuthError("unknown_provider", "Choose one of the listed providers.")
    with _poll_lock:
        pending = _device_pending(rt, provider)
        if pending is None:
            return "linked" if linked(rt, provider) else "expired"
        if not hmac.compare_digest(
            str(pending.get("session") or ""), oauth_pkce.session_tag(session_id)
        ):
            return "expired"
        own = client is None
        http = client or oauth_pkce.http_client()
        try:
            return _poll_once(rt, provider, cfg, pending, http)
        finally:
            if own:
                http.close()


def _poll_once(rt, provider, cfg, pending, http) -> str:
    if time.time() < float(pending.get("not_before") or 0):
        return "waiting"  # the provider asked for a pause
    try:
        reply = http.post(
            cfg["poll_url"],
            json={"device_auth_id": pending["device_auth_id"], "user_code": pending["user_code"]},
        )
    except httpx2.HTTPError:
        return "waiting"  # a hiccup: the next check tries again
    if reply.status_code in (403, 404):
        return "waiting"  # not typed in yet
    if reply.status_code == 429 or reply.status_code >= 500:
        # The provider is busy, not refusing: keep the code, wait (as long as it asks).
        try:
            wait = min(300.0, max(0.0, float(reply.headers.get("retry-after", ""))))
        except ValueError:
            wait = 0.0
        if wait:
            _store(rt).set(
                f"{DEVICE_DOC}_{provider}", {**pending, "not_before": time.time() + wait}
            )
        return "waiting"
    body = oauth_pkce.json_body(reply)
    grant, verifier = body.get("authorization_code"), body.get("code_verifier")
    if reply.status_code != 200 or not isinstance(grant, str) or not isinstance(verifier, str):
        _store(rt).delete(f"{DEVICE_DOC}_{provider}")
        raise OAuthError("denied", "The sign-in was cancelled")
    _store(rt).delete(f"{DEVICE_DOC}_{provider}")  # one use, whatever happens next
    tokens = oauth_pkce.token_request(
        cfg["token_url"],
        {
            "grant_type": "authorization_code",
            "client_id": str(cfg["client_id"]),
            "code": grant,
            "redirect_uri": cfg["device_redirect"],
            "code_verifier": verifier,
        },
        http,
    )
    _link(rt, provider, cfg, tokens, http)
    return "linked"


def _claims(token: str | None) -> dict[str, Any]:
    """What a JWT says, unchecked: only for the expiry of an access token and the account's
    label, never to decide anything."""
    try:
        part = (token or "").split(".")[1]
        value = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _link(rt, provider: str, cfg: dict[str, Any], body: dict[str, Any], http) -> None:
    """Keep a fresh token set. An ID token that comes with it must check out (signature,
    issuer, audience, expiry); the account id is read from it, or from the access token."""
    claims = _check_id_token(cfg, body, str(cfg["client_id"]), None, http)
    auth = (claims or _claims(body["access_token"])).get("https://api.openai.com/auth")
    auth = auth if isinstance(auth, dict) else {}
    if "expires_in" not in body:
        exp = _claims(body["access_token"]).get("exp")
        if isinstance(exp, int | float):
            body = {**body, "expires_in": max(60.0, float(exp) - time.time())}
    store = _store(rt)
    with store.lock(_tokens_doc(provider)):
        oauth_pkce.save_tokens(
            store,
            _tokens_doc(provider),
            body,
            keep={
                "client_id": str(cfg["client_id"]),
                "account_id": str(auth.get("chatgpt_account_id") or ""),
                "linked_at": utc_now().isoformat(),
            },
        )
    store.delete(REAUTH_DOC.format(provider))
    _audit(rt, "coach_runner.signin.linked", provider)
    _forget_model_list(rt, provider)


def pending_view(rt, provider: str) -> dict[str, Any] | None:
    """A device sign-in that is still waiting, so a reloaded page can carry on."""
    cfg = config(rt, provider)
    found = _device_pending(rt, provider) if cfg["flow"] == "device" else None
    return _device_view(found, cfg) if found else None


def request_headers(rt, provider: str) -> dict[str, str]:
    """The extra headers a signed-in call to the provider's API carries (OpenAI's backend
    wants the account and the app's name)."""
    if config(rt, provider)["flow"] != "device":
        return {}
    headers = {"originator": "vibesynergy"}
    account = str((_tokens(rt, provider) or {}).get("account_id") or "")
    if account:
        headers["chatgpt-account-id"] = account
    return headers


def _check_id_token(
    cfg: dict[str, Any],
    body: dict[str, Any],
    client_id: str,
    nonce: str | None,
    http: httpx2.Client,
) -> dict[str, Any]:
    """The verified claims of the ID token (signature against the provider's published keys,
    issuer, audience, expiry, and the nonce when the attempt had one); {} when the sign-in
    asked for none. Fail closed: an ID token that cannot be checked is refused."""
    token = body.get("id_token")
    if not token:
        if "openid" in str(cfg.get("scopes") or "").split():
            raise OAuthError("token_failed", "The provider sent no ID token")
        return {}
    issuer = str(cfg.get("issuer") or "")
    if not issuer:
        raise OAuthError("token_failed", "No issuer is set to check the ID token against")
    keys_url = str(cfg.get("jwks_uri") or "") or oauth_pkce.jwks_uri(issuer, http)
    return oauth_pkce.verify_id_token(
        str(token),
        keys_url=keys_url,
        issuer=issuer,
        client_id=client_id,
        nonce=nonce,
        client=http,
    )


def _audit(rt, action: str, provider: str, extra: dict[str, Any] | None = None) -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="portal",
                action=action,
                detail={"provider": provider, **(extra or {})},
                target="coach_runner",
                outcome="ok",
            )
        )


def complete(
    rt,
    params: dict[str, str],
    *,
    session_id: str | None,
    client: httpx2.Client | None = None,
) -> str:
    """The redirect flow's callback: check state and session, trade the code for tokens and
    save them. Returns the provider."""
    store = _store(rt)
    pending = oauth_pkce.take_pending(
        store, LOGIN_DOC, params.get("state", ""), session_id=session_id, check_session=True
    )
    provider = str(pending.get("provider") or "")
    cfg = config(rt, provider)
    if params.get("error") or not params.get("code"):
        raise OAuthError("denied", "The sign-in was cancelled")
    if cfg["flow"] == "key":
        _complete_key(rt, provider, cfg, params["code"], str(pending["verifier"]), client)
        return provider
    client_id = str(pending["client_id"])
    form = {
        "grant_type": "authorization_code",
        "code": params["code"],
        "redirect_uri": str(pending["redirect_uri"]),
        "client_id": client_id,
        "code_verifier": str(pending["verifier"]),
    }
    if cfg.get("resource"):
        form["resource"] = str(cfg["resource"])
    own = client is None
    http = client or oauth_pkce.http_client()
    try:
        body = oauth_pkce.token_request(cfg["token_url"], form, http)
        claims = _check_id_token(cfg, body, client_id, str(pending.get("nonce") or ""), http)
    finally:
        if own:
            http.close()
    granted = set(str(body.get("scope") or "").split())
    if cfg.get("required_scope") and body.get("scope") and cfg["required_scope"] not in granted:
        raise OAuthError("no_plan", "Using your plan was not allowed in the sign-in")
    with store.lock(_tokens_doc(provider)):
        oauth_pkce.save_tokens(
            store,
            _tokens_doc(provider),
            body,
            keep={
                "client_id": client_id,
                "sub": str(claims.get("sub") or ""),
                "linked_at": utc_now().isoformat(),
            },
        )
    _audit(rt, "coach_runner.signin.linked", provider)
    _forget_model_list(rt, provider)
    return provider


def _complete_key(rt, provider, cfg, code: str, verifier: str, client) -> None:
    """Trade the code for an API key (OpenRouter) and keep it, encrypted, as the link."""
    own = client is None
    http = client or oauth_pkce.http_client()
    try:
        key = oauth_pkce.exchange_for_key(cfg["token_url"], code, verifier, http)
    finally:
        if own:
            http.close()
    store = _store(rt)
    with store.lock(_tokens_doc(provider)):
        store.set(_tokens_doc(provider), {"key": key, "linked_at": utc_now().isoformat()})
    _audit(rt, "coach_runner.signin.linked", provider)
    _forget_model_list(rt, provider)


def gives_key(rt, provider: str) -> bool:
    """Whether the provider's sign-in hands out an API key (OpenRouter) instead of tokens."""
    return provider in PROVIDERS and config(rt, provider)["flow"] == "key"


def api_key(rt, provider: str) -> str | None:
    """The key a "key" sign-in handed out, for the model client only. Never to a page."""
    if not gives_key(rt, provider):
        return None
    found = (_store(rt).get(_tokens_doc(provider)) or {}).get("key")
    if found:
        _mark_used(rt, provider)
    return str(found) if found else None


REAUTH_DOC = "signin_{}_reauth"


def _tokens(rt, provider: str) -> dict[str, Any] | None:
    """The stored token set, if it is one this build made. A device-flow provider's set from
    an older route (another client, no account field) cannot be refreshed here: it is dropped
    with what belonged to that route, and the card says "Sign in again". Fail closed."""
    store = _store(rt)
    tokens = store.get(_tokens_doc(provider))
    if isinstance(tokens, dict) and gives_key(rt, provider):
        return tokens if tokens.get("key") else None
    if not isinstance(tokens, dict) or not tokens.get("access_token"):
        return None
    if config(rt, provider)["flow"] == "device" and (
        tokens.get("client_id") != OPENAI_DEVICE_CLIENT_ID or "account_id" not in tokens
    ):
        with store.lock(_tokens_doc(provider)):
            for name in (
                _tokens_doc(provider),
                _used_doc(provider),
                "signin_host",
                f"signin_{provider}_client",
            ):
                store.delete(name)
            store.set(REAUTH_DOC.format(provider), {"at": time.time()})
        _audit(rt, "coach_runner.signin.expired", provider, {"reason": "old route"})
        return None
    return tokens


def linked(rt, provider: str) -> bool:
    if provider not in PROVIDERS:
        return False
    return _tokens(rt, provider) is not None


def access_token(rt, provider: str, *, rejected: str | None = None, client=None) -> str:
    """A valid access token for the provider's API; refreshed under the lock when needed.
    A refresh the provider refuses ends the link here (sign in again)."""
    cfg = config(rt, provider)
    store = _store(rt)
    if not linked(rt, provider):  # also drops a set from an older route
        if store.get(REAUTH_DOC.format(provider)):
            raise OAuthError("reauth", "Sign in again")
        raise OAuthError("not_linked", "Not signed in to this provider")

    def refresh(tokens: dict[str, Any]) -> dict[str, Any]:
        form = {
            "grant_type": "refresh_token",
            "refresh_token": str(tokens["refresh_token"]),
            "client_id": str(tokens.get("client_id") or ""),
        }
        if cfg.get("resource"):
            form["resource"] = str(cfg["resource"])
        own = client is None
        http = client or oauth_pkce.http_client()
        try:
            # OpenAI's token endpoint takes the refresh as JSON; the others as a form.
            body = oauth_pkce.token_request(
                cfg["token_url"], form, http, as_json=cfg["flow"] == "device"
            )
        finally:
            if own:
                http.close()
        if "expires_in" not in body:
            exp = _claims(body["access_token"]).get("exp")
            if isinstance(exp, int | float):
                body = {**body, "expires_in": max(60.0, float(exp) - time.time())}
        return body

    try:
        token = oauth_pkce.access_token(
            store,
            _tokens_doc(provider),
            refresh,
            rejected=rejected,
            missing=OAuthError("not_linked", "Not signed in to this provider"),
            drop_on_reauth=True,  # a refused grant ends the link, inside the lock
        )
    except OAuthError as exc:
        if exc.code == "reauth":
            _audit(rt, "coach_runner.signin.expired", provider)
        raise
    _mark_used(rt, provider)
    return token


def _mark_used(rt, provider: str) -> None:
    store = _store(rt)
    last = float((store.get(_used_doc(provider)) or {}).get("ts") or 0)
    if time.time() - last >= USED_EVERY_S:
        store.set(_used_doc(provider), {"ts": time.time(), "at": utc_now().isoformat()})


def token_source(rt, provider: str):
    """What a model client calls for its bearer token: ``(rejected=None) -> token``."""

    def get(rejected: str | None = None) -> str:
        return access_token(rt, provider, rejected=rejected)

    return get


def unlink(rt, provider: str, client: httpx2.Client | None = None) -> dict[str, Any]:
    """Revoke the refresh token at the provider when it has an endpoint, and forget the
    tokens here. ``revoked`` says whether the provider confirmed it."""
    cfg = config(rt, provider)
    store = _store(rt)
    revoked = False
    store.delete(f"{DEVICE_DOC}_{provider}")
    with store.lock(_tokens_doc(provider)):
        tokens = store.get(_tokens_doc(provider)) or {}
        if tokens.get("refresh_token") and cfg.get("revocation_url"):
            own = client is None
            http = client or oauth_pkce.http_client()
            try:
                revoked = oauth_pkce.revoke(
                    cfg["revocation_url"],
                    str(tokens["refresh_token"]),
                    str(tokens.get("client_id") or ""),
                    http,
                )
            finally:
                if own:
                    http.close()
        was = bool(tokens)
        store.delete(_tokens_doc(provider))
        store.delete(_used_doc(provider))
    if was:
        _audit(rt, "coach_runner.signin.unlinked", provider, {"revoked": revoked})
        _forget_model_list(rt, provider)
    return {"revoked": revoked}


def _forget_model_list(rt, provider: str) -> None:
    """The list fetched with the key differs from the linked account's: fetch it again."""
    from vibesynergy.coach_runner import catalog

    store = _store(rt)
    doc = dict(store.get(catalog.CACHE_DOC) or {})
    if doc.pop(provider, None) is not None:
        store.set(catalog.CACHE_DOC, doc)


def _iso(value: Any) -> str | None:
    if isinstance(value, int | float) and value:
        return datetime.fromtimestamp(float(value), UTC).isoformat()
    return str(value) if value else None


def status(rt, provider: str) -> dict[str, Any]:
    """What the card shows; never a token or client id. While a device sign-in waits it also
    holds the short code the athlete types (useless without their account)."""
    tokens = _tokens(rt, provider) or {}
    used = _store(rt).get(_used_doc(provider)) or {}
    cfg = config(rt, provider)
    return {
        "available": missing(rt, provider) is None,
        "missing": missing(rt, provider),
        "linked": bool(tokens.get("access_token") or tokens.get("key")),
        "linked_at": _iso(tokens.get("linked_at")),
        "last_used": _iso(used.get("at")),
        "plan": bool(cfg.get("plan")),
        "revocable": bool(cfg.get("revocation_url")),
        "manage_url": cfg.get("manage_url") or None,
        "flow": cfg["flow"],
        "reauth": not tokens and bool(_store(rt).get(REAUTH_DOC.format(provider))),
        "pending": pending_view(rt, provider),
    }


def statuses(rt) -> dict[str, dict[str, Any]]:
    return {p: status(rt, p) for p in PROVIDERS}


def log_outcome(result: str) -> None:
    """One log line per sign-in step: the outcome code only, never a code or token."""
    log.info("coach sign-in: outcome=%s", result if result.replace("_", "").isalnum() else "other")
