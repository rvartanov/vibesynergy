"""HTTP service: webhook receivers and the OAuth landing page.

Public routes live under ``/vibesynergy/`` so the Tailscale Funnel on port 443 can forward just
that path to this service (the Garmin MCP connector keeps the rest of 443). They are also
served without the prefix, so it does not matter whether the proxy strips it. Webhook
handlers only record a job and answer immediately, because providers expect a reply
within seconds; the worker does the fetching.

    GET  /vibesynergy/health
    GET  /vibesynergy/{source}/callback           OAuth landing page (paste-back login)
    HEAD|GET|POST /vibesynergy/withings/notify/{token}
    GET  /vibesynergy/strava/webhook/{token}      subscription validation (hub.challenge)
    POST /vibesynergy/strava/webhook/{token}      activity and athlete events
         (/vibesynergy/strava/webhook without a token: only while no tokenised
          subscription is stored, for an install that subscribed before the token)
    GET  /vibesynergy/media/dl/{token}            one-time photo or video download (#624)
    PUT  /vibesynergy/media/ul/{token}            chunked photo or video upload; HEAD/GET: offset
    *    /mcp                                     MCP (streamable HTTP; OAuth 2.1 or a PAT)
    *    /vibesynergy/mcp                         the same, the former address
"""

from __future__ import annotations

import contextlib
import hmac
import html
import json
import logging
import re
import time
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from vibesynergy import ai_view, alerts
from vibesynergy.core import app_icons
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import Window, today_in, utc_now
from vibesynergy.runtime import Runtime
from vibesynergy.sources import oauth as source_oauth
from vibesynergy.sources.strava.ids import same_id, strava_id
from vibesynergy.store.schema import audit_log

log = logging.getLogger(__name__)

_SOURCE_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-")
_HTTP_STATUS_RE = re.compile(r"\((\d{3})\)")


def _safe_source(source_id: str) -> str:
    """The callback path segment as a log-safe name (it is caller-controlled)."""
    name = source_id.lower()[:32]
    return name if name and set(name) <= _SOURCE_NAME_CHARS else "other"


def _open_part(path, start: int):
    """The part file of an upload, at the offset a chunk continues from (a worker thread)."""
    out = path.open("r+b")
    out.seek(start)
    return out


def _write_part(out, part: bytes, engine, chunk) -> None:
    """Write what arrived and check the transfer's deadline (a worker thread)."""
    from vibesynergy.query import media_upload

    out.write(part)
    media_upload.check_chunk(engine, chunk)


def _http_status(exc: BaseException) -> str:
    """The HTTP status of a failed token request, taken only from its ``(NNN)`` marker."""
    match = _HTTP_STATUS_RE.search(str(exc))
    return match.group(1) if match else "none"


WEBHOOK = "webhook"  # secret-store document holding each source's webhook secrets
PRIORITY = 10  # webhook jobs run before scheduled syncs and backfills

# Withings notification category (appli) -> datasets to re-sync for the notified window.
WITHINGS_APPLI = {
    1: ["measures"],  # weight and body composition
    4: ["measures", "heart"],  # blood pressure, pulse, SpO2
    16: ["activity", "intraday_activity", "workouts"],
    44: ["sleep_summary", "sleep_series"],
    54: ["heart"],  # ECG
    62: ["measures"],  # HRV / other measures
}


def mcp_allowed_hosts(settings) -> list[str]:
    """Host headers the MCP endpoint accepts (DNS-rebinding protection): this computer, the
    public address and ``[server] aliases`` (#117), an explicit list, e.g. the tailnet name
    after public_url moved to your own domain. Never a name taken from the request."""
    hosts = ["127.0.0.1:*", "localhost:*"]
    if settings.public_url:
        hosts.append(settings.public_url.removeprefix("https://").split("/")[0])
    for name in settings.server.get("aliases") or []:
        name = str(name).strip().lower().rstrip(".")
        if name and name not in hosts:
            hosts.append(name)
    return hosts


def create_app(rt: Runtime, *, with_mcp: bool = True) -> FastAPI:
    settings = rt.settings
    from vibesynergy.core import public_address

    public_address.observe(settings)  # a moved public_url opens the portal's one-time notice
    ai_view.fill(rt)
    mcp_app = None
    if with_mcp:
        from mcp.server.transport_security import TransportSecuritySettings

        from vibesynergy.mcp.server import build_server

        hosts = mcp_allowed_hosts(settings)
        mcp_app = build_server(rt).streamable_http_app(
            streamable_http_path="/mcp",
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=[]
            ),
        )

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        if mcp_app is None:
            yield
            return
        async with mcp_app.router.lifespan_context(mcp_app):  # runs the MCP session manager
            yield

    app = FastAPI(
        title="VibeSynergy",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
        # A redirect to the slash variant would build its Location from the Host header.
        redirect_slashes=False,
    )
    router = APIRouter()
    if mcp_app is not None and settings.public_url:
        # MCP with OAuth 2.1 at <public_url>/mcp (and the former <public_url>/vibesynergy/mcp);
        # approval with the portal account (#298), or the passphrase while no account exists.
        from starlette.routing import Route

        from vibesynergy.api import oauth

        provider = oauth.VibeSynergyOAuthProvider(
            rt.engine,
            SecretStore(settings.secrets_dir, "mcp"),
            issuer=f"{settings.public_url}/vibesynergy",
            resource=f"{settings.public_url}/vibesynergy/mcp",
            rt=rt,
            extra_resources=(f"{settings.public_url}/mcp",),
        )
        app.state.oauth = provider
        app.router.routes.extend(oauth.routes(provider))
        from vibesynergy.mcp.asgi import McpIdentityMiddleware

        oauth_mcp = McpIdentityMiddleware(mcp_app, "oauth")
        # The address to hand out is <public_url>/mcp (its own resource and metadata). The
        # long one keeps serving apps linked there. The Funnel strips "/vibesynergy", so a
        # request for the long address can arrive as "/mcp": that path also accepts tokens
        # bound to the long resource. The long path never accepts a token bound to "/mcp".
        long_resource = f"{settings.public_url}/vibesynergy/mcp"
        short_resource = f"{settings.public_url}/mcp"
        app.router.routes.append(
            Route("/vibesynergy/mcp", oauth.BearerGuard(oauth_mcp, provider, "/mcp"))
        )
        app.router.routes.append(
            Route(
                "/mcp",
                oauth.BearerGuard(
                    oauth_mcp,
                    provider,
                    "/mcp",
                    resource=short_resource,
                    also_accepts=(long_resource,),
                ),
            )
        )

    def secrets(source_id: str) -> SecretStore:
        return SecretStore(settings.secrets_dir, source_id)

    def audit(action: str, detail: dict[str, Any]) -> None:
        with rt.engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(), actor="webhook", action=action, detail=detail
                )
            )

    @router.get("/calendar/{name}")
    def plan_calendar(name: str, request: Request) -> Response:
        """The iCal feed of the plan (#132, #229 phase 4) for a calendar app, at the secret
        address from Settings. A wrong or old address gets a plain 404 that says nothing
        about the plan; the right one the whole season, made on request."""
        from vibesynergy import i18n
        from vibesynergy.portal import hosts
        from vibesynergy.query import horizon, ical_feed

        given = name.removesuffix(ical_feed.SUFFIX)
        if not name.endswith(ical_feed.SUFFIX) or not ical_feed.matches(settings, given):
            return Response(status_code=404, content="Not found", media_type="text/plain")
        today = today_in(settings.timezone)
        body = ical_feed.render(
            rt.engine,
            today,
            horizon.window(settings.data_dir, today)[1],
            tr=i18n.for_settings(settings),
            portal=hosts.canonical_url(settings),
        )
        headers = {
            # Calendar apps poll; a short private cache and an ETag keep that cheap.
            "Cache-Control": f"private, max-age={ical_feed.CACHE_SECONDS}",
            "ETag": ical_feed.etag(body),
            "Content-Disposition": 'inline; filename="vibesynergy.ics"',
            "X-Robots-Tag": "noindex",
        }
        if request.headers.get("if-none-match") == headers["ETag"]:
            return Response(status_code=304, headers=headers)
        return Response(content=body, media_type="text/calendar; charset=utf-8", headers=headers)

    @router.get("/media/dl/{token}")
    def media_download(token: str) -> Response:
        """A photo or video for an MCP agent (#624): the address made by
        ``vibesynergy_media_download_link`` is the whole proof. It works once, for a few
        minutes, and serves the share-link copy without camera metadata, never the
        original. Anything wrong (unknown, expired, used) is a plain error with no detail."""
        from vibesynergy.query import media_access

        headers = {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Robots-Tag": "noindex",
            "Referrer-Policy": "no-referrer",
        }
        try:
            got = media_access.redeem_link(rt.engine, rt.raw.blobs, settings.secrets_dir, token)
        except media_access.LinkRefused as exc:
            text = "Gone" if exc.status == 410 else "Not found"
            return Response(
                status_code=exc.status, content=text, media_type="text/plain", headers=headers
            )
        except media_access.NotReady:
            return Response(
                status_code=503,
                content="Being prepared, try again",
                media_type="text/plain",
                headers={**headers, "Retry-After": "10"},
            )
        headers["Content-Disposition"] = f'attachment; filename="{got.filename}"'
        if got.path is not None:
            return FileResponse(got.path, media_type=got.media_type, headers=headers)
        return Response(got.data, media_type=got.media_type, headers=headers)

    _UPLOAD_HEADERS = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Robots-Tag": "noindex",
        "Referrer-Policy": "no-referrer",
    }

    def _upload_error(exc: Any) -> Response:
        """Plain answers that name nothing about the upload; the offset is the sender's own."""
        text = {404: "Not found", 410: "Gone", 409: "Wrong offset", 413: "Too large"}.get(
            exc.status, "Bad request"
        )
        headers = dict(_UPLOAD_HEADERS)
        if exc.offset is not None:
            headers["Upload-Offset"] = str(exc.offset)
        body = {"error": text, "offset": exc.offset} if exc.offset is not None else {"error": text}
        return JSONResponse(status_code=exc.status, content=body, headers=headers)

    @router.api_route("/media/ul/{token}", methods=["GET", "HEAD"])
    def media_upload_progress(token: str, request: Request) -> Response:
        """How far an upload is, for resuming (#624). The address is the proof."""
        from vibesynergy.query import media_upload

        try:
            found = media_upload.progress(rt.engine, rt.raw.blobs, settings.secrets_dir, token)
        except media_upload.UploadRefused as exc:
            return _upload_error(exc)
        headers = {
            **_UPLOAD_HEADERS,
            "Upload-Offset": str(found["offset"]),
            "Upload-Length": str(found["size"]),
        }
        if request.method == "HEAD":
            return Response(status_code=200, headers=headers)
        return JSONResponse(content=found, headers=headers)

    @router.put("/media/ul/{token}")
    async def media_upload_chunk(token: str, request: Request) -> Response:
        """One chunk of an upload (#624): ``Content-Range: bytes first-last/size`` at the
        offset the server is at. Nothing is stored for the activity until
        ``vibesynergy_media_upload_finish``."""
        from vibesynergy.query import media_upload

        try:
            chunk = await run_in_threadpool(
                media_upload.begin_chunk,
                rt.engine,
                rt.raw.blobs,
                settings.secrets_dir,
                token,
                request.headers.get("content-range"),
                request.headers.get("content-length"),
            )
        except media_upload.UploadRefused as exc:
            return _upload_error(exc)
        received = 0
        out = None
        try:
            out = await run_in_threadpool(_open_part, chunk.path, chunk.start)
            async for part in request.stream():
                received += len(part)
                if received > chunk.max_bytes:
                    raise media_upload.UploadRefused("too large", 413, chunk.start)
                await run_in_threadpool(_write_part, out, part, rt.engine, chunk)
        except media_upload.UploadRefused as exc:
            if out is not None:
                await run_in_threadpool(out.close)
            await run_in_threadpool(media_upload.refuse_chunk, rt.engine, chunk, exc.reason)
            return _upload_error(exc)
        except BaseException:
            if out is not None:
                out.close()
            media_upload.abort_chunk(chunk)  # a broken connection: the offset stays
            raise
        await run_in_threadpool(out.close)
        try:
            done = await run_in_threadpool(media_upload.end_chunk, rt.engine, chunk, received)
        except media_upload.UploadRefused as exc:
            return _upload_error(exc)
        return JSONResponse(
            content=done, headers={**_UPLOAD_HEADERS, "Upload-Offset": str(done["offset"])}
        )

    @router.get("/icons/{name}")
    def app_icon(name: str) -> Response:
        """The app icons the MCP server announces; public, like the favicon."""
        found = app_icons.icon_path(name)
        if found is None:
            raise HTTPException(404)
        return Response(
            found[0].read_bytes(),
            media_type=found[1],
            headers={"Cache-Control": app_icons.CACHE_CONTROL},
        )

    @router.get("/favicon.ico")
    def favicon() -> Response:
        return Response(
            (app_icons.ICON_DIR / app_icons.FAVICON_ICO).read_bytes(),
            media_type="image/x-icon",
            headers={"Cache-Control": app_icons.CACHE_CONTROL},
        )

    @router.get("/health")
    def health() -> JSONResponse:
        """The health of the service by part, in the shape of ``application/health+json``.

        Anybody can read this, so it holds only a status and fixed part names. ``ok`` is the
        older field that scripts read: false when a part has failed.
        """
        from vibesynergy.sync import lanes

        parts = {name: "pass" if alive else "fail" for name, alive in lanes.status().items()}
        try:
            oldest = rt.jobs.oldest_running_seconds()
        except SQLAlchemyError:
            parts["database"] = "fail"
        else:
            parts["database"] = "pass"
            # A job that has been running for hours points at a stuck source.
            parts["jobs"] = "warn" if (oldest or 0) > STUCK_JOB_SECONDS else "pass"
        status = next((s for s in ("fail", "warn") if s in parts.values()), "pass")
        return JSONResponse(
            {
                "ok": status != "fail",
                "status": status,
                "checks": {name: [{"status": part}] for name, part in parts.items()},
            },
            status_code=503 if status == "fail" else 200,
        )

    def _oauth_page(body: str) -> str:
        return (
            "<!doctype html><meta charset=utf-8><title>VibeSynergy login</title>"
            f"{app_icons.favicon_link()}"
            "<body style='font-family:system-ui;max-width:36em;margin:3em auto'>"
            f"{body}</body>"
        )

    def _strava_portal_redirect(pending: dict[str, Any], result: str) -> RedirectResponse | str:
        portal = (pending.get("portal") or "").strip()
        if portal:
            return RedirectResponse(
                source_oauth.strava_portal_return_url(portal, result), status_code=303
            )
        messages = {
            "connected": "<h1>Strava connected</h1>"
            "<p>Return to VibeSynergy → Settings → Sources.</p>",
            "denied": "<h1>Strava access was not approved</h1>"
            "<p>Return to VibeSynergy → Settings → Sources and try again.</p>",
            "write_missing": "<h1>Write access missing</h1>"
            "<p>Return to VibeSynergy → Settings → Sources and try again with "
            "&ldquo;Upload your activities&rdquo; checked.</p>",
            "expired": "<h1>Sign-in link expired</h1>"
            "<p>Return to VibeSynergy → Settings → Sources and try again.</p>",
            "failed": "<h1>Strava connection failed</h1>"
            "<p>Return to VibeSynergy → Settings → Sources and try again.</p>",
        }
        return _oauth_page(messages.get(result, messages["failed"]))

    # Withings checks the callback URL answers (not only with GET) when it is saved.
    @router.api_route(
        "/{source_id}/callback",
        methods=["GET", "HEAD", "POST"],
        response_class=HTMLResponse,
        response_model=None,
    )
    def oauth_landing(
        source_id: str,
        state: str | None = None,
        code: str | None = None,
        error: str | None = None,
        scope: str | None = None,
    ):
        # Outcome logging: names and booleans only, never codes, tokens, state or URLs.
        def _log_outcome(outcome: str, **extra: Any) -> None:
            details = "".join(f" {k}={v}" for k, v in extra.items())
            log.info(
                "OAuth callback %s: outcome=%s has_code=%s has_error=%s has_state=%s%s",
                _safe_source(source_id),
                outcome,
                bool(code),
                bool(error),
                bool(state),
                details,
            )

        if source_id == "strava" and state and source_oauth.STRAVA_PORTAL_STATE_RE.fullmatch(state):
            pending_store = SecretStore(settings.secrets_dir, source_oauth.PUBLICATION_OAUTH)
            pending = source_oauth.take_publication_oauth_pending(pending_store, state)
            if pending:
                now = time.time()
                result = source_oauth.strava_portal_oauth_result(
                    pending, code=code, error=error, scope=scope, now=now
                )
                if result == "connected":
                    from vibesynergy.sources.http_timeout import http_timeout_seconds
                    from vibesynergy.sources.strava.client import StravaClient

                    store = SecretStore(settings.secrets_dir, "strava")
                    try:
                        StravaClient(
                            store, timeout=http_timeout_seconds(settings, "strava")
                        ).exchange_code(source_oauth.load_app(store, "strava"), code, scope)
                    except Exception as exc:
                        result = "failed"
                        _log_outcome(
                            "failed",
                            reason="exchange_failed",
                            error_type=type(exc).__name__,
                            http_status=_http_status(exc),
                        )
                    else:
                        _log_outcome("connected")
                        alerts.note_athlete_resolved(settings, kind="login")
                else:
                    reason = {
                        "denied": "error_param",
                        "expired": "state_expired",
                        "failed": "missing_code",
                        "write_missing": "scope_missing_write",
                    }.get(result, "other")
                    _log_outcome(result, reason=reason)
                return _strava_portal_redirect(pending, result)
            _log_outcome("expired", reason="state_unknown_or_used")
            return _oauth_page(
                "<h1>Sign-in link expired or already used</h1>"
                "<p>Return to VibeSynergy → Settings → Sources and try again.</p>"
            )
        # A `vibesynergy auth` waiting for this login takes the code from here by itself.
        handoff = SecretStore(settings.secrets_dir, source_oauth.HANDOFF)
        if state and source_oauth.complete_handoff(handoff, state, code=code, error=error):
            _log_outcome(
                "handoff_denied" if error else "handoff_stored",
                reason="error_param" if error else ("ok" if code else "missing_code"),
            )
            if error:
                return _oauth_page("<h1>Not approved</h1><p>The terminal shows what happened.</p>")
            return _oauth_page(
                "<h1>Logged in</h1><p>VibeSynergy received the approval; the terminal "
                "finishes the login. You can close this tab.</p>"
            )
        _log_outcome("paste_back", reason="state_mismatch" if state else "no_state")
        return _oauth_page(
            f"<h1>Almost done</h1><p>Copy this page's full address from the address bar "
            f"and paste it into the terminal where <code>vibesynergy auth "
            f"{html.escape(_safe_source(source_id))}</code> is "
            "waiting.</p>"
        )

    # Withings ---------------------------------------------------------------------------

    def _digest_ok(expected: str, given: str) -> bool:
        """Constant-time token compare; bytes so a non-ASCII token (scanner noise,
        a truncated URL carrying '…') gets a 404/403 instead of a 500 TypeError."""
        return hmac.compare_digest(expected.encode("utf-8"), given.encode("utf-8"))

    def check_withings_token(token: str) -> None:
        stored = (secrets("withings").get(WEBHOOK) or {}).get("token")
        if not stored or not _digest_ok(stored, token):
            raise HTTPException(404)

    @router.api_route("/withings/notify/{token}", methods=["GET", "HEAD"])
    def withings_ping(token: str) -> Response:
        check_withings_token(token)  # Withings checks the URL answers when subscribing
        return Response(status_code=200)

    @router.post("/withings/notify/{token}")
    async def withings_notify(token: str, request: Request) -> Response:
        check_withings_token(token)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        try:
            appli = int(form.get("appli", 0) or 0)
        except ValueError:
            raise HTTPException(400) from None
        window = _withings_window(form, settings.timezone)
        enabled = {d.name for d in rt.registry.get("withings").sync_datasets()}
        datasets = [d for d in WITHINGS_APPLI.get(appli, ["measures"]) if d in enabled]
        for dataset in datasets:
            rt.jobs.enqueue(
                "sync",
                {"source": "withings", "dataset": dataset, "window": str(window)},
                priority=PRIORITY,
                dedupe_key=f"sync:withings:{dataset}:{window}",
            )
        audit("withings.notify", {"appli": appli, "window": str(window), "datasets": datasets})
        return Response(status_code=200)

    # Strava -----------------------------------------------------------------------------

    def check_strava_token(token: str | None) -> dict[str, Any]:
        """The stored webhook record when the path's token is the one we subscribed with.

        ``token=None`` is the old URL without a token: still accepted for an install that
        subscribed before the token existed, never once a tokenised subscription is stored."""
        hook = secrets("strava").get(WEBHOOK) or {}
        stored = hook.get("token")
        if token is None:
            if stored:
                raise HTTPException(404)
        elif not stored or not _digest_ok(stored, token):
            raise HTTPException(404)
        return hook

    def strava_validate(request: Request, token: str | None) -> JSONResponse:
        hook = check_strava_token(token)
        params = request.query_params
        expected = hook.get("verify_token")
        given = params.get("hub.verify_token", "")
        if params.get("hub.mode") != "subscribe" or not expected:
            raise HTTPException(403)
        if not _digest_ok(expected, given):
            raise HTTPException(403)
        return JSONResponse({"hub.challenge": params.get("hub.challenge", "")})

    @router.get("/strava/webhook/{token}")
    def strava_validate_tokenised(token: str, request: Request) -> JSONResponse:
        return strava_validate(request, token)

    @router.get("/strava/webhook")
    def strava_validate_legacy(request: Request) -> JSONResponse:
        return strava_validate(request, None)

    @router.post("/strava/webhook/{token}")
    async def strava_event_tokenised(token: str, request: Request) -> Response:
        return await strava_event(request, token)

    @router.post("/strava/webhook")
    async def strava_event_legacy(request: Request) -> Response:
        return await strava_event(request, None)

    async def strava_event(request: Request, token: str | None) -> Response:
        hook = check_strava_token(token)
        try:
            event = await request.json()
        except ValueError:
            event = None
        if not isinstance(event, dict):  # scanner noise: not an outage, so no traceback
            raise HTTPException(400)
        athlete = (secrets("strava").get("athlete") or {}).get("id")
        # Without a subscription of our own nothing Strava sends is expected: an event is only
        # believed when it carries the id Strava gave this install.
        if not hook.get("subscription_id") or (
            event.get("subscription_id") != hook["subscription_id"]
        ):
            raise HTTPException(403)
        # Ids are compared as strings (#87): Strava's 64-bit ids, a string form if Strava
        # adds one (``owner_id_str``), and an athlete id stored earlier as a number.
        if athlete and not same_id(strava_id(event, "owner_id"), athlete):
            raise HTTPException(403)
        # It becomes part of an API path: only a plain positive number is used.
        object_id = strava_id(event, "object_id")
        if object_id is None:
            raise HTTPException(400)
        kind, aspect = event.get("object_type"), event.get("aspect_type")
        event_time = event.get("event_time")
        event_time = event_time if type(event_time) is int and 0 <= event_time < 2**63 else None
        received_at = utc_now().isoformat()
        queued_jobs = []
        if kind == "activity" and aspect in ("create", "update"):
            from vibesynergy.query import latency

            latency.stamp(
                rt.engine,
                "strava",
                object_id,
                source_event_at=(
                    datetime.fromtimestamp(event_time, UTC)
                    if event_time is not None and event_time <= 253402300799
                    else None
                ),
                received_at=received_at,
            )
            datasets = ["activities", "activity_streams"] if aspect == "create" else ["activities"]
            for dataset in datasets:
                job_id = rt.jobs.enqueue(
                    "fetch_one",
                    {
                        "source": "strava",
                        "dataset": dataset,
                        "key": object_id,
                        "event_time": event_time,
                        "received_at": received_at,
                    },
                    priority=PRIORITY,
                    dedupe_key=f"fetch_one:strava:{dataset}:{object_id}",
                )
                queued_jobs.append({"dataset": dataset, "job_id": job_id})
                if dataset == "activities" and job_id is not None:
                    latency.stamp(rt.engine, "strava", object_id, queued_at=utc_now())
        elif kind == "activity" and aspect == "delete":
            rt.jobs.enqueue(
                "tombstone",
                {"source": "strava", "dataset": "activities", "key": object_id},
                priority=PRIORITY,
            )
        fields = ("object_type", "aspect_type")
        updates = event.get("updates")
        audit(
            "strava.event",
            {
                **{
                    k: v if isinstance(v := event.get(k), int | str) and len(str(v)) <= 64 else None
                    for k in fields
                },
                "object_id": object_id,  # a string, like every Strava id here (#87)
                # Strava sends a few short fields here; anything bigger is not kept.
                "updates": updates
                if isinstance(updates, dict) and len(json.dumps(updates, default=str)) <= 2000
                else None,
                "event_time": event_time,
                "received_at": received_at,
                "queued_jobs": queued_jobs,
            },
        )
        return Response(status_code=200)

    # Served with and without the /vibesynergy prefix, whichever way the Funnel forwards it.
    app.include_router(router, prefix="/vibesynergy")
    app.include_router(router)
    if settings.public_url:
        # Share links: chosen portal pages at <public_url>/vibesynergy/share/<code>/. The Funnel
        # strips /vibesynergy, so they arrive as /share/<code>/; both are served, like the
        # routes above. First in the route list, so no other mount can take these paths.
        from starlette.routing import Mount

        from vibesynergy.portal.app import share_gate

        gate = share_gate(rt)
        app.router.routes[0:0] = [Mount("/vibesynergy/share", app=gate), Mount("/share", app=gate)]
    return _limit_bodies(_gzip_api(app))


# Bigger bodies than the 64 KiB default, each for a route that needs them: MCP tool calls
# (after the token check) and the file upload a share link may allow (streamed to disk).
# A job that runs longer than this is reported on /health.
STUCK_JOB_SECONDS = 6 * 3600
MCP_BODY_LIMIT = 16 * 1024 * 1024


def _limit_bodies(app):
    from vibesynergy import uploads
    from vibesynergy.api.body_limit import BodyLimit

    return BodyLimit(
        app,
        larger=[
            (r"(/vibesynergy)?/mcp", MCP_BODY_LIMIT),
            (r"(/vibesynergy)?/share/[^/]+/api/files/upload", uploads.MAX_BYTES),
        ],
    )


class _GzipApi:
    """GZip JSON responses on the API app, never MCP or the mounted share portal."""

    def __init__(self, app: FastAPI) -> None:
        from starlette.middleware.gzip import GZipMiddleware

        self._app = app
        self._gzip = GZipMiddleware(app, minimum_size=500)

    def __getattr__(self, name: str):
        return getattr(self._app, name)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path = scope.get("path", "")
        if (
            path == "/mcp"
            or path.endswith("/mcp")
            or path.startswith("/share")
            or path.startswith("/vibesynergy/share")
        ):
            await self._app(scope, receive, send)
            return
        await self._gzip(scope, receive, send)


def _gzip_api(app: FastAPI):
    return _GzipApi(app)


def _withings_window(form: dict[str, str], timezone: str) -> Window:
    """Local dates covered by a notification (startdate/enddate epochs, or date)."""
    tz = ZoneInfo(timezone)
    days: list[date] = []
    for key in ("startdate", "enddate"):
        if form.get(key, "").isdigit():
            days.append(datetime.fromtimestamp(int(form[key]), UTC).astimezone(tz).date())
    if not days and form.get("date"):
        with contextlib.suppress(ValueError):
            days.append(date.fromisoformat(form["date"][:10]))
    if not days:
        days.append(today_in(timezone))
    return Window(min(days), max(days))
