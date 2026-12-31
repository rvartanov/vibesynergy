"""The web portal: a tailnet-only app on its own port.

It is a separate ASGI app from the public one in ``vibesynergy.api.app`` and listens on its own
local port (default 127.0.0.1:8447), which ``tailscale serve`` publishes on the tailnet only.
The Funnel forwards ``/vibesynergy`` to the public app's port, so nothing here is reachable
from the internet unless someone deliberately funnels this port.

Pages are static files (plain ES modules, no build step) that call the JSON API under
``/api``; the API calls the same query layer as the MCP tools, so both show the same
numbers.

Guards, in addition to the tailnet boundary:
- Host check: only localhost, the canonical address, the tailnet name (from ``[server]
  public_url``), ``[portal] hosts`` and ``[server] aliases`` are served, which blocks
  DNS-rebinding attacks from web pages. Links never use the request's Host (#117).
- With ``[server] redirect_aliases = true`` a portal page opened on an alias is sent on to
  the canonical address.
- Writes (POST) need the ``X-VibeSynergy: portal`` header and a same-origin ``Origin``; a
  foreign web page cannot send that header without a CORS preflight, which is refused.
- A strict Content-Security-Policy, no framing, no referrer.
- Share links (``/vibesynergy/share/<code>/``) are served here too, without a login, through
  the same gate and ``ShareGuard`` as on the public app (#231).
"""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import re
import time
from collections.abc import Callable
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.datastructures import Headers
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vibesynergy.core.config import DEFAULT_PORTAL_PORT
from vibesynergy.i18n import dutch_catalogue
from vibesynergy.portal import share
from vibesynergy.portal.api import build_router, tile_cache, tile_cache_enabled, tile_url
from vibesynergy.portal.caldav_api import build_caldav_router
from vibesynergy.portal.chat_api import build_chat_router
from vibesynergy.portal.chat_files_api import build_chat_files_router
from vibesynergy.portal.coach_runner_api import (
    build_coach_runner_router,
    build_signin_callback_router,
)
from vibesynergy.portal.hosts import allowed_hosts, redirect_target
from vibesynergy.portal.runsynergy_api import build_runsynergy_router
from vibesynergy.portal.settings_api import build_settings_router
from vibesynergy.portal.slow_requests import SlowRequests
from vibesynergy.portal.speech_api import build_speech_router
from vibesynergy.portal.start_answers_api import build_start_answers_router
from vibesynergy.portal.start_api import build_start_router
from vibesynergy.portal.thresholds_api import build_thresholds_router
from vibesynergy.portal.tiles import TileError
from vibesynergy.query import request_memo
from vibesynergy.query.openid_sign_in import LOGOUT_PATH
from vibesynergy.runtime import Runtime

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"


class PortalFiles(StaticFiles):
    """The portal's files. The Dutch catalogue is kept as several files (``i18n.ADDITIONS``)
    and goes to the page as one."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path != "i18n/nl.json" or scope["method"] not in ("GET", "HEAD"):
            return await super().get_response(path, scope)
        body, etag = _dutch_file()
        headers = {"etag": etag}
        if self.is_not_modified(Headers(headers), Headers(scope=scope)):
            return Response(status_code=304, headers=headers)
        return Response(body, media_type="application/json", headers=headers)


@cache
def _dutch_file() -> tuple[bytes, str]:
    body = json.dumps(dutch_catalogue(), ensure_ascii=False, separators=(",", ":")).encode()
    return body, f'"{hashlib.sha256(body).hexdigest()[:32]}"'


def asset_version() -> str:
    """Fingerprint the entire served tree, including imported modules and translations."""
    digest = hashlib.sha256()
    for path in sorted(p for p in STATIC.rglob("*") if p.is_file()):
        digest.update(path.relative_to(STATIC).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


DEFAULT_PORT = DEFAULT_PORTAL_PORT
SHARE_TILES_PER_HOUR = 1500  # per share link: plenty for viewing, not for bulk downloads
WRITE_HEADER = ("x-vibesynergy", "portal")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# The portal's pages (everything else is the API, files or tiles): what an alias redirect moves.
PAGE_PATHS = {"/", "/login"}
# Tiles rarely change; let the browser keep them for a day (the pages are always revalidated).
TILE_HEADERS = {"cache-control": "private, max-age=86400"}

# Browsers run ES modules only when served as JavaScript; do not rely on the host's tables.
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/javascript", ".js")


def portal_port(settings) -> int:
    return int(settings.portal.get("port", DEFAULT_PORT))


def portal_enabled(settings) -> bool:
    return bool(settings.portal.get("enabled", True))


def content_security_policy(tile_origins: list[str]) -> str:
    tiles = " ".join(tile_origins)
    return "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            # ECharts and MapLibre position their elements with inline styles.
            "style-src 'self' 'unsafe-inline'",
            f"img-src 'self' data: blob: {tiles}".strip(),
            f"connect-src 'self' {tiles}".strip(),
            "worker-src 'self' blob:",
            "font-src 'self'",
            # An answer read aloud by the speech service plays from memory (#1047).
            "media-src 'self' blob:",
            "frame-ancestors 'none'",
            "base-uri 'none'",
            "form-action 'self'",
        ]
    )


class RequestMemo:
    """Opens a per-request memo for every read (GET) request (#594): values that are asked
    for many times while one page is built (the sick days, the threshold timeline) are
    worked out once. A write never gets one, so nothing it changes is read stale."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "GET":
            await self.app(scope, receive, send)
            return
        with request_memo.scope():
            await self.app(scope, receive, send)


# What the first visit after a start asks for. The first call of each pays for importing
# modules and compiling statements (about 200 ms for the dashboard), so it is made here.
# Daily coaching also works out the loads that only this process remembers.
WARM_UP_PATHS = (
    "/api/dashboard",
    "/api/today",
    "/api/day",
    "/api/planning",
    "/api/daily-coaching",
    "/api/bests?sport=all&period=last_365d",
)


async def _get(app: ASGIApp, path: str) -> None:
    path, _, query = path.partition("?")
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "headers": [(b"host", b"localhost")],
        "server": ("localhost", 80),
        "client": ("127.0.0.1", 0),
        "root_path": "",
    }

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message: Message) -> None:
        return None

    await app(scope, receive, send)


def warm_up(app: ASGIApp) -> None:
    """Ask the pages' first calls once, in process and without a login (the answer is
    dropped), so the first real visit is as fast as the second. Never fails the start."""
    import asyncio

    async def run() -> None:
        for path in WARM_UP_PATHS:
            try:
                await _get(app, path)
            except Exception:
                log.debug("warm-up of %s failed", path, exc_info=True)

    try:
        asyncio.run(run())
    except Exception:
        log.debug("warm-up failed", exc_info=True)


def _warm_chat(rt: Runtime) -> None:
    """The AI coach's tools (#1053), so the first message after a start does not wait for
    them. Only where the AI coach is on; never fails the start."""
    try:
        from vibesynergy.coach_runner import settings as runner_settings
        from vibesynergy.mcp.server import shared_server

        if runner_settings.load(rt).enabled:
            shared_server(rt)
    except Exception:
        log.debug("warm-up of the chat failed", exc_info=True)


class PortalGuard:
    """Host check, write protection and security headers for every request."""

    def __init__(
        self,
        app: ASGIApp,
        hosts: set[str],
        csp: str,
        redirect: Callable[[str], str | None] | None = None,
    ) -> None:
        self.app, self.hosts, self.csp, self.redirect = app, hosts, csp, redirect

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        if _hostname(host) not in self.hosts:
            await _reject(scope, receive, send, 421, "unknown host")
            return
        if self.redirect and scope["method"] in ("GET", "HEAD") and scope["path"] in PAGE_PATHS:
            # The target comes from the config, never from the Host header.
            target = self.redirect(_hostname(host))
            if target:
                query = scope.get("query_string", b"").decode("latin-1")
                location = f"{target}{scope['path']}{'?' + query if query else ''}"
                await RedirectResponse(location, status_code=308)(scope, receive, send)
                return
        # The sign-in service posts its sign-out message itself, not from a page: the signed
        # token in it is the proof, and it can only end sessions (#1139).
        if scope["method"] not in SAFE_METHODS and scope["path"] != LOGOUT_PATH:
            origin = headers.get("origin")
            if headers.get(WRITE_HEADER[0]) != WRITE_HEADER[1]:
                await _reject(scope, receive, send, 403, "missing portal header")
                return
            # Same site: the page's own origin must be one of the accepted host names
            # (compared by name, so it holds even if a proxy rewrites Host).
            if origin and (urlsplit(origin).hostname or "") not in self.hosts:
                await _reject(scope, receive, send, 403, "cross-origin request")
                return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                extra = [
                    (b"content-security-policy", self.csp.encode()),
                    (b"x-frame-options", b"DENY"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                ]
                if scope["path"].startswith("/static/"):
                    # The frame of a connected AI app loads these from another origin
                    # (#1056). They are open without a login and hold nothing personal.
                    extra.append((b"access-control-allow-origin", b"*"))
                if headers.get("x-forwarded-proto") == "https":
                    extra.append((b"strict-transport-security", b"max-age=31536000"))
                names = {k for k, _ in extra}
                kept = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                if not any(k.lower() == b"cache-control" for k, _ in kept):
                    path = scope["path"]
                    content_type = next((v for k, v in kept if k.lower() == b"content-type"), b"")
                    if "/static/v/" in path and not content_type.startswith(b"text/html"):
                        cache = b"public, max-age=31536000, immutable"
                    else:
                        cache = b"no-cache"
                    kept.append((b"cache-control", cache))
                message["headers"] = kept + extra
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _hostname(host: str) -> str:
    """``server.x.ts.net:8447`` -> ``server.x.ts.net``; ``[::1]:8447`` -> ``::1``."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


async def _reject(scope: Scope, receive: Receive, send: Send, status: int, reason: str) -> None:
    response = JSONResponse({"error": reason}, status_code=status)
    await response(scope, receive, send)


def create_portal_app(rt: Runtime, *, share_mode: bool = False, caldav_http=None) -> ASGIApp:
    """The portal. With ``share_mode`` it is the variant served behind share links: no
    Settings API, and every request checked against the link (see ``ShareGuard``)."""
    settings = rt.settings
    if not share_mode:
        from vibesynergy.core import public_address

        public_address.observe(settings)  # a moved public_url opens the one-time notice
    version = asset_version()
    from starlette.middleware.gzip import GZipMiddleware

    from vibesynergy.query import about as _about  # noqa: F401  # fixes the start time now

    app = FastAPI(title="VibeSynergy portal", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=500)

    from vibesynergy.query.coach import Conflict

    @app.exception_handler(Conflict)
    async def coach_conflict(_request: Request, exc: Conflict) -> JSONResponse:
        return JSONResponse({"error": str(exc)}, status_code=409)

    @app.exception_handler(RequestValidationError)
    async def malformed(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Without what was sent: it can hold a password or a key.
        told = [{k: e[k] for k in ("type", "loc", "msg") if k in e} for e in exc.errors()]
        return JSONResponse({"detail": told}, status_code=422)

    from vibesynergy.query.views import NoActivity

    @app.exception_handler(NoActivity)
    async def no_activity(_request: Request, _exc: NoActivity) -> JSONResponse:
        # An old link, or an activity that was removed. The page translates it (js/api.js).
        gone = "This activity is not here, or not any more."
        return JSONResponse({"error": gone, "code": "no_activity"}, status_code=404)

    @app.exception_handler(ValueError)
    async def bad_input(request: Request, exc: ValueError) -> JSONResponse:
        # Input problems (unknown metric, bad date or id); the message is meant for people.
        message = str(exc)
        from vibesynergy.i18n import Refusal, request_language, translator

        if (
            message == "Keep coaching instructions within 2,000 characters."
            and request_language(request) == "nl"
        ):
            message = "Houd coachinstructies binnen 2.000 tekens."
        body = {}
        if isinstance(exc, Refusal):
            message = exc.say(translator(request_language(request)))
            if exc.at:
                body["values"] = {"field": exc.at}
        return JSONResponse({"error": message, **body}, status_code=400)

    app.include_router(build_router(rt), prefix="/api")
    app.include_router(build_start_router(rt), prefix="/api")
    # The zones page of a share link reads it; its writes are on no link's list (share.PAGES).
    app.include_router(build_thresholds_router(rt), prefix="/api")
    if not share_mode:
        app.include_router(build_settings_router(rt), prefix="/api")
        app.include_router(build_caldav_router(rt, caldav_http), prefix="/api")
        app.include_router(build_runsynergy_router(rt), prefix="/api")
        app.include_router(build_coach_runner_router(rt), prefix="/api")
        app.include_router(build_chat_router(rt), prefix="/api")
        app.include_router(build_chat_files_router(rt), prefix="/api")
        app.include_router(build_speech_router(rt), prefix="/api")
        app.include_router(build_start_answers_router(rt), prefix="/api")

    @app.get("/", include_in_schema=False)
    def index() -> HTMLResponse:
        html = (STATIC / "index.html").read_text().replace('"static/', f'"static/v/{version}/')
        html = html.replace('<html lang="en">', f'<html lang="en" data-build-id="{version}">')
        return HTMLResponse(html, headers={"cache-control": "no-cache"})

    if not share_mode:

        @app.get("/sw.js", include_in_schema=False)
        def service_worker() -> Response:
            """The offline page's service worker, served from the root so it covers
            the whole portal. Never cached, so a new version takes over at once."""
            return Response(
                (STATIC / "sw.js").read_text(),
                media_type="text/javascript",
                headers={"cache-control": "no-cache", "service-worker-allowed": "/"},
            )

    @app.get("/version", include_in_schema=False)
    @app.get("/vibesynergy/version", include_in_schema=False)
    def current_version() -> JSONResponse:
        from vibesynergy import updater
        from vibesynergy.query import about

        build = about.build()
        return JSONResponse(
            {
                "build_id": version,
                "version": build["version"],
                "commit": build["commit_short"],
                # fingerprint of the installed dependency set (release evidence, #677)
                "packages_digest": updater.packages_digest(),
                # a light read of the database, so the update can prove this instance uses it
                "schema": about.schema_revision(rt.engine),
                "started_at": about.STARTED_AT.isoformat(),
            },
            headers={"cache-control": "no-store"},
        )

    if tile_cache_enabled(settings):
        tiles = tile_cache(settings)

        @app.get("/tiles/{z}/{x}/{y}.png", include_in_schema=False)
        def tile(z: int, x: int, y: int) -> Response:
            """A map tile from the server's cache (fetched from the tile server once)."""
            try:
                data = tiles.get(z, x, y)
            except TileError:
                return Response(status_code=404)
            if data is None:  # not cached and the tile server cannot be reached
                return Response(status_code=503, headers={"retry-after": "60"})
            return Response(data, media_type="image/png", headers=TILE_HEADERS)

    app.mount(f"/static/v/{version}", PortalFiles(directory=STATIC), name="versioned-static")
    # A tab opened before a deploy still asks for its own version's files. Serve them from
    # the current files, so clicking on in that tab keeps working ("Importing a module
    # script failed", 6-11-2026); the version notice offers the reload.
    old_versions = PortalFiles(directory=STATIC)

    @app.get("/static/v/", include_in_schema=False)
    @app.get("/static/v", include_in_schema=False)
    def old_home_screen_link() -> RedirectResponse:
        """A home-screen shortcut saved before 6-11-2026 points here (the manifest's start
        address was relative to the versioned folder): send it to the portal itself."""
        return RedirectResponse("../../", status_code=302)

    @app.get("/static/v/{old}/{path:path}", include_in_schema=False)
    async def old_version_static(old: str, path: str, request: Request) -> Response:
        if not re.fullmatch(r"[0-9a-f]{8,40}", old):
            return Response(status_code=404)
        return await old_versions.get_response(path, request.scope)

    if not share_mode:
        from vibesynergy.portal.auth_api import build_auth_router

        app.include_router(build_auth_router(rt))
        # A provider's sign-in comes back here (#399); never in share mode.
        app.include_router(build_signin_callback_router(rt))

        @app.get("/login", include_in_schema=False)
        def login_page() -> HTMLResponse:
            html = (STATIC / "login.html").read_text().replace('"static/', f'"/static/v/{version}/')
            return HTMLResponse(html, headers={"cache-control": "no-cache"})

    app.mount("/static", PortalFiles(directory=STATIC), name="static")
    inner: ASGIApp = RequestMemo(app)
    behind_login = inner
    inner = SlowRequests(inner)
    if not share_mode:
        from vibesynergy.portal.auth_gate import AuthGate

        # The warm-up calls the app behind the login gate, in process only.
        def first_visit() -> None:
            warm_up(behind_login)
            _warm_chat(rt)

        rt.portal_warm_up = first_visit
        inner = AuthGate(inner, rt)
    guarded = PortalGuard(
        inner,
        allowed_hosts(settings),
        content_security_policy(tile_origins(rt)),
        None if share_mode else (lambda host: redirect_target(settings, host)),
    )
    if share_mode:
        return ShareGuard(guarded)
    from vibesynergy import uploads
    from vibesynergy.api.body_limit import BodyLimit

    # Share links on the own address too (#231): the same gate, guard and limits as on the
    # public app, before the login gate. Small bodies, except the upload a link may allow.
    shares = BodyLimit(
        share_gate(rt),
        larger=[(r"/vibesynergy/share/[^/]+/api/files/upload", uploads.MAX_BYTES)],
    )
    # Login, links and resets are reached before anyone is known: small bodies only.
    return ShareMount(BodyLimit(guarded, prefixes=("/auth/",)), shares)


SHARE_PREFIX = "/vibesynergy/share"


def share_gate(rt: Runtime) -> ASGIApp:
    """The share-link resolver with its share-mode portal, made once per runtime and served
    by both the public app and the portal app (#231)."""
    if rt.share_gate is None:
        rt.share_gate = ShareGate(rt, create_portal_app(rt, share_mode=True))
    return rt.share_gate


class ShareMount:
    """Sends ``/vibesynergy/share/…`` to the share gate and everything else to the portal,
    so a link on the own address opens without a login (#231)."""

    def __init__(self, app: ASGIApp, shares: ASGIApp) -> None:
        self.app, self.shares = app, shares

    def __getattr__(self, name: str):
        return getattr(self.app, name)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "http" and (
            path == SHARE_PREFIX or path.startswith(SHARE_PREFIX + "/")
        ):
            root = scope.get("root_path", "")
            await self.shares(dict(scope, root_path=root + SHARE_PREFIX), receive, send)
            return
        await self.app(scope, receive, send)


class ShareGuard:
    """Behind a share link: only the link's pages' API calls (writes only if it may write),
    the page itself, its static files and a limited number of map tiles; never indexed."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.tiles: dict[str, list[float]] = {}  # link id -> recent tile request times

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        link = scope.get("vibesynergy_share")
        path = scope["path"][len(scope.get("root_path", "")) :] or "/"
        if link is None:
            await _reject(scope, receive, send, 404, "not found")
            return
        if path.startswith("/api/"):
            if not link.allows(scope["method"], path[4:]):
                await _reject(scope, receive, send, 403, "not part of this shared view")
                return
        elif path.startswith("/tiles/"):
            if not self._tile_allowed(link.id):
                await _reject(scope, receive, send, 429, "too many map tiles; try again later")
                return
        elif path not in ("/", "/version") and not path.startswith("/static/"):
            await _reject(scope, receive, send, 404, "not found")
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-robots-tag", b"noindex, nofollow, noarchive"),
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)

    def _tile_allowed(self, link_id: str) -> bool:
        now = time.monotonic()
        recent = [t for t in self.tiles.get(link_id, []) if now - t < 3600]
        if len(recent) >= SHARE_TILES_PER_HOUR:
            self.tiles[link_id] = recent
            return False
        recent.append(now)
        self.tiles[link_id] = recent
        return True


class ShareGate:
    """Mounted on the public app at /vibesynergy/share: resolves /<code>/… to its link and
    hands the rest to the share-mode portal. Unknown, expired or revoked codes get a 404."""

    def __init__(self, rt: Runtime, portal: ASGIApp) -> None:
        self.rt, self.portal = rt, portal

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        root = scope.get("root_path", "")
        rest = scope["path"][len(root) :]
        code, slash, _ = rest.lstrip("/").partition("/")
        link = share.resolve(self.rt.engine, code) if code else None
        if link is None:
            await _reject(scope, receive, send, 404, "this link does not exist or has ended")
            return
        if not slash:  # the page's relative addresses need the trailing slash
            # Relative, because a proxy may have stripped part of the path (the Funnel
            # forwards /vibesynergy/share/… as /share/…).
            response = RedirectResponse(f"{code}/", status_code=307)
            await response(scope, receive, send)
            return
        child = dict(scope, root_path=f"{root}/{code}", vibesynergy_share=link)
        await self.portal(child, receive, send)


def tile_origins(rt: Runtime) -> list[str]:
    """External origins the map may load tiles from: none while the tile cache is on."""
    parts = urlsplit(tile_url(rt.settings))
    return [f"{parts.scheme}://{parts.netloc}"] if parts.scheme and parts.netloc else []
