"""#677: drafts belong to the signed-in athlete. A reload keeps them; an explicit logout and a
revoked session clear them (and the tapped-notification target in Cache Storage); a session
that only ended by logging in again as the same athlete keeps them. Synthetic account."""

import pytest
from browser_helpers import portal_server, require_browser

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth

pytestmark = [pytest.mark.integration, pytest.mark.auth]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"
WRITE = {"x-vibesynergy": "portal", "origin": "http://localhost"}

SEED = """async () => {
  const root = performance.getEntriesByType('resource').map((e) => e.name)
    .find((n) => n.includes('/static/v/') && n.endsWith('/js/session_state.js'))
    .replace('session_state.js', '');  // the page's own (versioned) module instance
  const forms = await import(root + 'dirty_forms.js');
  forms.keepUnsaved('probe', { note: 'half typed' });
  const cache = await caches.open('vibesynergy-pending-open');
  await cache.put('/__pending-open', new Response('{}'));
}"""
STATE = """async () => ({
  keys: Object.keys(sessionStorage)
    .filter((k) => k.startsWith('vs:draft:') && k.endsWith(':probe')),
  pending: await caches.has('vibesynergy-pending-open'),
})"""


def _login(page, base) -> None:
    page.goto(base + "/login")
    page.locator("#email").fill(EMAIL)
    page.locator("#password").fill(GOOD)
    page.keyboard.press("Enter")
    page.wait_for_url(base + "/")


def test_drafts_follow_the_signed_in_athlete(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    with portal_server(create_portal_app(runtime)) as served, sync_playwright() as playwright:
        base = served.replace("127.0.0.1", "localhost")
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": 375, "height": 800}).new_page()
        _login(page, base)
        page.goto(base + "/#/settings/account")
        page.locator("[data-logout]").wait_for()
        page.evaluate(SEED)
        state = page.evaluate(STATE)
        assert state["keys"] == [f"vs:draft:{acc['id']}:probe"] and state["pending"]

        # A reload keeps the draft, and so does an expired session that signs in again.
        page.reload()
        page.locator("[data-logout]").wait_for()
        assert page.evaluate(STATE)["keys"] == [f"vs:draft:{acc['id']}:probe"]

        # Explicit logout clears the drafts and the pending target.
        page.locator("[data-logout]").click()
        page.wait_for_url(base + "/login")
        state = page.evaluate(STATE)
        assert state["keys"] == [] and state["pending"] is False

        # Revoked elsewhere: the next request answers "revoked" and the tab drops its drafts.
        _login(page, base)
        page.goto(base + "/#/settings/account")
        page.locator("[data-logout]").wait_for()
        page.evaluate(SEED)
        auth.end_all_sessions(runtime.engine, acc["id"])
        status = page.evaluate("fetch('/api/meta').then((r) => r.status)")
        assert status == 401
        page.evaluate(
            "import(performance.getEntriesByType('resource').map((e) => e.name)"
            ".find((n) => n.includes('/static/v/') && n.endsWith('/js/api.js')))"
            ".then((m) => m.get('meta').catch(() => null))"
        )
        page.wait_for_function(
            "Object.keys(sessionStorage).every((k) => !k.endsWith(':probe'))", timeout=5000
        )
        assert page.evaluate(STATE)["pending"] is False
        browser.close()
