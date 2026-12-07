"""Signing in to an AI provider instead of pasting an API key (#399).

One mechanism for every provider; what differs is a small table (``PROVIDERS``) that
``[coach_runner.signin.<provider>]`` in config.toml can complete or override. The OAuth steps
themselves (state, PKCE, the one-use pending attempt, the token set, refresh under a lock,
revocation) are ``core.oauth_pkce``, shared with RunSynergy's link.

OpenAI ("Sign in with ChatGPT", ChatGPT plan usage for open-source and locally hosted apps,
a preview; developers.openai.com/siwc): a public client that registers itself on the first
sign-in (``dynamic_agent_client``; OpenAI hands back this installation's own client id), so
nothing has to be registered by hand. The callback address must be a loopback address,
``http://127.0.0.1:<port>/auth/callback``. When the portal is opened on 127.0.0.1 the browser
comes back to it by itself; otherwise the browser lands on an address that does not load, and
the athlete pastes that address into the portal (``paste``). The token is used against the
public Responses API (``model.ResponsesClient``) and the usage counts against the ChatGPT plan.

Anthropic: Anthropic does not let other apps offer sign-in with a Claude account unless it
approved that beforehand (docs/INSTALL.md). Nothing is shipped for it: an installer with such
an approval fills in the client id and the endpoints Anthropic gave them, and only then is the
button usable. The token then goes to the Messages API as a bearer token.

Codes, verifiers and tokens stay in the encrypted ``coach_runner`` secret store; the page
learns only linked or not, when it was linked and last used, and whether a sign-in can start.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2

from vibesynergy.core import oauth_pkce
from vibesynergy.core.config import DEFAULT_PORTAL_PORT
from vibesynergy.core.oauth_pkce import OAuthError
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import audit_log

log = logging.getLogger(__name__)

CALLBACK_PATH = "/auth/callback"
PAGE = "/#/coach/settings"
LOGIN_DOC = "signin_login"
HOST_DOC = "signin_host"
APP_NAME = "VibeSynergy"
DYNAMIC_CLIENT = "dynamic_agent_client"  # OpenAI's documented first-registration value
USED_EVERY_S = 60  # "last used" is written at most once a minute

# What each provider offers. ``registration``: "dynamic" (the provider issues a client id on
# the first sign-in) or "static" (the installer fills in ``client_id``). ``redirect``:
# "loopback" (http://127.0.0.1:<portal port>/auth/callback, the provider's rule) or "portal"
# (the portal's own address). ``api``: which client uses the token. ``plan``: the usage is
# part of the athlete's subscription, so it has no per-token price here.
PROVIDERS: dict[str, dict[str, Any]] = {
    "openai": {
        "registration": "dynamic",
        "redirect": "loopback",
        "authorize_url": "https://auth.openai.com/api/accounts/authorize",
        "token_url": "https://auth.openai.com/api/accounts/oauth/token",
        "revocation_url": "https://auth.openai.com/api/accounts/oauth/revoke",
        "issuer": "https://auth.openai.com",
        "jwks_uri": "",  # from the issuer's discovery document
        "scopes": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct",
        "required_scope": "chatgpt.tokens.use.direct",
        "resource": "https://api.openai.com/v1",
        "base_url": "https://api.openai.com/v1",
        "api": "responses",
        "plan": True,
        # Where the athlete sees and limits this app's use of the plan (OpenAI's guidelines).
        "manage_url": "https://chatgpt.com/settings/usage",
    },
    "anthropic": {
        "registration": "static",
        "redirect": "portal",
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


def _client_doc(provider: str) -> str:
    return f"signin_{provider}_client"


def _used_doc(provider: str) -> str:
    return f"signin_{provider}_used"


def _store(rt):
    from vibesynergy.coach_runner import settings as runner_settings

    return runner_settings.store(rt)


def config(rt, provider: str) -> dict[str, Any]:
    """The provider's table with ``[coach_runner.signin.<provider>]`` on top."""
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
    if out["registration"] == "static" or out.get("client_id"):
        # An installer's own client id makes it a registered client, also for OpenAI.
        out["registration"] = "static"
    return out


def missing(rt, provider: str) -> str | None:
    """Why a sign-in cannot start, as a code the page translates; None when it can."""
    cfg = config(rt, provider)
    if not cfg["enabled"]:
        return "switched_off"
    if cfg["registration"] == "static" and not str(cfg.get("client_id") or "").strip():
        return "no_client_id"
    for key in ("authorize_url", "token_url"):
        if not oauth_pkce.secure_url(cfg.get(key)):
            return "no_endpoints"
    for key in ("base_url", "revocation_url", "jwks_uri"):
        if cfg.get(key) and not oauth_pkce.secure_url(cfg[key]):
            return "no_endpoints"
    if cfg["api"] == "responses" and not cfg.get("base_url"):
        return "no_endpoints"
    return None


def host_id(rt) -> str:
    """This installation's host id for OpenAI (``ext_agent_host_id``): made once, random,
    never anything about the athlete."""
    store = _store(rt)
    with store.lock(HOST_DOC):
        found = (store.get(HOST_DOC) or {}).get("id")
        if not found:
            found = f"urn:uuid:{uuid.uuid4()}"
            store.set(HOST_DOC, {"id": found})
    return str(found)


def redirect_uri(rt, provider: str) -> str:
    """Where the provider sends the browser back."""
    from vibesynergy.portal.hosts import canonical_url

    settings = rt.settings
    port = settings.portal.get("port", DEFAULT_PORTAL_PORT)
    if config(rt, provider)["redirect"] == "loopback":
        return f"http://127.0.0.1:{port}{CALLBACK_PATH}"
    return (canonical_url(settings) or f"http://127.0.0.1:{port}") + CALLBACK_PATH


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def start(rt, provider: str, *, session_id: str | None, page_origin: str | None) -> dict:
    """The provider's sign-in address, and whether the browser comes back by itself
    (``auto``: the page runs on the callback's own address) or the athlete pastes the
    address it lands on (``paste``)."""
    reason = missing(rt, provider)
    if reason:
        raise OAuthError(reason, "Sign-in is not set up for this provider")
    cfg = config(rt, provider)
    redirect = redirect_uri(rt, provider)
    issued = (_store(rt).get(_client_doc(provider)) or {}).get("client_id")
    registering = cfg["registration"] == "dynamic" and not issued
    client_id = (
        str(cfg["client_id"])
        if cfg["registration"] == "static"
        else (DYNAMIC_CLIENT if registering else str(issued))
    )
    pending = oauth_pkce.begin(
        _store(rt),
        LOGIN_DOC,
        redirect_uri=redirect,
        session_id=session_id,
        extra={"provider": provider, "client_id": client_id, "registering": registering},
    )
    params = {
        "response_type": "code",
        "client_id": client_id,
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
    if provider == "openai":
        params["ext_agent_host_id"] = host_id(rt)
        if registering:
            params["agent_name_hint"] = APP_NAME
    mode = "auto" if page_origin and _origin(redirect) == page_origin.lower() else "paste"
    return {"url": f"{cfg['authorize_url']}?{urlencode(params)}", "mode": mode}


def _check_id_token(
    cfg: dict[str, Any], body: dict[str, Any], client_id: str, nonce: str, http: httpx2.Client
) -> dict[str, Any]:
    """The verified claims of the ID token (signature against the provider's published keys,
    issuer, audience, expiry, nonce); {} when the sign-in asked for none. Fail closed: an
    ID token that cannot be checked is refused."""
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
        str(token), keys_url=keys_url, issuer=issuer, client_id=client_id, nonce=nonce, client=http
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
    check_session: bool = True,
    client: httpx2.Client | None = None,
) -> str:
    """The callback (or a pasted callback address): check state and session, take the
    issued client id, trade the code for tokens and save them. Returns the provider."""
    store = _store(rt)
    state = params.get("state", "")
    pending = oauth_pkce.take_pending(
        store, LOGIN_DOC, state, session_id=session_id, check_session=check_session
    )
    provider = str(pending.get("provider") or "")
    cfg = config(rt, provider)
    if params.get("error"):
        raise OAuthError("denied", "The sign-in was cancelled")
    code = params.get("code", "")
    if not code:
        raise OAuthError("denied", "The sign-in was cancelled")
    client_id = str(pending["client_id"])
    returned = params.get("client_id", "")
    if pending.get("registering"):
        if not returned or returned == DYNAMIC_CLIENT:
            raise OAuthError("register_failed", "The provider did not register VibeSynergy")
        client_id = returned
        # Kept before the exchange, so a retry signs in again instead of registering anew.
        store.set(_client_doc(provider), {"client_id": client_id, "at": time.time()})
    elif returned and returned != client_id:
        # Another account (with its own registration) signed in: forget the kept client id,
        # so the next attempt registers again instead of failing the same way for good.
        if cfg["registration"] == "dynamic":
            store.delete(_client_doc(provider))
        raise OAuthError("state_invalid", "The sign-in came back for another registration")
    form = {
        "grant_type": "authorization_code",
        "code": code,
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
    # The account is the ID token's subject; the registration is kept with it.
    account = str(claims.get("sub") or "")
    store.set(_client_doc(provider), {"client_id": client_id, "sub": account, "at": time.time()})
    with store.lock(_tokens_doc(provider)):
        oauth_pkce.save_tokens(
            store,
            _tokens_doc(provider),
            body,
            keep={"client_id": client_id, "sub": account, "linked_at": utc_now().isoformat()},
        )
    _audit(rt, "coach_runner.signin.linked", provider)
    _forget_model_list(rt, provider)
    return provider


def paste(rt, address: str, *, session_id: str | None, client=None) -> str:
    """The address the browser landed on after signing in, pasted into the portal."""
    text = (address or "").strip()
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.path.endswith(CALLBACK_PATH):
        raise OAuthError(
            "bad_address", "Paste the whole address from the address bar after signing in"
        )
    query = {k: v[0] for k, v in parse_qs(parts.query).items() if v}
    return complete(rt, query, session_id=session_id, check_session=True, client=client)


def linked(rt, provider: str) -> bool:
    if provider not in PROVIDERS:
        return False
    tokens = _store(rt).get(_tokens_doc(provider))
    return isinstance(tokens, dict) and bool(tokens.get("access_token"))


def access_token(rt, provider: str, *, rejected: str | None = None, client=None) -> str:
    """A valid access token for the provider's API; refreshed under the lock when needed.
    A refresh the provider refuses ends the link here (sign in again)."""
    cfg = config(rt, provider)
    store = _store(rt)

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
            return oauth_pkce.token_request(cfg["token_url"], form, http)
        finally:
            if own:
                http.close()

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
        if cfg["registration"] == "dynamic":
            # The next sign-in registers again, so it may be another account.
            store.delete(_client_doc(provider))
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
    """What the card shows; never a code, token or client id."""
    tokens = _store(rt).get(_tokens_doc(provider)) or {}
    used = _store(rt).get(_used_doc(provider)) or {}
    cfg = config(rt, provider)
    return {
        "available": missing(rt, provider) is None,
        "missing": missing(rt, provider),
        "linked": bool(tokens.get("access_token")),
        "linked_at": _iso(tokens.get("linked_at")),
        "last_used": _iso(used.get("at")),
        "plan": bool(cfg.get("plan")),
        "revocable": bool(cfg.get("revocation_url")),
        "manage_url": cfg.get("manage_url") or None,
    }


def statuses(rt) -> dict[str, dict[str, Any]]:
    return {p: status(rt, p) for p in PROVIDERS}


def log_outcome(result: str, *, has_code: bool, has_error: bool) -> None:
    """One log line per callback: the outcome code only, never a code or token."""
    log.info(
        "OAuth callback coach sign-in: outcome=%s has_code=%s has_error=%s",
        result if result.replace("_", "").isalnum() else "other",
        has_code,
        has_error,
    )
