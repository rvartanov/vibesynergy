"""The chat with the AI coach as an overlay at phone width (#382 step 3a). It opens from the
header on any page, fills the screen without sideways scrolling, keeps what you typed when
you close it or change page, sends a message and shows the answer, and closes with Escape,
back to the button. Without an AI coach it says so, links to the setting and has no input.

A throwaway portal with synthetic data in Chrome's phone emulation; the model is a scripted
fake, so nothing leaves the test.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

PHONE = {"width": 375, "height": 812}
KEY = "sk-ant-api03-SYNTHETIC-chat-browser-key"
DRAFT = "Kan de duurloop van morgen naar donderdag?"

FITS = """() => {
  const box = document.querySelector('dialog.chat-dialog').getBoundingClientRect();
  const de = document.documentElement;
  const input = document.querySelector('#chat-input');
  return {sideways: Math.max(de.scrollWidth - de.clientWidth,
                             document.querySelector('.chat-frame').scrollWidth - box.width),
          left: Math.round(box.left), right: Math.round(box.right),
          inputRight: input && input.offsetParent
            ? Math.round(input.getBoundingClientRect().right) : null};
}"""


class Fake:
    """Notes an agreement in the AI coach's memory, then answers."""

    def __init__(self):
        self.calls = 0

    def create(self, request):
        self.calls += 1
        if self.calls == 1:
            return {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu_1",
                        "name": "vibesynergy_coach_memory_write",
                        "input": {
                            "action": "add",
                            "kind": "preference",
                            "text": "Liever op donderdag",
                            "reason": "Zei hij in het gesprek",
                        },
                    }
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 900, "output_tokens": 40},
            }
        return {
            "content": [{"type": "text", "text": "Prima: donderdag staat, rustig tempo."}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 900, "output_tokens": 40},
        }


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, server={"public_url": "https://server.example.ts.net"})
    rt = Runtime.open(settings)
    yield rt
    rt.close()


META = re.compile(r"/api/(v1/)?meta(\?|$)")


def _open(page) -> None:
    page.locator("header .chat-open").click()
    page.locator("dialog.chat-dialog[open]").wait_for(timeout=10000)
    page.wait_for_function(
        "() => !document.querySelector('dialog.chat-dialog [data-chat-log]')"
        ".textContent.includes('…') || document.querySelector('.chat-empty, .chat-msg')",
        timeout=10000,
    )


def _fits(page, where: str) -> None:
    m = page.evaluate(FITS)
    assert m["sideways"] <= 0 and m["left"] == 0 and m["right"] == PHONE["width"], (where, m)
    if m["inputRight"] is not None:
        assert m["inputRight"] <= PHONE["width"], (where, m)


def test_without_an_ai_coach_the_chat_links_to_the_setting(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        _open(page)
        notice = page.locator("dialog.chat-dialog [data-chat-state] a")
        notice.wait_for(timeout=10000)
        assert notice.get_attribute("href") == "#/coach/settings"
        assert not page.locator("#chat-input").is_visible()
        _fits(page, "off")
        assert run_axe(page) == []
        page.keyboard.press("Escape")
        page.locator("dialog.chat-dialog[open]").wait_for(state="detached", timeout=5000)
        assert page.evaluate("() => document.activeElement.classList.contains('chat-open')")
        assert not errors, errors
        browser.close()


def test_the_chat_opens_keeps_the_draft_and_answers(rt, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    fake = Fake()
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        _open(page)
        page.locator(".chat-empty").wait_for(timeout=10000)
        assert page.evaluate("() => document.activeElement.id") == "chat-input"
        _fits(page, "open, empty")
        page.locator("#chat-input").fill(DRAFT)

        # Back closes the chat, not the page behind it (#1177); the draft stays.
        page.evaluate("history.back()")
        page.locator("dialog.chat-dialog[open]").wait_for(state="detached", timeout=5000)
        assert page.evaluate("() => location.hash") == "#/dashboard"
        _open(page)
        assert page.locator("#chat-input").input_value() == DRAFT

        # Closed with Escape, another page, opened again: the draft is still there.
        page.keyboard.press("Escape")
        page.locator("dialog.chat-dialog[open]").wait_for(state="detached", timeout=5000)
        page.goto(f"{base}/#/schedule")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        _open(page)
        assert page.locator("#chat-input").input_value() == DRAFT

        # Behind a share link in the same tab the owner's draft is not shown, and it stays.
        def shared(route):
            reply = route.fetch()
            body = reply.json()
            body["data"]["athlete"] = None
            route.fulfill(response=reply, json=body)

        for link, shown in ((True, ""), (False, DRAFT)):
            if link:
                page.route(META, shared)
            else:
                page.unroute(META)
            page.keyboard.press("Escape")
            page.locator("dialog.chat-dialog[open]").wait_for(state="detached", timeout=5000)
            page.reload()
            page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
            _open(page)
            assert page.locator("#chat-input").input_value() == shown
            if link:
                page.locator("#chat-input").fill("Van een ander")

        # Sent: the message and the answer show, the field is empty again.
        page.locator("dialog.chat-dialog [data-chat-send]").click()
        page.wait_for_function(
            "() => document.querySelector('.chat-coach .chat-text')?.textContent"
            " || document.querySelector('.chat-coach .chat-note')",
            timeout=20000,
        )
        assert page.locator(".chat-coach .chat-note").count() == 0, page.inner_text(".chat-log")
        assert page.locator(".chat-mine .chat-text").inner_text() == DRAFT
        assert "donderdag staat" in page.locator(".chat-coach .chat-text").inner_text()
        assert page.locator("#chat-input").input_value() == ""
        assert page.evaluate("() => localStorage.getItem('vibesynergy-chat-draft')") is None
        _fits(page, "after an answer")
        fold = page.locator(".chat-coach .chat-changes-fold")
        assert fold.locator("summary").inner_text() == "1 wijziging gedaan"
        fold.locator("summary").click()
        assert "Vastgelegd in het geheugen" not in fold.inner_text()
        assert "Liever op donderdag" in fold.locator("li").inner_text()
        assert run_axe(page) == []

        # Following the line's link closes the chat; the focus goes to that page's heading.
        fold.locator("a").click()
        page.locator("dialog.chat-dialog[open]").wait_for(state="detached", timeout=5000)
        page.wait_for_function("() => location.hash === '#/coach/log'", timeout=5000)
        page.wait_for_function(
            "() => document.activeElement && document.activeElement.tagName === 'H1'"
            " && document.activeElement.closest('#view')",
            timeout=10000,
        )
        assert not errors, errors
        browser.close()


ANSWER = """# Thursday it is
Moved the long run; keep it easy.

## Per day
### Thu
- Run long run 1h30
  - Z1-Z2 <script>window.pwned = 1</script>

## Let op
! Sore knee? Skip it."""


class CardFake:
    """Answers once, in the card notation of the coach writing style (#501)."""

    def create(self, request):
        return {
            "content": [{"type": "text", "text": ANSWER}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 900, "output_tokens": 40},
        }


def test_an_answer_in_the_card_notation_shows_as_blocks(rt, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "en"})
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": CardFake())
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        _open(page)
        page.locator("#chat-input").fill("Can the long run go to Thursday?")
        page.locator("dialog.chat-dialog [data-chat-send]").click()
        card = page.locator(".chat-coach .chat-rich .rich-text")
        card.wait_for(timeout=20000)
        assert card.locator(".rt-title").inner_text() == "Thursday it is"
        assert card.locator(".rt-daily .rt-day").inner_text() == "Thu"
        assert card.locator(".rt-warn-icon[aria-label]").count() == 1
        assert "<script>" in card.inner_text()  # text, never run
        assert page.evaluate("window.pwned") is None
        assert card.locator(".zone-badge").count() == 2
        _fits(page, "card answer")
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_a_chat_the_own_agent_answers_takes_messages_without_an_ai_coach(rt) -> None:
    from test_task_handler import connect, due, set_handler

    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    connect(rt)
    set_handler(rt, "chat", "mcp")
    prefs.save(rt.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        _open(page)
        note = page.locator("dialog.chat-dialog [data-chat-state]")
        note.wait_for(timeout=10000)
        assert note.inner_text().strip() == "Your own AI agent answers here."
        assert note.locator("a").count() == 0  # no "Set up the AI coach" link
        page.fill("#chat-input", DRAFT)
        page.locator("[data-chat-send]").click()
        page.locator(".chat-msg", has_text=DRAFT).wait_for(timeout=10000)
        page.locator("[data-chat-status]", has_text="Your own AI agent answers here.").wait_for()
        assert not page.locator("[data-chat-stop]").is_visible()
        found = due(rt, "chat")
        assert len(found) == 1 and DRAFT not in str(found[0])
        # The agent picks it up and answers: the open chat shows both by itself (#844).
        message = found[0]["context"]["message_id"]
        chat_q.mark_seen(rt.engine, [message], "pat:t-agent")
        page.locator(".chat-mine .chat-seen", has_text="Seen").wait_for(timeout=15000)
        chat_q.agent_reply(
            rt.engine,
            message,
            "Rustig aan vandaag.",
            key=chat_q.reply_key(message),
            author="client:pat:t-agent",
            day=date(2026, 1, 14),
        )
        page.locator(".chat-coach", has_text="Rustig aan vandaag.").wait_for(timeout=15000)
        assert page.locator(".chat-seen").count() == 0
        _fits(page, "agent")
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_an_answer_survives_a_restart_of_the_app(rt, monkeypatch) -> None:
    """The stream ends in the middle and a proxy answers 502 while the app starts again."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "en"})
    fake = Fake()
    fake.calls = 1  # answers at once
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    down = []

    def answer(route):
        if down and down[0] == "down":
            route.fulfill(status=502, body="Bad gateway")
        else:
            route.continue_()

    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True).new_page()
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        _open(page)
        page.locator(".chat-empty").wait_for(timeout=10000)

        def cut(route):
            down.append("down")
            route.fulfill(status=502, body="Bad gateway")

        page.route("**/version", answer)
        page.route("**/api/chat?*", answer)
        page.route("**/api/chat", answer)
        page.route("**/api/chat/messages/*/stream*", cut)
        page.locator("#chat-input").fill(DRAFT)
        page.locator("dialog.chat-dialog [data-chat-send]").click()
        page.get_by_text("The app restarts. Your answer follows in a moment.").wait_for()
        assert page.locator(".chat-dialog .notice.error").count() == 0
        page.unroute("**/api/chat/messages/*/stream*")
        down[:] = ["up"]
        page.get_by_text("Prima: donderdag staat").wait_for(timeout=15000)
        assert page.locator(".chat-dialog .notice.error").count() == 0
        browser.close()
