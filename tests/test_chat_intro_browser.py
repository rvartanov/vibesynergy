"""The introduction in an empty chat (a new session), at 390 px. It shows fixed text with
example questions while there are no messages, also when no AI coach is set up (then the
"not set up" hint stays and the examples are plain text). Pressing an example puts it in the
message field and focuses it, never sends, and never replaces what was typed. After the first
message it is gone, and it does not come back when the history exists. No sideways overflow,
axe clean.

A throwaway portal with synthetic data; the model is a scripted fake.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}
KEY = "sk-ant-api03-SYNTHETIC-chat-intro-key"
EXAMPLE = "Wat moet ik vandaag doen?"
OTHER = "Hoe sta ik ervoor?"
TYPED = "Mijn eigen vraag"

FITS = """() => {
  const de = document.documentElement;
  const frame = document.querySelector('.chat-frame');
  const log = document.querySelector('[data-chat-log]');
  return Math.max(de.scrollWidth - de.clientWidth, frame.scrollWidth - frame.clientWidth,
                  log.scrollWidth - log.clientWidth);
}"""


class Fake:
    def create(self, request):
        return {
            "content": [{"type": "text", "text": "Prima, rustig aan."}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 900, "output_tokens": 40},
        }


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, server={"public_url": "https://server.example.ts.net"})
    rt = Runtime.open(settings)
    yield rt
    rt.close()


def _open(page) -> None:
    page.locator("header .chat-open").click()
    page.locator("dialog.chat-dialog[open]").wait_for(timeout=10000)
    page.wait_for_function("() => document.querySelector('.chat-intro, .chat-msg')", timeout=10000)


def _start(playwright, base):
    browser = playwright.chromium.launch(executable_path=require_browser(), headless=True)
    context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    context.add_init_script(axe_script())
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{base}/#/dashboard")
    page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
    return browser, page, errors


def test_the_intro_shows_in_the_off_state_as_plain_text(rt) -> None:
    require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(rt.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _start(playwright, base)
        _open(page)
        page.locator("dialog.chat-dialog [data-chat-state] a").wait_for(timeout=10000)
        assert page.locator(".chat-intro").is_visible()
        assert page.locator(".chat-intro button").count() == 0
        assert EXAMPLE in page.locator(".chat-intro").inner_text()
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_the_intro_examples_fill_the_field_and_go_after_the_first_message(rt, monkeypatch) -> None:
    require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": Fake())
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _start(playwright, base)
        _open(page)
        intro = page.locator(".chat-intro")
        assert intro.is_visible()
        assert intro.locator("h3").count() == 5
        assert intro.locator("ul").count() == 5
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []

        # Pressing an example fills the empty field and focuses it; nothing is sent.
        page.get_by_role("button", name=EXAMPLE).click()
        assert page.locator("#chat-input").input_value() == EXAMPLE
        assert page.evaluate("() => document.activeElement.id") == "chat-input"
        assert page.locator(".chat-msg").count() == 0
        # A second example does not replace what is in the field.
        page.get_by_role("button", name=OTHER).click()
        assert page.locator("#chat-input").input_value() == EXAMPLE
        page.locator("#chat-input").fill(TYPED)
        page.get_by_role("button", name=OTHER).click()
        assert page.locator("#chat-input").input_value() == TYPED
        assert page.evaluate("() => document.activeElement.id") == "chat-input"
        # The example sits in the draft, so it stays after closing (the input event ran).
        page.locator("#chat-input").fill("")
        page.get_by_role("button", name=EXAMPLE).click()
        assert page.evaluate("() => localStorage.getItem('vibesynergy-chat-draft')") == EXAMPLE

        # Sent: the intro is gone.
        page.locator("dialog.chat-dialog [data-chat-send]").click()
        page.wait_for_function(
            "() => document.querySelector('.chat-coach .chat-text')?.textContent", timeout=20000
        )
        assert page.locator(".chat-intro").count() == 0
        assert page.evaluate(FITS) <= 0

        # Reload: the history exists, so the intro does not come back.
        page.reload()
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        # The open chat comes back open after a reload; open it if it did not.
        page.wait_for_timeout(1500)
        if not page.locator("dialog.chat-dialog[open]").count():
            page.locator("header .chat-open").click()
        page.locator(".chat-msg").first.wait_for(timeout=10000)
        assert page.locator(".chat-intro").count() == 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()
