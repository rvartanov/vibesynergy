"""The portal behind a login (query/auth.py): every page and API needs a session.

Open without a session: the login page and its assets (``/login``, ``/static/…``, the
service worker, manifest and icons) and the login API (``/auth/…``). Everything else
answers 401 (API) or redirects to ``/login`` (pages). ``[portal] auth = false`` turns the
gate off, for an installation that is only reachable on a private network.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from anyio import CapacityLimiter, to_thread
from starlette.responses import JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

COOKIE = "vs_session"
OPEN_PREFIXES = ("/static/", "/auth/")
# The routes under /auth/ for somebody who is logged in. The others are ways in (or out) of their
# own, and never wait for the sign-in service.
LOGGED_IN = (
    "/auth/account",
    "/auth/logout-all",
    "/auth/mfa/mail",
    "/auth/openid/connect/",
    "/auth/openid/disconnect",
    "/auth/passkey/register",
    "/auth/passkey/remove",
    "/auth/password",
    "/auth/sessions/end",
    "/auth/totp/",
)
OPEN_PATHS = {
    "/login",
    "/sw.js",
    "/version",
    "/vibesynergy/version",
}


def auth_required(settings: Any) -> bool:
    return bool((settings.portal or {}).get("auth", True))


def cookie_value(scope: Scope) -> str | None:
    for key, value in scope.get("headers", []):
        if key == b"cookie":
            for part in value.decode("latin-1").split(";"):
                name, _, val = part.strip().partition("=")
                if name == COOKIE:
                    return val
    return None


def _renew(rt: Any, token: str | None) -> None:
    """A session from your own sign-in service goes on only while the service agrees."""
    from vibesynergy.query import openid_sign_in

    openid_sign_in.renew_if_due(rt.engine, rt.settings, token)


class AuthGate:
    def __init__(self, app: ASGIApp, rt: Any) -> None:
        self.app, self.rt = app, rt
        # Threads of its own: a slow service must not hold those the whole portal works with.
        self._renewals = CapacityLimiter(8)

    async def _renew(self, scope: Scope) -> None:
        await to_thread.run_sync(_renew, self.rt, cookie_value(scope), limiter=self._renewals)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not auth_required(self.rt.settings):
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        if path.startswith(LOGGED_IN) and cookie_value(scope):
            await self._renew(scope)
        if path in OPEN_PATHS or path.startswith(OPEN_PREFIXES):
            await self.app(scope, receive, send)
            return
        from vibesynergy.query import auth

        current = auth.session(self.rt.engine, cookie_value(scope))
        if cookie_value(scope) and (current is None or current.openid_until is not None):
            await self._renew(scope)
            current = auth.session(self.rt.engine, cookie_value(scope))
        if current is not None and current.mfa_ok:
            scope.setdefault("state", {})["auth_session"] = current
            await self.app(scope, receive, send)
            return
        if path.startswith("/api/"):
            body: dict[str, Any] = {"error": "Log in first.", "code": "login_needed"}
            if auth.session_revoked(self.rt.engine, cookie_value(scope)):
                body["code"] = "session_revoked"  # the browser then drops this session's drafts
            response = JSONResponse(body, status_code=401)
        else:
            response = RedirectResponse(f"/login?next={quote(path, safe='/')}", status_code=303)
        await response(scope, receive, send)
