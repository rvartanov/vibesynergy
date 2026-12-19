"""Settings → Sources → RunSynergy: link RunSynergy's MCP with OAuth (#166).

"Connect with RunSynergy" asks for RunSynergy's address (the calendar link's host when one
is saved), registers VibeSynergy there as an app, and sends the browser to RunSynergy's
sign-in. RunSynergy sends it back to ``/api/runsynergy/callback`` on this portal, which trades
the code for tokens and starts a sync. The page only learns ``linked``, the host and the
roles per running group; codes and tokens never reach the page or its address.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from vibesynergy.core import config_edit
from vibesynergy.core.config import DEFAULT_PORTAL_PORT
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.hosts import canonical_url
from vibesynergy.runtime import Runtime
from vibesynergy.sources.runsynergy import feed, forget_mcp_data, mcp_link
from vibesynergy.store.schema import audit_log

log = logging.getLogger(__name__)

CALLBACK_PATH = "/api/runsynergy/callback"
PAGE = "/#/settings/sources"


class Connect(BaseModel):
    server: str | None = Field(default=None, max_length=300)


class Roles(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=2)


def redirect_uri(settings) -> str:
    """Where RunSynergy sends the browser back: this portal's own address (https), else
    localhost (RunSynergy accepts plain http only there)."""
    port = settings.portal.get("port", DEFAULT_PORTAL_PORT)
    base = canonical_url(settings) or f"http://localhost:{port}"
    return base + CALLBACK_PATH


def default_server(settings) -> str | None:
    """RunSynergy's address from the calendar link, when one is saved."""
    url = feed.link(settings.secrets_dir)
    return f"https://{urlsplit(url).netloc}" if url else None


def build_runsynergy_router(rt: Runtime) -> APIRouter:
    router = APIRouter()
    settings = rt.settings

    def store():
        return mcp_link.store_for(settings.secrets_dir)

    def audit(action: str, detail: dict[str, Any]) -> None:
        with rt.engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(), actor="portal", action=action, detail=detail
                )
            )

    @router.get("/sources/runsynergy/mcp")
    def status() -> dict[str, Any]:
        return {"data": {**mcp_link.status(store()), "server": default_server(settings)}}

    @router.post("/sources/runsynergy/mcp/connect")
    def connect(request: Connect) -> dict[str, Any]:
        server = (request.server or "").strip() or default_server(settings)
        if not server:
            raise mcp_link.LinkError("bad_server", "Enter RunSynergy's address")
        url = mcp_link.start(store(), server, redirect_uri(settings))
        return {"data": {"url": url}}

    @router.get(CALLBACK_PATH.removeprefix("/api"), include_in_schema=False)
    def callback(
        code: str = "", state: str = "", iss: str = "", error: str = ""
    ) -> RedirectResponse:
        """RunSynergy sends the browser here. The outcome goes back to the page as
        ``?runsynergy=`` (ok or an error code); codes and tokens never do."""
        try:
            if error or not code:
                store().delete(mcp_link.LOGIN)
                raise mcp_link.LinkError("denied")
            server = mcp_link.complete(store(), redirect_uri(settings), code, state, iss)
            config_edit.apply_changes(
                settings.config_path, {"sources": {"runsynergy": {"enabled": True}}}
            )
            host = urlsplit(server["base"]).hostname
            audit("runsynergy.mcp.linked", {"host": host})
            rt.jobs.enqueue("sync", {"source": "runsynergy"}, dedupe_key="sync:runsynergy")
            result = "ok"
        except mcp_link.LinkError as exc:
            result = exc.code
        log.info(
            "OAuth callback runsynergy: outcome=%s has_code=%s has_error=%s",
            result if result.replace("_", "").isalnum() else "other",
            bool(code),
            bool(error),
        )
        return RedirectResponse(f"{PAGE}?runsynergy={result}", status_code=303)

    @router.get("/sources/runsynergy/roles")
    def roles_status() -> dict[str, Any]:
        from vibesynergy.query import runsynergy

        chosen = runsynergy.roles(rt.engine)
        return {
            "data": {
                "roles": None if chosen is None else sorted(chosen),
                "chosen": chosen is not None,
            }
        }

    @router.post("/sources/runsynergy/roles")
    def roles_save(request: Roles) -> dict[str, Any]:
        """Which trainings come in as events (#425): the ones he gives, the ones he joins as
        a runner, both or none. Saved at once (a choice); the events follow right away."""
        from vibesynergy.core.timeutil import today_in
        from vibesynergy.query import runsynergy, runsynergy_events

        saved = runsynergy.save_roles(rt.engine, list(request.roles))
        audit("runsynergy.roles.saved", {"roles": saved})
        done = runsynergy_events.reconcile(rt.engine, today_in(settings.timezone), settings)
        return {"data": {"roles": saved, "chosen": True, "done": done}}

    @router.post("/sources/runsynergy/mcp/disconnect")
    def disconnect() -> dict[str, Any]:
        """Revoke the link at RunSynergy and delete it here. The calendar link stays."""
        was = mcp_link.status(store())
        mcp_link.disconnect(store())
        if was["linked"]:
            audit("runsynergy.mcp.unlinked", {"host": was["host"]})
        has_link = feed.link(settings.secrets_dir) is not None
        if was["linked"]:
            forget_mcp_data(rt.sync, trainings=not has_link)
        if has_link:  # the next snapshot holds the calendar link's trainings only
            rt.jobs.enqueue("sync", {"source": "runsynergy"}, dedupe_key="sync:runsynergy")
        else:
            config_edit.apply_changes(
                settings.config_path, {"sources": {"runsynergy": {"enabled": False}}}
            )
        return {"data": mcp_link.status(store())}

    return router
