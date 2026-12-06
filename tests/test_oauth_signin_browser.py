"""The MCP approve page in a real browser at phone width (#298): log in with the portal
account, confirm, no horizontal scroll, axe clean. Made-up account; nothing is mailed."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse
from test_oauth import HOST, _authorize, _pkce, _register, _request_id

from vibesynergy.api.app import create_app
from vibesynergy.query import auth
from vibesynergy.runtime import Runtime

pytestmark = [pytest.mark.integration, pytest.mark.auth]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"


def test_approve_page_sign_in_and_confirm_on_a_phone(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    settings = replace(runtime.settings, server={"public_url": HOST})
    rt = Runtime.open(settings)
    try:
        acc = auth.create_account(rt.engine, EMAIL)
        auth.set_password(rt.engine, acc["id"], GOOD)
        app = create_app(rt)
        # The served app runs the MCP lifespan; the test client only registers and starts
        # requests (no lifespan of its own), against the same provider.
        client = TestClient(app, base_url=HOST, follow_redirects=False)

        async def served(scope, receive, send):
            # portal_server waits until /version names a build; the service has no such page.
            if scope["type"] == "http" and scope["path"] == "/version":
                await JSONResponse({"build_id": "test"})(scope, receive, send)
                return
            await app(scope, receive, send)

        with portal_server(served) as base, sync_playwright() as playwright:
            client_id = _register(client, name="Test coach")
            _, challenge = _pkce()
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for language in ("nl", "en"):
                request_id = _request_id(_authorize(client, client_id, challenge))
                context = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    locale="nl-NL" if language == "nl" else "en-GB",
                )
                context.add_init_script(axe_script())
                page = context.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
                page.on(
                    "console",
                    lambda msg, errors=errors: (
                        errors.append(msg.text) if msg.type == "error" else None
                    ),
                )
                page.goto(f"{base}/vibesynergy/approve?request={request_id}")
                page.locator("input[name=email]").wait_for()
                assert page.locator("input[name=passphrase]").count() == 0
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                page.locator("input[name=email]").fill(EMAIL)
                page.locator("input[name=password]").fill(GOOD)
                page.locator("button[value=signin]").click()
                page.locator("input[name=csrf]").wait_for(state="attached")
                assert page.locator("input[name=scope]").count() > 0
                assert page.locator("input[name=password]").count() == 0
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                page.locator("button[value=approve]").click()
                page.locator("h1").wait_for()
                heading = page.locator("h1").inner_text()
                assert heading in ("Approved", "Goedgekeurd"), heading
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not errors, errors
                context.close()
            browser.close()
    finally:
        rt.close()
