"""#399: signing in to OpenAI with a short code, at 390 px.

The page is a throwaway portal; the provider is the fake of ``coach_signin_fake`` (made-up
ids, no network). Shown: the link and the code, copy, waiting, linked by itself, refused,
expired, and the code coming back after a reload. No token may reach the page or console.
"""

import json
from dataclasses import replace

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from coach_signin_fake import FakeProvider, signin_config

from vibesynergy.coach_runner import signin
from vibesynergy.core import oauth_pkce
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

CLIPBOARD = """
window.__copied = [];
Object.defineProperty(navigator, 'clipboard', {
  configurable: true,
  value: { writeText: (text) => { window.__copied.push(text); return Promise.resolve(); } },
});
"""


@pytest.fixture
def fake(monkeypatch) -> FakeProvider:
    provider = FakeProvider()
    monkeypatch.setattr(oauth_pkce, "http_client", provider.client)
    monkeypatch.setattr(signin, "DEVICE_POLL_S", 1)
    return provider


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, coach_runner={"signin": {"openai": signin_config()}})
    rt = Runtime.open(settings)
    yield rt
    rt.close()


def _checks(page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)


def _open(playwright, base, chrome, init=()):
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    context = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-GB")
    context.add_init_script(axe_script())
    for script in init:
        context.add_init_script(script)
    page = context.new_page()
    page.goto(base + "/#/coach/settings?open=limits")
    page.locator("details[name=coach-providers]:has([data-signin-start=openai]) > summary").click()
    return browser, page


def test_the_code_is_shown_and_the_card_links_by_itself(rt, fake):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page = _open(playwright, base, chrome, [CLIPBOARD])
        messages = []
        page.on("console", lambda msg: messages.append(msg.text))
        assert page.get_by_text("not an official route", exact=False).is_visible()
        page.get_by_role("button", name="Sign in with OpenAI").click()
        code = page.locator("[data-signin-code=openai]")
        code.wait_for()
        link = page.get_by_role("link", name="Open the sign-in page")
        assert link.get_attribute("target") == "_blank"
        assert link.get_attribute("href") == "https://auth.example.test/device"
        assert page.get_by_text("Waiting for you to sign in", exact=False).is_visible()
        shown = code.inner_text()
        assert shown.startswith("MADE-")
        size = "getComputedStyle(document.querySelector('[data-signin-code]')).fontSize"
        assert page.evaluate(f"parseFloat({size}) >= 24")
        page.get_by_role("button", name="Copy code").click()
        page.get_by_text("Code copied", exact=False).wait_for()
        assert page.evaluate("window.__copied") == [shown]
        _checks(page)

        # The person types the code at the provider: the card turns to Signed in by itself.
        fake.decide(shown)
        status = page.locator("[data-runner-status]")
        status.get_by_text("Signed in.", exact=False).wait_for(timeout=15000)
        assert page.evaluate("document.activeElement.hasAttribute('data-runner-status')")
        assert page.locator("[data-signin-unlink=openai]").count() == 1
        assert page.locator("[data-signin-code]").count() == 0
        assert signin.linked(rt, "openai")
        tokens = signin._store(rt).get("signin_openai")
        html = page.content()
        for secret in (tokens["access_token"], tokens["refresh_token"]):
            assert secret not in html and not any(secret in m for m in messages)
        _checks(page)
        browser.close()


def test_a_refusal_says_so_and_try_again_gives_a_new_code(rt, fake):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page = _open(playwright, base, chrome)
        page.get_by_role("button", name="Sign in with OpenAI").click()
        code = page.locator("[data-signin-code=openai]")
        code.wait_for()
        first = code.inner_text()
        fake.decide(first, "denied")
        page.get_by_text("The sign-in was cancelled.", exact=False).wait_for(timeout=15000)
        again = page.get_by_role("button", name="Try again")
        assert again.is_visible() and page.evaluate("document.activeElement.dataset.signinAgain")
        _checks(page)
        again.click()
        page.wait_for_function(
            "(old) => document.querySelector('[data-signin-code]')?.textContent !== old", arg=first
        )
        assert not signin.linked(rt, "openai")
        browser.close()


def test_an_expired_code_ends_the_waiting(rt, fake, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    monkeypatch.setattr(signin, "DEVICE_TTL_S", 3)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page = _open(playwright, base, chrome)
        page.get_by_role("button", name="Sign in with OpenAI").click()
        page.locator("[data-signin-code=openai]").wait_for()
        page.get_by_text("The code has expired", exact=False).wait_for(timeout=15000)
        assert page.get_by_role("button", name="Try again").is_visible()
        _checks(page)
        browser.close()


def test_the_code_comes_back_after_a_reload(rt, fake):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page = _open(playwright, base, chrome)
        page.get_by_role("button", name="Sign in with OpenAI").click()
        code = page.locator("[data-signin-code=openai]")
        code.wait_for()
        shown = code.inner_text()
        page.reload()
        page.locator("[data-signin-code=openai]").wait_for(state="attached")
        assert page.locator("[data-signin-code=openai]").text_content() == shown
        fake.decide(shown)
        page.locator("[data-signin-unlink=openai]").wait_for(state="attached", timeout=15000)
        browser.close()
