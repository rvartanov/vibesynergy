"""Login API for the portal (query/auth.py). JSON in and out; the page is ``/login``.

Links in mail carry their token after ``#`` (``/login#link=…``, ``/login#reset=…``): the
token never reaches a server log, and a mail scanner that opens links cannot spend it. The
page posts it here. Answers to "send me a link" are the same whether the address is known
or not.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any
from urllib.parse import urlencode

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.engine import Connection

from vibesynergy.portal.auth_gate import COOKIE, auth_required, cookie_value
from vibesynergy.query import auth, openid_sign_in, passkey


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(_Body):
    email: str
    password: str


class Email(_Body):
    email: str


class Code(_Body):
    code: str


class Token(_Body):
    token: str


class Reset(_Body):
    token: str
    password: str


class Password(_Body):
    password: str
    current: str | None = None


class MailOn(_Body):
    on: bool
    current: str | None = None


class Recheck(_Body):
    current: str | None = None


class SessionId(_Body):
    id: str


class PasskeyAnswer(_Body):
    credential: dict[str, Any]


class PasskeyNew(_Body):
    credential: dict[str, Any]
    name: str = ""


class PasskeyId(_Body):
    id: int


class Shown(_Body):
    id: str


class SignInStart(_Body):
    next: str = "/"


PASSKEY_COOKIE = "vs_passkey"
PASSKEY_PATH = "/auth/passkey"
OPENID_COOKIE = "vs_openid"
OPENID_PATH = "/auth/openid"
MAX_LOGOUT_MESSAGE = 32 * 1024

# What a refused sign-in through your own service says (static/i18n/nl/1139-sign-in-service.json).
_OPENID = {
    "off": "This way to log in is off.",
    "unavailable": "The sign-in service does not answer. Log in another way.",
    "expired": "This took too long or was started elsewhere. Try again.",
    "taken": "Your account is already connected.",
    "address": "This works only on the portal's own address.",
    "password": "Choose a password for VibeSynergy first, so you always have another way in.",
}

# What a refused attempt says: this address is locked, or the email asks for a short wait.
_LOCKED = {
    "client": "Too many attempts. Try again in 15 minutes.",
    "email": "Too many attempts. Wait a minute and try again.",
}


def _client(request: Request, rt) -> str:
    """The visitor's address, resolved by ``core.client_ip`` through ``[server]
    trusted_proxies``; a peer that is not a trusted proxy is taken as it is, so a header a
    visitor sends cannot pick the address that the failed-attempt limits count."""
    from vibesynergy.core.client_ip import client_address, trusted_networks

    peer = request.client.host if request.client else None
    networks = trusted_networks(rt.settings.server)
    return client_address(peer, request.headers, networks)[:64]


def _secure(request: Request) -> bool:
    host = (request.url.hostname or "").lower()
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return proto == "https" or host not in ("localhost", "127.0.0.1", "::1")


def _with_session(request: Request, body: dict[str, Any], token: str) -> JSONResponse:
    response = JSONResponse(body)
    set_session_cookie(response, request, token)
    return response


def _cleared(body: dict[str, Any]) -> JSONResponse:
    response = JSONResponse(body)
    response.delete_cookie(COOKIE, path="/")
    return response


def _base_url(rt, request: Request) -> str:
    """Where links in mail point: the canonical address (#117), whatever name the request
    came in on, so a link asked for on the tailnet opens on your own domain and logs you
    in there. Never the Host header. Without any address: this computer, on the portal
    port (the only place such a portal is reached)."""
    from vibesynergy.core.config import DEFAULT_PORTAL_PORT
    from vibesynergy.portal.hosts import canonical_url

    settings = rt.settings
    port = settings.portal.get("port", DEFAULT_PORTAL_PORT)
    return canonical_url(settings) or f"http://localhost:{port}"


def _mail(rt, to: str, subject: str, body: str) -> bool:
    from vibesynergy import mailer

    try:
        if not mailer.configured(rt.settings):
            return False
        mailer.send(rt.settings, to, subject, body)
        return True
    except Exception as exc:
        logging.getLogger(__name__).warning("Auth mail failed: %s", type(exc).__name__)
        return False


def _lang(request: Request) -> str:
    from vibesynergy.i18n import request_language

    return "nl" if request_language(request) == "nl" else "en"


TEXT = {
    "link": {
        "nl": (
            "Inloggen bij VibeSynergy",
            "Log in met deze link (15 minuten geldig, één keer te gebruiken):\n\n{url}\n\n"
            "Heb je dit niet aangevraagd? Dan kun je deze mail negeren.",
        ),
        "en": (
            "Log in to VibeSynergy",
            "Log in with this link (valid for 15 minutes, once):\n\n{url}\n\n"
            "Didn't ask for this? Then you can ignore this mail.",
        ),
    },
    "reset": {
        "nl": (
            "Nieuw wachtwoord voor VibeSynergy",
            "Kies een nieuw wachtwoord met deze link (15 minuten geldig):\n\n{url}\n\n"
            "Heb je dit niet aangevraagd? Dan blijft je wachtwoord gewoon zoals het is.",
        ),
        "en": (
            "New password for VibeSynergy",
            "Choose a new password with this link (valid for 15 minutes):\n\n{url}\n\n"
            "Didn't ask for this? Then your password stays as it is.",
        ),
    },
    "code": {
        "nl": (
            "Je inlogcode voor VibeSynergy",
            "Je code: {code}\n\nDeze code is 10 minuten geldig.",
        ),
        "en": (
            "Your VibeSynergy login code",
            "Your code: {code}\n\nThis code is valid for 10 minutes.",
        ),
    },
    "new_login": {
        "nl": (
            "Nieuwe login bij VibeSynergy",
            "Er is net ingelogd bij VibeSynergy. Bron: {client}.\n\nWas jij dit niet? Kies dan "
            "een nieuw wachtwoord en log overal uit (Instellingen → Account).",
        ),
        "en": (
            "New login to VibeSynergy",
            "Someone just logged in to VibeSynergy. Source: {client}.\n\nWasn't this you? Choose a "
            "new password and log out everywhere (Settings → Account).",
        ),
    },
    "passkey_added": {
        "nl": (
            "Nieuwe toegangssleutel bij VibeSynergy",
            "Er is net een toegangssleutel (passkey) toegevoegd aan je VibeSynergy-account: "
            "{name}. Bron: {client}. Daarmee kun je inloggen zonder wachtwoord en tweede stap."
            "\n\nWas jij dit niet? Verwijder hem in Instellingen → Account, kies een nieuw "
            "wachtwoord en log overal uit.",
        ),
        "en": (
            "New passkey for VibeSynergy",
            "A passkey was just added to your VibeSynergy account: {name}. Source: {client}. It "
            "logs in without the password and the second step.\n\nWasn't this you? Remove it "
            "in Settings → Account, choose a new password and log out everywhere.",
        ),
    },
    "passkey_removed": {
        "nl": (
            "Toegangssleutel verwijderd bij VibeSynergy",
            "Er is net een toegangssleutel (passkey) verwijderd uit je VibeSynergy-account: "
            "{name}. Bron: {client}. Je wachtwoord en tweede stap werken gewoon."
            "\n\nWas jij dit niet? Kies een nieuw wachtwoord en log overal uit "
            "(Instellingen → Account).",
        ),
        "en": (
            "Passkey removed from VibeSynergy",
            "A passkey was just removed from your VibeSynergy account: {name}. Source: {client}. "
            "Your password and second step keep working.\n\nWasn't this you? Choose a new "
            "password and log out everywhere (Settings → Account).",
        ),
    },
    "service_added": {
        "nl": (
            "Inlogdienst gekoppeld aan VibeSynergy",
            "Je VibeSynergy-account is net gekoppeld aan {name}. Bron: {client}. Daarmee kun je "
            "inloggen zonder je wachtwoord van VibeSynergy.\n\nWas jij dit niet? Ontkoppel in "
            "Instellingen → Account, kies een nieuw wachtwoord en log overal uit.",
        ),
        "en": (
            "Sign-in service connected to VibeSynergy",
            "Your VibeSynergy account was just connected to {name}. Source: {client}. It logs in "
            "without your VibeSynergy password.\n\nWasn't this you? Disconnect it in Settings → "
            "Account, choose a new password and log out everywhere.",
        ),
    },
    "service_removed": {
        "nl": (
            "Inlogdienst ontkoppeld van VibeSynergy",
            "Je VibeSynergy-account is net ontkoppeld van {name}. Bron: {client}. Je wachtwoord "
            "werkt gewoon.\n\nWas jij dit niet? Kies een nieuw wachtwoord en log overal uit "
            "(Instellingen → Account).",
        ),
        "en": (
            "Sign-in service disconnected from VibeSynergy",
            "Your VibeSynergy account was just disconnected from {name}. Source: {client}. Your "
            "password keeps working.\n\nWasn't this you? Choose a new password and log out "
            "everywhere (Settings → Account).",
        ),
    },
    "mfa_totp_added": {
        "nl": (
            "Authenticator-app aangezet bij VibeSynergy",
            "Bij je VibeSynergy-account is net een authenticator-app aangezet als tweede stap. "
            "Bron: {client}.\n\nWas jij dit niet? Kies een nieuw wachtwoord en log overal uit "
            "(Instellingen → Account).",
        ),
        "en": (
            "Authenticator app turned on for VibeSynergy",
            "An authenticator app was just turned on as a second step for your VibeSynergy "
            "account. Source: {client}.\n\nWasn't this you? Choose a new password and log out "
            "everywhere (Settings → Account).",
        ),
    },
    "mfa_totp_removed": {
        "nl": (
            "Authenticator-app uitgezet bij VibeSynergy",
            "Bij je VibeSynergy-account is net de authenticator-app als tweede stap uitgezet. "
            "Bron: {client}.\n\nWas jij dit niet? Kies een nieuw wachtwoord en log overal uit "
            "(Instellingen → Account).",
        ),
        "en": (
            "Authenticator app turned off for VibeSynergy",
            "The authenticator app as a second step was just turned off for your VibeSynergy "
            "account. Source: {client}.\n\nWasn't this you? Choose a new password and log out "
            "everywhere (Settings → Account).",
        ),
    },
    "mfa_mail_added": {
        "nl": (
            "Code per mail aangezet bij VibeSynergy",
            "Bij je VibeSynergy-account is net een code per mail aangezet als tweede stap. "
            "Bron: {client}.\n\nWas jij dit niet? Kies een nieuw wachtwoord en log overal uit "
            "(Instellingen → Account).",
        ),
        "en": (
            "Code by mail turned on for VibeSynergy",
            "A code by mail was just turned on as a second step for your VibeSynergy account. "
            "Source: {client}.\n\nWasn't this you? Choose a new password and log out everywhere "
            "(Settings → Account).",
        ),
    },
    "mfa_mail_removed": {
        "nl": (
            "Code per mail uitgezet bij VibeSynergy",
            "Bij je VibeSynergy-account is net de code per mail als tweede stap uitgezet. "
            "Bron: {client}.\n\nWas jij dit niet? Kies een nieuw wachtwoord en log overal uit "
            "(Instellingen → Account).",
        ),
        "en": (
            "Code by mail turned off for VibeSynergy",
            "The code by mail as a second step was just turned off for your VibeSynergy "
            "account. Source: {client}.\n\nWasn't this you? Choose a new password and log out "
            "everywhere (Settings → Account).",
        ),
    },
}


def _send(rt, request: Request, kind: str, to: str, **values: str) -> bool:
    lang = _lang(request)
    subject, body = TEXT[kind][lang]
    if "client" in values:  # the address, the device and browser, or "via the proxy"
        from vibesynergy.core.client_ip import describe_source

        values["client"] = describe_source(
            values["client"], request.headers.get("user-agent"), lang
        )
    return _mail(rt, to, subject, body.format(**values))


# --- the sign-in steps, shared by /login and the MCP approve page (api/oauth.py, #298) ----


@dataclass(frozen=True)
class Step:
    """Where a passed password, link or code leads: a full session (``done``, or
    ``password`` when none is set yet) or a wait for the second factor (``mfa``).
    ``method`` is the one asked for first, ``methods`` all that are on."""

    next: str
    token: str
    method: str | None = None
    methods: tuple[str, ...] = ()


@dataclass(frozen=True)
class Refusal:
    error: str
    status: int


def audit_event(rt, action: str, request: Request, outcome: str = "ok") -> None:
    auth.audit(rt.engine, action, _client(request, rt), outcome)


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(auth.SESSION_MAX.total_seconds()),
        httponly=True,
        secure=_secure(request),
        samesite="lax",
        path="/",
    )


def start_session(
    rt,
    request: Request,
    account_id: int,
    *,
    pending_token: str | None = None,
    reset_hash: str | None = None,
    passkey: bool = False,
    service: openid_sign_in.Grant | None = None,
    still: Callable[[Connection], None] | None = None,
    strong: bool = False,
) -> Step:
    """A password, link or code passed: a full session, or a wait for the second factor.
    Always a new token, never the one the browser brought (no session fixation). A passkey
    replaces the second step (#405): it is something you have, unlocked by something you
    are or know. ``service``: it came through your own sign-in service (#1139), which replaces
    the second step only when it says the sign-in was a ``strong`` one. ``still`` may refuse at
    the last moment (``auth.new_session``); then the session the browser had stays."""
    engine = rt.engine
    openid = service.columns() if service else None
    before = cookie_value(request.scope)
    acc = auth.account(engine)
    assert acc is not None
    client, agent = _client(request, rt), request.headers.get("user-agent", "")
    if pending_token is None and auth.methods(acc) and not (passkey or (service and strong)):
        token = auth.new_session(
            engine,
            account_id,
            mfa_ok=False,
            client=client,
            agent=agent,
            openid=openid,
            still=still,
        )
        auth.end_session(engine, before)
        if reset_hash is not None:
            auth.hold_reset(rt.settings, token, reset_hash)
        # The app is asked for first; the mail code goes out only when it is the one to
        # use (or when asked for, /auth/mfa/send).
        if auth.default_method(acc) == "mail":
            send_mfa_mail(rt, request, acc, auth._hash(token))
        return Step("mfa", token, auth.default_method(acc), tuple(auth.methods(acc)))
    if pending_token is not None:
        auth.finish_reset(engine, rt.settings, pending_token)  # a reset waiting for this factor
        token = auth.complete_mfa(engine, pending_token, client=client, agent=agent)
    else:
        token = auth.new_session(
            engine,
            account_id,
            mfa_ok=True,
            client=client,
            agent=agent,
            openid=openid,
            still=still,
        )
        auth.end_session(engine, before)
    way = ".passkey" if passkey else ".service" if service else ""
    audit_event(rt, f"auth.login{way}", request)
    _send(rt, request, "new_login", acc["email"], client=client)
    return Step("password" if not acc["password_hash"] else "done", token)


def send_mfa_mail(rt, request: Request, acc: dict[str, Any], session_id: str) -> bool:
    if not auth.mail_allowed(rt.engine, "code", _client(request, rt)):
        return False
    code = auth.issue_token(rt.engine, acc["id"], auth.mfa_mail_purpose(session_id), auth.CODE_TTL)
    _send(rt, request, "code", acc["email"], code=code)
    return True


def check_login(rt, request: Request, email: str, password: str) -> int | Refusal:
    """The password check with the brake on failed attempts: the account id, or why not."""
    engine = rt.engine
    client = _client(request, rt)
    if reason := auth.lock_reason(engine, email, client):
        audit_event(rt, "auth.login", request, "locked")
        return Refusal(_LOCKED[reason], 429)
    acc = auth.account(engine)
    ok = bool(
        acc
        and acc["email"] == email.strip().lower()
        and auth.verify_password(password, acc["password_hash"])
    )
    if not acc or acc["email"] != email.strip().lower():
        auth.verify_password(password, None)  # same time as a real check
    auth.note_attempt(engine, email, client, ok)
    if not ok:
        audit_event(rt, "auth.login", request, "refused")
        return Refusal("That email address or password is not right.", 401)
    assert acc is not None
    return acc["id"]


def check_code(rt, request: Request, pending_token: str | None, code: str) -> int | Refusal:
    """The second factor for a session that waits for it, with the same brake."""
    engine = rt.engine
    current = auth.session(engine, pending_token, touch=False)
    acc = auth.account(engine)
    if current is None or current.mfa_ok or acc is None:
        return Refusal("The login has expired. Start again.", 401)
    client = _client(request, rt)
    if reason := auth.lock_reason(engine, acc["email"], client):
        return Refusal(_LOCKED[reason], 429)
    ok = auth.check_second_factor(engine, rt.settings, acc["id"], code, current.id)
    auth.note_attempt(engine, acc["email"], client, ok)
    if not ok:
        audit_event(rt, "auth.mfa", request, "refused")
        return Refusal("That code is not right.", 401)
    return acc["id"]


def send_login_link(rt, request: Request, email: str, url: Callable[[str], str]) -> None:
    """Mail a one-time login link when the address is the account's; silent otherwise.
    ``url`` turns the token into the link (after ``#``, so it never reaches a log)."""
    engine = rt.engine
    acc = auth.account(engine)
    if (
        acc
        and acc["email"] == email.strip().lower()
        and auth.mail_allowed(engine, "link", _client(request, rt))
    ):
        token = auth.issue_token(engine, acc["id"], "login", auth.LINK_TTL)
        _send(rt, request, "link", acc["email"], url=url(token))
        audit_event(rt, "auth.link.sent", request)


def use_login_link(rt, request: Request, token: str) -> int | Refusal:
    account_id = auth.use_token(rt.engine, token, "login") or auth.use_token(
        rt.engine, token, "setup"
    )
    if account_id is None:
        audit_event(rt, "auth.link.used", request, "refused")
        return Refusal("This link has expired or was used. Ask for a new one.", 401)
    return account_id


def recheck_password(rt, request: Request, password: str | None) -> Refusal | None:
    """Asking the password again for a change that matters (how you log in, a new access
    token), with the same brake as the login itself: a stolen open session alone cannot
    lock you out. None when it is right, or when no password is set yet."""
    engine = rt.engine
    acc = auth.account(engine)
    if acc is None or not acc["password_hash"]:
        return None
    client = _client(request, rt)
    if reason := auth.lock_reason(engine, acc["email"], client):
        return Refusal(_LOCKED[reason], 429)
    ok = auth.verify_password(password or "", acc["password_hash"])
    auth.note_attempt(engine, acc["email"], client, ok)
    if not ok:
        audit_event(rt, "auth.recheck", request, "refused")
        return Refusal("Your current password is not right.", 401)
    return None


def build_auth_router(rt) -> APIRouter:
    router = APIRouter()
    engine = rt.engine

    def finish(
        request: Request,
        account_id: int,
        *,
        pending_token: str | None = None,
        reset_hash: str | None = None,
    ) -> JSONResponse:
        """``reset_hash``: a reset's new password, stored once the second factor passed."""
        step = start_session(
            rt, request, account_id, pending_token=pending_token, reset_hash=reset_hash
        )
        body: dict[str, Any] = {"next": step.next}
        if step.method:
            body["method"] = step.method
            body["methods"] = list(step.methods)
        return _with_session(request, body, step.token)

    def openid_blocker(found: openid_sign_in.Service, request: Request) -> str | None:
        if openid_sign_in.on_own_address(found, request.headers.get("host")):
            return None
        return _OPENID["address"]

    def refused(result: Refusal) -> JSONResponse:
        return JSONResponse({"error": result.error}, result.status)

    def audit(action: str, request: Request, outcome: str = "ok") -> None:
        audit_event(rt, action, request, outcome)

    @router.get("/auth/state")
    def state(request: Request) -> dict[str, Any]:
        acc = auth.account(engine)
        current = auth.session(engine, cookie_value(request.scope), touch=False)
        found = openid_sign_in.service(rt.settings)
        return {
            "service": {"name": found.name, "blocker": openid_blocker(found, request)}
            if found
            else None,
            "required": auth_required(rt.settings),
            "account": acc is not None,
            "logged_in": bool(current and current.mfa_ok),
            "mfa_pending": bool(current and not current.mfa_ok),
            "method": auth.default_method(acc) if acc and current else None,
            "methods": auth.methods(acc) if acc and current else None,
            "password_set": bool(acc and acc["password_hash"]) if current else None,
        }

    @router.post("/auth/login")
    def login(body: Login, request: Request) -> JSONResponse:
        result = check_login(rt, request, body.email, body.password)
        if isinstance(result, Refusal):
            return refused(result)
        return finish(request, result)

    @router.post("/auth/mfa")
    def mfa(body: Code, request: Request) -> JSONResponse:
        token = cookie_value(request.scope)
        result = check_code(rt, request, token, body.code)
        if isinstance(result, Refusal):
            return refused(result)
        return finish(request, result, pending_token=token)

    @router.post("/auth/mfa/send")
    def mfa_send(request: Request) -> JSONResponse:
        """ "Send a code by mail instead": for a session that waits for its second step, when
        the mail code is one of the methods. A few per quarter of an hour."""
        current = auth.session(engine, cookie_value(request.scope), touch=False)
        acc = auth.account(engine)
        if current is None or current.mfa_ok or acc is None or not acc["mfa_mail"]:
            return JSONResponse({"error": "The login has expired. Start again."}, 401)
        if not send_mfa_mail(rt, request, acc, current.id):
            return JSONResponse({"error": "Too many mails. Try again in a little while."}, 429)
        audit("auth.mfa.mail.sent", request)
        return JSONResponse({"sent": True})

    @router.post("/auth/link")
    def send_link(body: Email, request: Request) -> dict[str, Any]:
        base = _base_url(rt, request)
        send_login_link(rt, request, body.email, lambda token: f"{base}/login#link={token}")
        return {"sent": True}  # the same answer for any address

    @router.post("/auth/link/use")
    def use_link(body: Token, request: Request) -> JSONResponse:
        result = use_login_link(rt, request, body.token)
        if isinstance(result, Refusal):
            return refused(result)
        return finish(request, result)

    @router.post("/auth/reset")
    def send_reset(body: Email, request: Request) -> dict[str, Any]:
        acc = auth.account(engine)
        if (
            acc
            and acc["email"] == body.email.strip().lower()
            and auth.mail_allowed(engine, "reset", _client(request, rt))
        ):
            token = auth.issue_token(engine, acc["id"], "reset", auth.LINK_TTL)
            _send(
                rt,
                request,
                "reset",
                acc["email"],
                url=f"{_base_url(rt, request)}/login#reset={token}",
            )
            audit("auth.reset.sent", request)
        return {"sent": True}

    @router.post("/auth/reset/use")
    def use_reset(body: Reset, request: Request) -> JSONResponse:
        acc = auth.account(engine)
        if acc is None:
            return JSONResponse(
                {"error": "This link has expired or was used. Ask for a new one."}, 401
            )
        auth.check_password(body.password, acc["email"])  # before spending the link
        account_id = auth.use_token(engine, body.token, "reset")
        if account_id is None:
            return JSONResponse(
                {"error": "This link has expired or was used. Ask for a new one."}, 401
            )
        audit("auth.reset.used", request)
        if auth.methods(acc):
            # The second factor first (#310): the new password is stored when it passes.
            return finish(request, account_id, reset_hash=auth.hash_password(body.password))
        auth.set_password(engine, account_id, body.password)  # ends every session and link
        return finish(request, account_id)

    # --- logged in (the gate lets /auth through, so each route checks the session) ---------

    def me(request: Request) -> tuple[str, auth.Session]:
        token = cookie_value(request.scope)
        current = auth.session(engine, token, touch=False)
        if current is None or not current.mfa_ok or token is None:
            raise HTTPException(status_code=401, detail="Log in first.")
        return token, current

    def recheck(request: Request, password: str | None) -> None:
        if result := recheck_password(rt, request, password):
            if result.status == 429:
                raise HTTPException(status_code=429, detail=result.error)
            raise auth.AuthError(result.error)

    @router.post("/auth/password")
    def change_password(body: Password, request: Request) -> dict[str, Any]:
        _, current = me(request)
        recheck(request, body.current)
        auth.set_password(engine, current.account_id, body.password, keep=current.id)
        audit("auth.password", request)
        return {"ok": True}

    @router.post("/auth/logout")
    def logout(request: Request) -> JSONResponse:
        auth.end_session(engine, cookie_value(request.scope))
        openid_sign_in.prune(engine, rt.settings)
        return _cleared({"ok": True})

    @router.post("/auth/logout-all")
    def logout_all(request: Request) -> JSONResponse:
        _, current = me(request)
        auth.end_all_sessions(engine, current.account_id)
        audit("auth.logout_all", request)
        return _cleared({"ok": True})

    @router.get("/auth/account")
    def account_page(request: Request) -> dict[str, Any]:
        token, current = me(request)
        acc = auth.account(engine)
        assert acc is not None
        from vibesynergy import mailer

        found = auth.pending_totp(rt.settings, current.id)
        outside = openid_sign_in.service(rt.settings)
        link = openid_sign_in.connected(engine, acc["id"], outside) if outside else None
        waiting = openid_sign_in.held(engine, outside, current.id) if outside else None
        return {
            "email": acc["email"],
            "mfa": auth.methods(acc),
            "password_set": bool(acc["password_hash"]),
            "backup_codes_left": auth.backup_codes_left(rt.settings) if acc["mfa_totp"] else None,
            "totp_pending": (
                {
                    **found,
                    "uri": auth.otpauth_uri(found["secret"], acc["email"]),
                }
                if found
                else None
            ),
            "mail_configured": mailer.configured(rt.settings),
            "sessions": auth.sessions(engine, current.account_id, token),
            "passkeys": passkey.passkeys(engine, current.account_id),
            "service": {
                "name": outside.name,
                "blocker": openid_blocker(outside, request),
                "connected": {"name": link["name"], "at": link["connected_at"].isoformat()}
                if link
                else None,
                "waiting": {"name": waiting["name"], "id": waiting["state"]}
                if waiting and not link
                else None,
            }
            if outside
            else None,
        }

    @router.post("/auth/totp/start")
    def totp_start(body: Recheck, request: Request) -> dict[str, Any]:
        _, current = me(request)
        recheck(request, body.current)
        acc = auth.account(engine)
        assert acc is not None
        secret = auth.start_totp(rt.settings, current.id)
        return {"secret": secret, "uri": auth.otpauth_uri(secret, acc["email"])}

    @router.post("/auth/totp/cancel")
    def totp_cancel(request: Request) -> dict[str, Any]:
        _, current = me(request)
        auth.cancel_totp(rt.settings, current.id)
        return {"ok": True}

    @router.post("/auth/totp/confirm")
    def totp_confirm(body: Code, request: Request) -> dict[str, Any]:
        _, current = me(request)
        codes = auth.confirm_totp(engine, rt.settings, current.account_id, body.code, current.id)
        audit("auth.mfa.totp", request)
        security_mail(request, "mfa_totp_added")
        return {"backup_codes": codes}

    @router.post("/auth/totp/off")
    def totp_off(body: Recheck, request: Request) -> dict[str, Any]:
        _, current = me(request)
        recheck(request, body.current)
        acc = auth.account(engine)
        if acc and acc["mfa_totp"]:
            auth.disable_totp(engine, rt.settings, current.account_id)
            audit("auth.mfa.totp.off", request)
            security_mail(request, "mfa_totp_removed")
        return {"ok": True}

    @router.post("/auth/mfa/mail")
    def mfa_mail(body: MailOn, request: Request) -> dict[str, Any]:
        _, current = me(request)
        recheck(request, body.current)
        acc = auth.account(engine)
        was = bool(acc and acc["mfa_mail"])
        auth.set_mail_mfa(engine, rt.settings, current.account_id, body.on)
        audit("auth.mfa.mail" if body.on else "auth.mfa.mail.off", request)
        if body.on != was:
            security_mail(request, "mfa_mail_added" if body.on else "mfa_mail_removed")
        return {"ok": True}

    @router.post("/auth/sessions/end")
    def end_one(body: SessionId, request: Request) -> dict[str, Any]:
        _, current = me(request)
        return {"ended": auth.end_session_by_prefix(engine, current.account_id, body.id)}

    # --- passkeys (#405) ---------------------------------------------------------------------
    # Each ceremony is bound to this browser by its own short-lived cookie, and its origin
    # and relying-party id come from the config (query/passkey.py). The writes go through
    # the same portal header and same-origin check as every other route (PortalGuard).

    def ceremony(request: Request, cookie: str, options: dict[str, Any]) -> JSONResponse:
        response = JSONResponse(options)
        response.set_cookie(
            PASSKEY_COOKIE,
            cookie,
            max_age=int(passkey.CHALLENGE_TTL.total_seconds()),
            httponly=True,
            secure=_secure(request),
            samesite="strict",
            path=PASSKEY_PATH,
        )
        return response

    def security_mail(request: Request, kind: str, name: str = "") -> None:
        """Like the mail on a new login: a passkey or a second-step method is a way in or a
        guard on it, so adding or removing one is told to the account's address (with the
        source address and device)."""
        acc = auth.account(engine)
        if acc is not None:
            _send(rt, request, kind, acc["email"], name=name, client=_client(request, rt))

    def ceremony_done(response: JSONResponse) -> JSONResponse:
        response.delete_cookie(PASSKEY_COOKIE, path=PASSKEY_PATH)
        return response

    @router.post("/auth/passkey/signin/start")
    def passkey_signin_start(request: Request) -> JSONResponse:
        client = _client(request, rt)
        if auth.lock_reason(engine, "", client) == "client" or not auth.ceremony_allowed(
            engine, client
        ):
            return JSONResponse({"error": _LOCKED["client"]}, 429)
        try:
            cookie, options = passkey.begin_signin(
                engine, rt.settings, request.headers.get("origin")
            )
        except passkey.PasskeyError as exc:
            return JSONResponse({"error": str(exc)}, 400)
        return ceremony(request, cookie, options)

    @router.post("/auth/passkey/signin")
    def passkey_signin(body: PasskeyAnswer, request: Request) -> JSONResponse:
        """A passkey instead of the password and its second step, with the same brake on
        failed attempts and the same audit log."""
        acc = auth.account(engine)
        if acc is None:
            return ceremony_done(JSONResponse({"error": passkey.NOT_KNOWN}, 401))
        client = _client(request, rt)
        if reason := auth.lock_reason(engine, acc["email"], client):
            audit("auth.login.passkey", request, "locked")
            return ceremony_done(JSONResponse({"error": _LOCKED[reason]}, 429))
        try:
            account_id = passkey.finish_signin(
                engine, request.cookies.get(PASSKEY_COOKIE), body.credential
            )
        except passkey.PasskeyError as exc:
            if exc.kind != "expired":
                auth.note_client_attempt(engine, client, False)
            audit("auth.login.passkey", request, exc.kind)
            return ceremony_done(JSONResponse({"error": str(exc)}, 401))
        auth.note_client_attempt(engine, client, True)
        step = start_session(rt, request, account_id, passkey=True)
        return ceremony_done(_with_session(request, {"next": step.next}, step.token))

    @router.post("/auth/passkey/register/start")
    def passkey_register_start(body: Recheck, request: Request) -> JSONResponse:
        """Adding a passkey: only in a full session (so past the second step when that is
        on) and with the password again, like every change to how you log in."""
        _, current = me(request)
        recheck(request, body.current)
        acc = auth.account(engine)
        assert acc is not None
        cookie, options = passkey.begin_register(
            engine, rt.settings, request.headers.get("origin"), acc, current.id
        )
        return ceremony(request, cookie, options)

    @router.post("/auth/passkey/register")
    def passkey_register(body: PasskeyNew, request: Request) -> JSONResponse:
        _, current = me(request)
        try:
            added = passkey.finish_register(
                engine,
                request.cookies.get(PASSKEY_COOKIE),
                current.id,
                current.account_id,
                body.credential,
                body.name,
            )
        except passkey.PasskeyError as exc:
            audit("auth.passkey.add", request, exc.kind)
            return ceremony_done(JSONResponse({"error": str(exc)}, 400))
        audit("auth.passkey.add", request)
        security_mail(request, "passkey_added", added["name"])
        return ceremony_done(JSONResponse(added))

    @router.post("/auth/passkey/remove")
    def passkey_remove(body: PasskeyId, request: Request) -> dict[str, Any]:
        """One confirmation on the page (rule 15). The password and its second step stay,
        so removing the last passkey never locks you out."""
        _, current = me(request)
        name = next(
            (p["name"] for p in passkey.passkeys(engine, current.account_id) if p["id"] == body.id),
            "",
        )
        removed = passkey.remove(engine, current.account_id, body.id)
        if removed:
            audit("auth.passkey.remove", request)
            security_mail(request, "passkey_removed", name)
        return {"removed": removed}

    # --- your own sign-in service (#1139, query/openid_sign_in.py) ---------------------------

    # Whatever waits for the service does so on threads of its own: when it is slow, every other
    # way in and the rest of the portal go on. The sign-out messages apart: anybody can send them.
    browsers, messages = CapacityLimiter(8), CapacityLimiter(4)

    def openid_start(
        request: Request, purpose: str, *, next_page: str = "/", session_id: str | None = None
    ) -> JSONResponse:
        found = openid_sign_in.service(rt.settings)
        if found is None:
            return JSONResponse({"error": _OPENID["off"]}, 404)
        if blocker := openid_blocker(found, request):
            return JSONResponse({"error": blocker}, 400)
        client = _client(request, rt)
        if auth.lock_reason(engine, "", client) == "client" or not auth.ceremony_allowed(
            engine, client, "openid"
        ):
            return JSONResponse({"error": _LOCKED["client"]}, 429)
        try:
            cookie, url = openid_sign_in.begin(
                engine, found, purpose, next_page=next_page, session_id=session_id
            )
        except openid_sign_in.SignInError as exc:
            return JSONResponse({"error": _OPENID[exc.kind]}, 503)
        response = JSONResponse({"url": url})
        response.set_cookie(
            OPENID_COOKIE,
            cookie,
            max_age=int(openid_sign_in.REQUEST_TTL.total_seconds()),
            httponly=True,
            secure=_secure(request),
            samesite="lax",  # the browser comes back from another site
            path=OPENID_PATH,
        )
        return response

    def openid_done(response: Response) -> Response:
        response.delete_cookie(OPENID_COOKIE, path=OPENID_PATH)
        return response

    @router.post("/auth/openid/start")
    async def openid_signin_start(body: SignInStart, request: Request) -> JSONResponse:
        start = partial(openid_start, request, "signin", next_page=body.next)
        return await to_thread.run_sync(start, limiter=browsers)

    @router.get(openid_sign_in.CALLBACK_PATH)
    async def openid_callback(request: Request) -> Response:
        return await to_thread.run_sync(openid_back, request, limiter=browsers)

    def openid_back(request: Request) -> Response:
        """The browser comes back from the service. Always a redirect to a page of the
        portal, with a fixed word when it did not work. An answer nobody here waits for leaves
        no trace: the sign-in on its way and its cookie stay, and the log does not grow."""
        client = _client(request, rt)
        row: dict[str, Any] | None = None
        cookie = request.cookies.get(OPENID_COOKIE)

        def back(kind: str) -> Response:
            if row:
                way = "auth.service.add" if connecting() else "auth.login.service"
                audit(way, request, kind)
            if connecting():
                url = f"/?{urlencode({'service': kind})}#/settings/account"
            else:
                asked = {"service": kind, "next": row["next"] if row else "/"}
                url = f"/login?{urlencode(asked)}"
            response = RedirectResponse(url, status_code=303)
            return openid_done(response) if row else response

        def connecting() -> bool:
            return bool(row and row["purpose"] == "connect")

        if auth.lock_reason(engine, "", client) == "client":
            return back("locked")
        found = openid_sign_in.service(rt.settings)
        try:
            if found is None:
                raise openid_sign_in.SignInError("off")
            params = dict(request.query_params)
            row = openid_sign_in.take(engine, found, cookie, params.get("state", ""))
            proven = openid_sign_in.answer(found, row, params)
            if connecting():
                current = auth.session(engine, cookie_value(request.scope), touch=False)
                session_id = current.id if current and current.mfa_ok else None
                openid_sign_in.hold(engine, row, session_id, proven)
                return RedirectResponse("/#/settings/account", status_code=303)
            account_id = openid_sign_in.account_of(engine, found, proven.subject)
            grant = openid_sign_in.new_grant(proven)
            step = start_session(
                rt,
                request,
                account_id,
                service=grant,
                still=openid_sign_in.still_allowed(found, account_id, proven),
                strong=proven.strong,
            )
        except openid_sign_in.SignInError as exc:
            if exc.kind == "refused":
                auth.note_client_attempt(engine, client, False)
            return back(exc.kind)
        auth.note_client_attempt(engine, client, True)
        openid_sign_in.keep(engine, rt.settings, grant.id, grant.refresh_token)
        wanted = openid_sign_in.safe_next(row["next"])
        if step.next != "done":  # the login page asks for the second step
            wanted = f"/login?{urlencode({'next': wanted})}"
        response = RedirectResponse(wanted, status_code=303)
        set_session_cookie(response, request, step.token)
        return openid_done(response)

    @router.post(openid_sign_in.LOGOUT_PATH)
    async def openid_logout(request: Request) -> JSONResponse:
        """The service says a sign-in ended (OpenID Connect Back-Channel Logout). Not from a
        page, so without the portal header: the signed token is the proof."""
        from urllib.parse import parse_qs

        headers = {"cache-control": "no-store"}
        raw = b""
        async for part in request.stream():
            raw += part
            if len(raw) > MAX_LOGOUT_MESSAGE:
                return JSONResponse({"error": "invalid_request"}, 400, headers=headers)
        tokens = parse_qs(raw.decode("latin-1")).get("logout_token", [])

        def end() -> int:
            found = openid_sign_in.service(rt.settings)
            if found is None or len(tokens) != 1:
                return 400
            try:
                ended = found.provider.ended(tokens[0])
            except openid_sign_in.ServiceError as exc:
                return 503 if exc.kind == "unavailable" else 400
            if openid_sign_in.signed_out(engine, rt.settings, found, ended):
                audit("auth.logout.service", request)
            return 200

        status = await to_thread.run_sync(end, limiter=messages)
        body = {"ok": True} if status == 200 else {"error": "invalid_request"}
        return JSONResponse(body, status, headers=headers)

    @router.post("/auth/openid/connect/start")
    async def openid_connect_start(body: Recheck, request: Request) -> JSONResponse:
        return await to_thread.run_sync(openid_connecting, body, request, limiter=browsers)

    def openid_connecting(body: Recheck, request: Request) -> JSONResponse:
        """Connecting: only in a full session and with the password, like every change to how
        you log in; and only with a password on the account, so there is another way in."""
        _, current = me(request)
        acc = auth.account(engine)
        if acc is None or not acc["password_hash"]:
            return JSONResponse({"error": _OPENID["password"]}, 400)
        recheck(request, body.current)
        found = openid_sign_in.service(rt.settings)
        if found and openid_sign_in.connected(engine, current.account_id, found):
            return JSONResponse({"error": _OPENID["taken"]}, 400)
        return openid_start(request, "connect", session_id=current.id)

    @router.post("/auth/openid/connect/confirm")
    def openid_connect_confirm(body: Shown, request: Request) -> Response:
        _, current = me(request)
        found = openid_sign_in.service(rt.settings)
        if found is None:
            return JSONResponse({"error": _OPENID["off"]}, 404)
        try:
            openid_sign_in.connect(
                engine,
                found,
                request.cookies.get(OPENID_COOKIE),
                current.id,
                current.account_id,
                body.id,
            )
        except openid_sign_in.SignInError as exc:
            audit("auth.service.add", request, exc.kind)
            return JSONResponse({"error": _OPENID[exc.kind]}, 400)  # what waits may still go on
        audit("auth.service.add", request)
        security_mail(request, "service_added", found.name)
        return openid_done(JSONResponse({"ok": True}))

    @router.post("/auth/openid/connect/cancel")
    def openid_connect_cancel(request: Request) -> Response:
        _, current = me(request)
        openid_sign_in.drop_held(engine, current.id)
        return openid_done(JSONResponse({"ok": True}))

    @router.post("/auth/openid/disconnect")
    def openid_disconnect(body: Recheck, request: Request) -> dict[str, Any]:
        """The sessions that came through the service end too, this one included."""
        token, current = me(request)
        recheck(request, body.current)
        found = openid_sign_in.service(rt.settings)
        if openid_sign_in.disconnect(engine, rt.settings, current.account_id):
            audit("auth.service.remove", request)
            security_mail(request, "service_removed", found.name if found else "")
        return {"logged_in": auth.session(engine, token, touch=False) is not None}

    return router
