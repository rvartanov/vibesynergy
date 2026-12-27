"""A part of the app in the window of a connected AI app (#1056): a made-up AI app draws the
``ui://`` page in a sandboxed frame with the content policy of the MCP Apps specification, and
passes its calls on to the real MCP server. No login, no cookies, no storage in the frame."""

import base64
import json
import os
from dataclasses import replace
from datetime import UTC, datetime

import anyio
import pytest
from anyio.from_thread import start_blocking_portal
from browser_helpers import portal_server, require_browser
from mcp import Client
from test_chat import DAY

from vibesynergy.derive import unify
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.mcp.tools import show
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration
AI_APP = "http://localhost:9/"  # routed: nothing listens there
HOST = """<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
<body style="margin:0"><script>
window.opened = [];
window.show = async (html, name, args) => {
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-scripts");
  frame.style = "width:100%;height:200px;border:0;display:block";
  const say = (m) => frame.contentWindow.postMessage({ jsonrpc: "2.0", ...m }, "*");
  window.addEventListener("message", async ({ source, data }) => {
    if (source !== frame.contentWindow) return;
    if (data.method === "ui/initialize")
      say({ id: data.id, result: { protocolVersion: "2026-01-26", hostInfo: {}, hostCapabilities: {}, hostContext: { theme: "dark" } } });
    if (data.method === "ui/notifications/initialized")
      say({ method: "ui/notifications/tool-result", params: await callTool(name, args) });
    if (data.method === "tools/call") say({ id: data.id, result: await callTool(data.params.name, data.params.arguments) });
    if (data.method === "ui/open-link") { opened.push(data.params.url); say({ id: data.id, result: {} }); }
    if (data.method === "ui/notifications/size-changed") frame.style.height = data.params.height + "px";
  });
  frame.srcdoc = html;
  document.body.replaceChildren(frame);
};
</script>"""  # noqa: E501


def policy(csp: dict) -> str:
    """The content policy the specification lets an AI app make of the page's domains."""
    own = " ".join(csp["resourceDomains"])
    return (
        f"default-src 'none'; script-src 'self' 'unsafe-inline' {own}; "
        f"style-src 'self' 'unsafe-inline' {own}; connect-src {' '.join(csp['connectDomains'])}; "
        f"img-src 'self' data: {own}; font-src 'self' {own}; frame-src 'self'"
    )


@pytest.fixture
def filled(runtime, monkeypatch):
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    raw = runtime.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="runs",
        payload=b"x",
        content_type="text/plain",
    )
    start = datetime(DAY.year, DAY.month, DAY.day, 11, tzinfo=UTC)
    run = Activity("1", start, DAY, "running", name="Made-up run", distance_m=5000, moving_s=1800)
    with runtime.engine.begin() as conn:
        write_records(conn, [run], source="garmin", raw_item_id=raw.id)
    unify.rebuild(runtime.engine)
    return runtime


PARTS = [
    ({"part": "week", "date": str(DAY)}, ".wv-item", "schedule?view=week"),
    ({"part": "month", "date": str(DAY)}, ".sched-cell", "schedule?view=month"),
    ({"part": "day", "date": str(DAY)}, ".chat-part-link", "schedule?view=day"),
    ({"part": "activities", "date": str(DAY)}, "text=Made-up run", "activities"),
    ({"part": "activity", "id": "garmin:1"}, "text=Made-up run", "activity/garmin%3A1"),
    ({"part": "night", "date": str(DAY)}, ".chat-part-title", "recovery"),
    *(({"part": page}, ".page-part", address) for page, address in (
        ("form", "zones/form"), ("bests", "zones/bests"), ("zones", "zones"), ("gear", "gear"),
        ("progress", "planning/progress"), ("events", "planning/events"))),
]  # fmt: skip


def call(rt, name, scopes=None, **args):
    async def go():
        async with Client(build_server(rt)) as client:
            return await client.call_tool(name, args)

    tokens = set_connection("someone", "someone", frozenset(scopes), "") if scopes else None
    try:
        return anyio.run(go)
    finally:
        if tokens:
            reset_connection(tokens)


def test_the_frame_reads_only_what_its_part_shows(filled):
    """Reads of the part's own page and nothing else, whoever asks."""

    def status(part, path, **more):
        return call(filled, "vibesynergy_show_data", part=part, path=path, **more)

    week = status("week", f"schedule?start={DAY}&end={DAY}").structured_content
    assert (week["status"], week["type"]) == (200, "application/json")
    for path in ("prefs", "settings", "lab", "diary", "sql?q=select+1", "../login", "chat"):
        assert status("week", path).structured_content["status"] in (403, 404), path
    assert status("gear", "schedule").structured_content["status"] == 403
    assert status("lab", "lab").is_error  # no part of its own: lab results ask another right
    photos = status("activity", "activity-media?id=garmin:1", scopes={"read"})
    assert photos.is_error and "photos" in photos.content[0].text
    assert call(filled, "vibesynergy_show", scopes={"diary.write"}, part="week").is_error


def test_a_picture_comes_whole(filled):
    """A file's answer listens for a client that leaves; it must not wait or go round."""
    library = call(filled, "vibesynergy_show_data", part="exercises", path="exercises/library")
    entry = json.loads(library.structured_content["body"])["data"]["entries"]["back_squat"]
    path = entry["pictures"][0]["src"]
    given = call(filled, "vibesynergy_show_data", part="exercises", path=path).structured_content
    assert (given["status"], given["type"].partition("/")[0]) == (200, "image")
    assert len(base64.b64decode(given["base64"])) > 100


def test_the_tool_names_the_part_and_its_address(filled):
    shown = call(filled, "vibesynergy_show", part="day", date=str(DAY)).structured_content
    assert shown["shown"] == {"part": "day", "date": str(DAY)}
    assert shown["language"] == "nl"
    assert shown["link"] is None  # this install has no public address
    assert call(filled, "vibesynergy_show", part="checkin").is_error
    assert call(filled, "vibesynergy_show", part="activity", id="garmin:nope").is_error


def test_the_built_in_coach_keeps_its_own_way(filled):
    from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox

    names = {d["name"] for d in ToolBox(filled, scopes=COACH_SCOPES).definitions()}
    assert not names & {"vibesynergy_show", "vibesynergy_show_data"}


def test_parts_in_a_connected_ai_app(filled):
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    shots = os.environ.get("PART_SHOT")
    with (
        portal_server(create_portal_app(filled)) as base,
        sync_playwright() as playwright,
        start_blocking_portal() as other,
    ):
        rt = Runtime.open(replace(filled.settings, server={"public_url": base}))
        refused: list[str] = []

        def ask(fn):
            async def go():
                async with Client(server) as client:
                    return await fn(client)

            return other.call(go)

        def call_tool(name, args):
            result = ask(lambda c: c.call_tool(name, args))
            given = result.model_dump(mode="json", by_alias=True, exclude_none=True)
            if name == "vibesynergy_show_data" and given["structuredContent"]["status"] != 200:
                refused.append(f"{args} {given['structuredContent']}")
            return given

        server = build_server(rt)
        page_of = ask(lambda c: c.read_resource(show.URI)).contents[0]
        assert page_of.mime_type == "text/html;profile=mcp-app"
        csp = page_of.meta["ui"]["csp"]
        assert csp == {"connectDomains": [base], "resourceDomains": [base]}
        browser = playwright.chromium.launch(
            executable_path=chrome,
            headless=True,
            # The made-up AI app is no real address, so Chrome would keep it off this machine.
            args=["--disable-features=LocalNetworkAccessChecks"],
        )
        page = browser.new_page(viewport={"width": 390, "height": 844})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.expose_function("callTool", call_tool)
        headers = {"content-security-policy": policy(csp), "content-type": "text/html"}
        page.route(AI_APP, lambda route: route.fulfill(body=HOST, headers=headers))
        try:
            for args, drawn, address in PARTS:
                page.goto(AI_APP)
                page.evaluate("([h, a]) => show(h, 'vibesynergy_show', a)", [page_of.text, args])
                frame = page.frame_locator("iframe")
                frame.locator("#part:not([aria-busy])").wait_for(timeout=8000)
                if shots:
                    page.screenshot(path=f"{shots}/frame-{args['part']}.png", full_page=True)
                frame.locator(drawn).first.wait_for(timeout=5000)
                assert frame.locator("html").get_attribute("data-theme") == "dark"
                assert frame.locator("html").get_attribute("lang") == "nl"
                assert frame.locator("body").evaluate("b => b.scrollWidth <= innerWidth"), args
                if args["part"] == "zones":
                    assert frame.locator(".zones-sport button, .notice.error").count() == 0
                    assert frame.locator("#about-you").is_hidden()
                frame.locator(".chat-part-link a").last.click()
                page.wait_for_function("opened.length")
                assert page.evaluate("opened[0]").startswith(f"{base}/#/{address}")
                assert (refused, errors) == ([], []), args

            # The drawings of exercises come through the AI app too.
            page.goto(AI_APP)
            asked = {"part": "exercises", "exercises": ["back_squat"]}
            page.evaluate("([h, a]) => show(h, 'vibesynergy_show', a)", [page_of.text, asked])
            drawing = page.frame_locator("iframe").locator(".chat-exercise-drawings img").first
            drawing.wait_for(timeout=8000)
            page.wait_for_timeout(500)
            assert drawing.evaluate("i => i.src.startsWith('data:image/') && i.naturalWidth > 0")
            assert (refused, errors) == ([], [])

            # A question the app refuses leaves a line, not an empty frame.
            page.goto(AI_APP)
            asked = {"part": "activity", "id": "garmin:nope"}
            page.evaluate("([h, a]) => show(h, 'vibesynergy_show', a)", [page_of.text, asked])
            page.frame_locator("iframe").get_by_role("alert").wait_for(timeout=8000)
        finally:
            browser.close()
            rt.close()
