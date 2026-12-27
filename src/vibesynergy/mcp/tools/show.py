"""MCP tools: a part of the app in an AI app's own window (#1056).

``vibesynergy_show`` names a part, like the AI coach in VibeSynergy's own chat
(``coach_runner.chat_show``). An AI app that supports MCP Apps draws it in a frame under the
answer: one ``ui://`` page that loads the portal's own components
(``portal/static/js/ai_frame.js``), so nothing is built twice. Other apps get a link.

The frame has no login and gets none. It asks for its data through the AI app, with
``vibesynergy_show_data``. That tool answers from the portal in share mode, over the archive
as an AI may see it (``ai_view``): only reads, and only the API routes a share link to the
same page would open (``portal.share``).
"""

from __future__ import annotations

import base64
import json
import threading
from html import escape
from typing import Any
from urllib.parse import quote, urlsplit

from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent

from vibesynergy.mcp.identity import current_scopes
from vibesynergy.mcp.scopes import scope_denied
from vibesynergy.mcp.server import READ, ToolKit

URI = "ui://vibesynergy/part.html"
# Part -> the pages (``portal.share.PAGES``) whose reads it needs, and its address.
PARTS: dict[str, tuple[tuple[str, ...], str]] = {
    "week": (("schedule", "planning"), "schedule?view=week&date={date}"),
    "month": (("schedule",), "schedule?view=month&date={date}"),
    "day": (("schedule",), "schedule?view=day&date={date}"),
    "activities": (("activities",), "activities"),
    "activity": (("activities",), "activity/{id}"),
    "night": (("recovery",), "recovery?chart=sleep"),
    "form": (("zones",), "zones/form"),
    "bests": (("zones",), "zones/bests"),
    "zones": (("zones",), "zones"),
    "progress": (("planning",), "planning/progress"),
    "events": (("planning",), "planning/events"),
    "gear": (("gear",), "gear"),
    "exercises": ((), "workouts"),
}
MEDIA = "/activity-media"


def frame_html(public_url: str | None) -> str:
    """The page an AI app draws: the portal's styles and one module, no data."""
    from vibesynergy.portal.app import asset_version

    if not public_url:
        return "<!doctype html><title>VibeSynergy</title><p>VibeSynergy has no public address.</p>"
    static = escape(f"{public_url.rstrip('/')}/static/v/{asset_version()}", quote=True)
    sheets = "".join(
        f'<link rel="stylesheet" href="{static}/css/{name}.css">'
        for name in ("style", "design-tokens", "semantic", "design")
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>VibeSynergy</title>{sheets}"
        f'<script type="module" crossorigin src="{static}/js/ai_frame.js"></script></head>'
        '<body class="ai-frame"><main id="part" aria-busy="true"></main></body></html>'
    )


def origin(public_url: str | None) -> list[str]:
    parts = urlsplit(public_url or "")
    return [f"{parts.scheme}://{parts.netloc}"] if parts.scheme and parts.netloc else []


def extension(public_url: str | None) -> Apps:
    """The frame's page, announced as MCP Apps to the clients that know it."""
    apps = Apps()
    own = origin(public_url)
    apps.add_html_resource(
        URI,
        frame_html(public_url),
        name="VibeSynergy part",
        description="Draws a week, a day, an activity or another part of VibeSynergy.",
        csp=ResourceCsp(connect_domains=own, resource_domains=own),
        prefers_border=True,
    )
    return apps


def _ask(app: Any, link: Any, path: str) -> tuple[int, str, bytes]:
    """One GET on the share-mode portal, in process: (status, content type, body)."""
    import asyncio

    path, _, query = path.partition("?")
    status, kind, body = 500, "", bytearray()
    asked, answered = False, asyncio.Event()

    async def receive() -> dict[str, Any]:
        # The one request, then silence until the answer is whole: a file's answer keeps
        # listening for a client that leaves, and would go round without end.
        nonlocal asked
        if not asked:
            asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await answered.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        nonlocal status, kind
        if message["type"] == "http.response.start":
            status = message["status"]
            headers = {k.lower(): v for k, v in message.get("headers", [])}
            kind = headers.get(b"content-type", b"").decode("latin-1").partition(";")[0]
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))
            if not message.get("more_body"):
                answered.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": f"/api{path}",
        "raw_path": f"/api{path}".encode(),
        "query_string": query.encode(),
        "headers": [(b"host", b"localhost")],
        "server": ("localhost", 80),
        "client": ("127.0.0.1", 0),
        "root_path": "",
        "vibesynergy_share": link,
    }
    failed: list[BaseException] = []

    def run() -> None:
        try:
            asyncio.run(app(scope, receive, send))
        except Exception as exc:
            failed.append(exc)

    # A thread of its own: the caller may already stand in an event loop.
    thread = threading.Thread(target=run, name="ai-frame", daemon=True)
    thread.start()
    thread.join()
    if failed:
        raise failed[0]
    return status, kind, bytes(body)


def register(kit: ToolKit) -> None:
    from vibesynergy.coach_runner import chat_show
    from vibesynergy.portal import share
    from vibesynergy.portal.hosts import canonical_url
    from vibesynergy.query import kb_language

    tool = kit.tool
    held: dict[str, Any] = {}
    lock = threading.Lock()

    def portal() -> Any:
        from vibesynergy.portal.app import create_portal_app

        with lock:
            if "app" not in held:
                held["app"] = create_portal_app(kit.rt, share_mode=True)
        return held["app"]

    @tool(READ, "read", meta={"ui": {"resourceUri": URI}})
    def vibesynergy_show(
        part: str,
        date: str | None = None,
        end: str | None = None,
        id: str | None = None,
        exercises: list[str] | None = None,
    ) -> CallToolResult:
        """Show a part of VibeSynergy under your answer, drawn by the app itself: week, month
        or day (the calendar around ``date``), activities (``date`` to ``end``, at most 31
        days), activity (``id``), night (``date``, the morning it ended), form, bests, zones,
        progress, events, gear, or exercises (names, with their drawings). Use it when the
        athlete asks to see something, and say in words only what matters. In an AI app that
        cannot draw it, give the athlete ``link`` instead. It only shows; changes go through
        the other tools."""
        if part not in PARTS:
            raise ValueError("part is one of: " + ", ".join(PARTS))
        asked = {"part": part, "date": date, "end": end, "id": id, "exercises": exercises}
        item: dict[str, Any] = {}
        told = json.loads(
            chat_show.show(kit.engine, kit.settings.data_dir, asked, item, kit.today())
        )
        shown = {"part": part, **{k: v for k, v in item["result"].items() if k != "kind"}}
        home = canonical_url(kit.settings)
        address = PARTS[part][1].format(
            date=shown.get("date", ""), id=quote(shown.get("id", ""), safe="")
        )
        data = {
            **{k: v for k, v in told.items() if k not in ("shown", "where")},
            "shown": shown,
            "link": f"{home}/#/{address}" if home else None,
            "language": kb_language.athlete_language(kit.settings),
        }
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
            structured_content=data,
        )

    @tool(READ, "read", meta={"ui": {"resourceUri": URI, "visibility": ["app"]}})
    def vibesynergy_show_data(part: str, path: str) -> CallToolResult:
        """For the frame of vibesynergy_show only, not for a model: the data the shown
        ``part`` draws, by its ``path``. Read-only."""
        if part not in PARTS:
            raise ValueError("part is one of: " + ", ".join(PARTS))
        path = "/" + path.lstrip("/")
        if path.startswith(MEDIA) and "media.read" not in current_scopes():
            raise ToolError(scope_denied("media.read"))
        link = share.Share("ai-app", "AI app", PARTS[part][0], False)
        status, kind, body = _ask(portal(), link, path)
        answer: dict[str, Any] = {"status": status, "type": kind}
        if kind == "application/json":
            answer["body"] = body.decode("utf-8")
        else:
            answer["base64"] = base64.b64encode(body).decode("ascii")
        # In one place only: the frame reads it, no model needs it as words.
        return CallToolResult(content=[], structured_content=answer)
