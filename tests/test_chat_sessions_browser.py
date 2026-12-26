"""Coach → Conversations and the chat's task rows at phone width (#382 step 3c, #421).

A separate conversation is started with a title, opens in the same chat window inside the
page, answers with its cost in the cost line, and is archived and brought back; the overlay
stays the main session. Settings → AI coach shows no model levels: the chat has its rows
"Chat", the helper model and "Chat summary", each with provider, model and thinking level.
No sideways scrolling at 390 px, axe clean.

A throwaway portal with synthetic data in Chrome's phone emulation; the model is a scripted
fake, so nothing leaves the test.
"""

from __future__ import annotations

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


def _titles_become(page, rt, titles: list[str]) -> None:
    """The list shows the row before the request of Undo or Restore has been stored: wait
    for the stored sessions instead of asserting at once."""
    for _ in range(100):
        if [s["title"] for s in chat_q.sessions(rt.engine)] == titles:
            return
        page.wait_for_timeout(100)
    assert [s["title"] for s in chat_q.sessions(rt.engine)] == titles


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
        page.locator(".chats-start > summary").wait_for(timeout=20000)
        assert page.locator("#view h1").inner_text() == "Gesprekken"
        # Phone: the list first, the pane for a chat is not shown yet.
        assert page.locator(".chats-pane").is_hidden()
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        page.locator(".chats-start > summary").click()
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
        page.locator(".chats-back").click()
        page.locator("[data-chats-main]").wait_for(timeout=10000)
        assert page.locator(".chats-list li").first.get_attribute("data-chats-main") is not None
        assert "Hoofdgesprek" in page.locator(".chats-list li").first.inner_text()
        assert "Zwemtechniek" in page.locator(".chats-list").first.inner_text()
        # The main chat opens in the pane, has no menu to archive or delete it, and a
        # conversation's menu does (archive at once with Undo; delete asks once).
        page.locator("[data-chats-main] a").click()
        page.locator(
            "[data-chats-window] .chat-empty, [data-chats-window] .chat-coach"
        ).first.wait_for(timeout=10000)
        assert page.locator(".chats-menu").count() == 0
        page.locator(".chats-back").click()
        page.locator("[data-chats-item] a").click()
        page.locator(".chats-menu > summary").click()
        page.locator("[data-chats-toggle]").click()
        page.locator("[data-chats-undo]").wait_for(timeout=10000)
        assert chat_q.sessions(rt.engine) == []
        page.locator("[data-chats-undo]").click()
        page.locator("[data-chats-item] a").wait_for(timeout=10000)
        _titles_become(page, rt, ["Zwemtechniek"])
        page.locator("[data-chats-item] a").click()
        page.locator(".chats-menu > summary").click()
        page.locator("[data-chats-toggle]").click()
        page.locator("[data-chats-undo]").wait_for(timeout=10000)
        page.locator("details[name=chats-aside] summary").click()
        page.locator("[data-chats-restore]").click()
        page.locator("[data-chats-item] a").wait_for(timeout=10000)
        _titles_become(page, rt, ["Zwemtechniek"])
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        # Delete: one confirmation, then the conversation and its messages are gone.
        page.locator("[data-chats-item] a").click()
        page.locator(".chats-menu > summary").click()
        page.locator("[data-chats-delete]").click()
        assert "niet ongedaan" in page.locator("[data-chats-confirm]").inner_text()
        assert run_axe(page) == []
        page.locator("[data-chats-delete-no]").click()
        assert chat_q.sessions(rt.engine)
        page.locator("[data-chats-delete]").click()
        page.locator("[data-chats-delete-yes]").click()
        page.locator("[data-chats-main]").wait_for(timeout=10000)
        page.wait_for_function(
            "() => document.querySelector('[data-chats-status]').textContent.includes('Verwijderd')"
        )
        assert chat_q.sessions(rt.engine, aside=None) == []
        assert page.locator("[data-chats-item]").count() == 0
        assert not errors, errors
        browser.close()


def test_the_menu_works_while_the_messages_load(rt) -> None:
    """The menu shows before the messages are there; a tap on it then counts."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    made = chat_q.new_session(rt.engine, "Zwemtechniek")
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome, base)
        held = []
        # The chat window's own module does not arrive: nothing after it can run.
        page.route("**/js/chat.js*", lambda route: held.append(route))
        page.goto(f"{base}/#/coach/chats/{made['id']}")
        page.locator(".chats-menu > summary").click(timeout=20000)
        page.locator("[data-chats-toggle]").click()
        page.locator("[data-chats-undo]").wait_for(timeout=10000)
        assert held, "the module was asked for and is still on its way"
        assert chat_q.sessions(rt.engine) == []
        for route in held:
            route.continue_()
        assert not errors, errors
        browser.close()


def test_two_panes_on_a_wide_screen(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    chat_q.new_session(rt.engine, "Kniepijn")
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/coach/chats")
        page.locator(".chats-side [data-chats-main]").wait_for(timeout=20000)
        # List and pane side by side; nothing open yet, no back link.
        assert page.locator(".chats-pane").is_visible()
        assert "Kies een gesprek" in page.locator(".chats-pane").inner_text()
        side = page.locator(".chats-side").bounding_box()
        assert side["width"] < 400
        page.locator("[data-chats-item] a").click()
        page.locator("[data-chats-window] [data-chat-input]").wait_for(timeout=10000)
        assert page.locator(".chats-side").is_visible()
        assert page.locator(".chats-back").is_hidden()
        assert page.locator("[data-chats-item] a").get_attribute("aria-current") == "page"
        pane = page.locator(".chats-pane").bounding_box()
        assert pane["x"] > side["x"] + side["width"] - 1
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_the_chat_rows_in_the_settings(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome, base)
        page.goto(f"{base}/#/coach/tasks")
        chat = page.locator("[data-group-card=chat]")
        chat.locator("> summary").click(timeout=20000)
        assert not page.locator("[data-level]").count()
        assert not page.locator("[name^=task-level-]").count()
        names = chat.locator("[data-task-card] > summary strong").all_inner_texts()
        assert names == [
            "Chat", "Antwoord op je reactie", "Samenvatting van de chat", "Chat: hulpmodel"
        ]  # fmt: skip
        assert page.evaluate(SIDEWAYS) <= 0

        # The group's helper model is the one the chat calls in.
        plan = chat.locator('[data-model-slot="chat.helper"]')
        field = plan.locator("input[data-pick=model]")  # no fetched list: a text field
        field.fill("claude-test-heavy-9")
        field.blur()
        page.wait_for_function(
            "() => document.querySelector('[data-runner-status]').textContent === 'Opgeslagen.'",
            timeout=10000,
        )
        chosen = runner_settings.choice(runner_settings.load(rt), "plan_chat")
        assert chosen["model"] == "claude-test-heavy-9"
        assert "claude-test-heavy-9" in chat.locator("[data-group-line]").inner_text()
        assert "Aanbevolen: een zwaar model" in plan.locator("[data-pick=advice]").inner_text()
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_a_push_opens_the_main_chat_at_its_message(rt) -> None:
    """The link of a message the AI coach started (#844): that message is in view, not the
    end of the chat."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    ids = []
    for n in range(12):
        found = chat_q.coach_started(
            rt.engine,
            f"Bericht {n}. " + "Rustig opbouwen en goed eten. " * 12,
            key=str(n),
            about=f"topic:{n}",
            author="client:coach-runner",
            day=date(2026, 1, 14),
            limit=99,
        )
        ids.append(found["message"]["id"])
    in_view = """(id) => {
      const log = document.querySelector("[data-chats-window] [data-chat-log]");
      const box = log?.querySelector(`[data-chat-id="${id}"]`)?.getBoundingClientRect();
      const frame = log?.getBoundingClientRect();
      return Boolean(box) && box.top >= frame.top - 2 && box.top < frame.bottom;
    }"""
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome, base)
        page.goto(f"{base}/#/coach/chats/main?message={ids[4]}")
        page.wait_for_function(in_view, arg=ids[4], timeout=20000)
        assert not page.evaluate(in_view, ids[-1])
        page.goto(f"{base}/#/coach/chats/main")
        page.wait_for_function(in_view, arg=ids[-1], timeout=20000)
        assert errors == []
        browser.close()
