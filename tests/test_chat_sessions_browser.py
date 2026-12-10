"""Coach → Conversations and the chat's task rows at phone width (#382 step 3c, #421).

A separate conversation is started with a title, opens in the same chat window inside the
page, answers with its cost in the cost line, and is archived and brought back; the overlay
stays the main session. Settings → AI coach shows no model levels: the chat has its rows
"Chat", "Plan in the chat" and "Chat summary", each with provider, model and thinking level.
No sideways scrolling at 390 px, axe clean.

A throwaway portal with synthetic data in Chrome's phone emulation; the model is a scripted
fake, so nothing leaves the test.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}
KEY = "sk-ant-api03-SYNTHETIC-sessions-browser-key"
SIDEWAYS = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


class Fake:
    def create(self, request):
        return {
            "content": [{"type": "text", "text": "Twee keer per week techniek, rustig opbouwen."}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 900, "output_tokens": 40},
        }


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, server={"public_url": "https://server.example.ts.net"})
    rt = Runtime.open(settings)
    yield rt
    rt.close()


def _page(playwright, chrome, base):
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    context.add_init_script(axe_script())
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return browser, page, errors


def test_a_conversation_is_started_answered_and_archived(rt, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": Fake())
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome, base)
        page.goto(f"{base}/#/coach/chats")
        page.locator("#chats-title").wait_for(timeout=20000)
        assert page.locator("#view h1").inner_text() == "Gesprekken"
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        page.locator("#chats-title").fill("Zwemtechniek")
        page.locator("[data-chats-new] button[type=submit]").click()
        page.wait_for_function("() => /^#\\/coach\\/chats\\/\\d+$/.test(location.hash)")
        page.locator("[data-chats-window] .chat-empty").wait_for(timeout=10000)
        assert page.locator("#view h1").inner_text() == "Zwemtechniek"
        field = page.locator("[data-chats-window] [data-chat-input]")
        field.fill("Hoe vaak moet ik zwemmen?")
        page.locator("[data-chats-window] [data-chat-send]").click()
        page.wait_for_function(
            "() => document.querySelector('[data-chats-window] .chat-coach .chat-text')"
            "?.textContent || document.querySelector('[data-chats-window] .chat-coach .chat-note')",
            timeout=20000,
        )
        assert "techniek" in page.locator("[data-chats-window] .chat-coach .chat-text").inner_text()
        assert "Niveau" not in page.locator("[data-chats-window] .chat-coach").inner_text()
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        # The overlay is the main session: the conversation's messages are not in it.
        page.locator("header .chat-open").click()
        page.locator("dialog.chat-dialog .chat-empty").wait_for(timeout=10000)
        page.keyboard.press("Escape")
        page.locator("dialog.chat-dialog[open]").wait_for(state="detached", timeout=5000)

        # The main chat is the first row of the list and has no Archive button; the
        # conversation is archived at once (one line with Undo), then brought back.
        page.locator(".chats-nav a").click()
        page.locator("[data-chats-aside]").wait_for(timeout=10000)
        assert page.locator(".chats-list li").first.get_attribute("data-chats-main") is not None
        assert "Hoofdgesprek" in page.locator(".chats-list li").first.inner_text()
        assert "Zwemtechniek" in page.locator(".chats-list").first.inner_text()
        assert page.locator("[data-chats-main] [data-chats-aside]").count() == 0
        page.locator("[data-chats-aside]").click()
        page.locator("[data-chats-restore]").wait_for(state="attached", timeout=10000)
        assert chat_q.sessions(rt.engine) == []
        page.locator("[data-chats-undo]").click()
        page.locator("[data-chats-aside]").wait_for(timeout=10000)
        assert [s["title"] for s in chat_q.sessions(rt.engine)] == ["Zwemtechniek"]
        page.locator("[data-chats-aside]").click()
        page.locator("[data-chats-restore]").wait_for(state="attached", timeout=10000)
        page.locator("details[name=chats-aside] summary").click()
        page.locator("[data-chats-restore]").click()
        page.locator(".chats-list a").wait_for(timeout=10000)
        assert [s["title"] for s in chat_q.sessions(rt.engine)] == ["Zwemtechniek"]
        assert page.evaluate(SIDEWAYS) <= 0
        assert not errors, errors
        browser.close()


def test_the_chat_rows_in_the_settings(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome, base)
        page.goto(f"{base}/#/coach/settings")
        page.locator("[data-task-card=plan_chat]").wait_for(timeout=20000)
        assert not page.locator("[data-level]").count()
        assert not page.locator("[name^=task-level-]").count()
        names = page.locator("[data-task-card] > summary strong").all_inner_texts()
        at = names.index("Chat")
        assert names[at : at + 3] == ["Chat", "Schema in de chat", "Samenvatting van de chat"]
        assert page.evaluate(SIDEWAYS) <= 0

        plan = page.locator("[data-task-card=plan_chat]")
        plan.locator("summary").click()
        field = plan.locator("input[data-pick=model]")  # no fetched list: a text field
        field.fill("claude-test-heavy-9")
        field.blur()
        page.wait_for_function(
            "() => document.querySelector('[data-runner-status]').textContent === 'Opgeslagen.'",
            timeout=10000,
        )
        chosen = runner_settings.choice(runner_settings.load(rt), "plan_chat")
        assert chosen["model"] == "claude-test-heavy-9"
        assert "claude-test-heavy-9" in plan.locator("[data-task-line]").inner_text()
        assert "Aanbevolen: een zwaar model" in plan.locator("[data-pick=advice]").inner_text()
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()
