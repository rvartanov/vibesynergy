"""What the AI coach changed in an answer, at 390 px (#423). One collapsed line says how many
changes were made; opened, each change is told in plain words with its own Undo; "Undo
everything from this answer" shows only when every change can be undone there; a change that
waits for the athlete stays visible above the line; an answer that changed nothing has no
line. Axe finds nothing, nothing scrolls sideways, and the list is reachable by keyboard.

A throwaway portal with synthetic data in Chrome's phone emulation; the answers are stored
directly, so no model is involved and nothing leaves the test.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.coach_runner import chat
from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_approval, manual_entries, plan_model
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}
SIDEWAYS = """() => {
  const de = document.documentElement;
  const frame = document.querySelector('dialog.chat-dialog[open] .chat-frame');
  const inner = frame ? frame.scrollWidth - frame.clientWidth : 0;
  return Math.max(de.scrollWidth - de.clientWidth, inner);
}"""
RIDE = "Warmup\n- 10m 50-60%\n\nMain set\n- 40m 65-75%\n\nCooldown\n- 10m 50-60%"


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, server={"public_url": "https://server.example.ts.net"})
    rt = Runtime.open(settings)
    yield rt
    rt.close()


def _item(rt, tool, arguments, data):
    return chat.tool_item(tool, json.dumps({"data": data}), False, arguments, rt.engine)


def _answer(rt, text, tools):
    session = chat_q.main_session(rt.engine)
    _, answer = chat_q.start_turn(rt.engine, session["id"], f"Vraag: {text}")
    chat_q.finish(rt.engine, answer["id"], text=text, tools=tools, status="done")


def _seed(rt):
    today = today_in(rt.settings.timezone)
    start = today - timedelta(days=today.weekday())
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=27),
        reason="new season",
        author="athlete",
    )
    ids = [
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=today + timedelta(days=n),
            name=name,
            sport="Ride",
            description=RIDE,
            reason="plan",
            author="athlete",
        )["session_id"]
        for n, name in ((1, "Endurance ride 60"), (2, "Tempo ride 45"))
    ]
    tools = []
    for n, session in enumerate(ids):
        args = {
            "reason": "Rest first",
            "session_id": session,
            "date": (today + timedelta(days=5 + n)).isoformat(),
        }
        change = chat_approval.apply(
            rt,
            tool="vibesynergy_plan_session_move",
            arguments=args,
            reason="Rest first",
            confirmation="Yes, move it",
            key=f"key-{n}",
            author="test",
            app="Chat app",
        )
        link = f"#/inbox?change={change['id']}"
        data = {"status": "applied", "change_id": change["id"], "link": link}
        tools.append(_item(rt, "vibesynergy_plan_session_move", args, data))
    _answer(rt, "Twee ritten verplaatst.", tools)
    memory = _item(
        rt,
        "vibesynergy_coach_memory_write",
        {"action": "add", "text": "Prefers Thursday for the long ride", "reason": "Said so"},
        {"item_id": "coach-1", "link": "#/coach/log", "undo": True},
    )
    note = _item(rt, "vibesynergy_add_note", {"text": "Legs felt heavy"}, {"link": "#/diary"})
    _answer(rt, "Genoteerd.", [memory, note])
    waiting = _item(
        rt,
        "vibesynergy_race_add",
        {"name": "Spring 10k", "date": "2031-04-06", "sport": "run"},
        {"status": "waiting", "link": "#/inbox?proposal=1", "written": False},
    )
    _answer(rt, "Dit wacht op jou.", [waiting])
    _answer(rt, "Alleen gelezen.", [{"tool": "vibesynergy_today", "ok": True}])
    return ids


def test_the_changes_of_an_answer_are_one_line_with_the_details_inside(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(rt)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(
            viewport=PHONE, is_mobile=True, has_touch=True, reduced_motion="reduce"
        )
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        dialogs: list[str] = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        page.locator("header .chat-open").click()
        page.locator("dialog.chat-dialog[open]").wait_for(timeout=10000)
        page.locator(".chat-msg .chat-coach, .chat-coach").first.wait_for(timeout=10000)

        folds = page.locator(".chat-changes-fold")
        assert folds.count() == 2  # the read-only answer and the waiting one have no line
        first, second = folds.nth(0), folds.nth(1)
        assert first.locator("summary").inner_text() == "2 changes made"
        assert second.locator("summary").inner_text() == (
            "2 changes made (memory: 1, diary notes: 1)"
        )
        assert first.get_attribute("open") is None  # collapsed by default
        assert page.evaluate(SIDEWAYS) <= 0

        # The waiting change stays visible above the line, folded into nothing.
        waiting = page.locator(".chat-waiting")
        assert waiting.count() == 1 and waiting.is_visible()
        assert "Spring 10k" in waiting.inner_text()
        assert waiting.locator("a").inner_text() == "Waiting for you"
        # An answer that changed nothing has neither a line nor a link.
        read_only = page.locator(".chat-coach", has_text="Alleen gelezen.")
        assert read_only.locator(".chat-changes").count() == 0

        # Keyboard: the summary opens with Enter; the list says what was changed.
        first.locator("summary").focus()
        page.keyboard.press("Enter")
        assert first.get_attribute("open") is not None
        items = first.locator("ul.chat-change-list > li")
        assert items.count() == 2
        text = items.nth(0).inner_text()
        assert "Moved" in text and "Endurance ride 60" in text and "→" in text
        assert "Undo everything from this answer" in first.inner_text()
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        # One open at a time: opening the other closes this one.
        second.locator("summary").click()
        assert first.get_attribute("open") is None and second.get_attribute("open") is not None
        entries = second.locator("ul.chat-change-list > li")
        assert "Prefers Thursday for the long ride" in entries.nth(0).inner_text()
        assert entries.nth(0).locator("a").inner_text() == "Undo or comment"
        assert entries.nth(1).locator("a").inner_text() == "Show"
        # Something can only be undone on its page, so there is no "undo everything".
        assert second.locator("[data-chat-undo-all]").count() == 0
        assert run_axe(page) == []

        # One undo inside the opened list takes back that session only.
        first.locator("summary").click()
        first.locator("[data-chat-undo]").first.click()
        first.locator(".chip", has_text="Undone").first.wait_for(timeout=10000)
        assert not dialogs
        # With one change gone, "undo everything" is no longer offered for the rest alone.
        assert first.locator("[data-chat-undo]").count() == 1
        assert not errors, errors
        browser.close()


def test_undo_everything_asks_once_and_takes_back_every_change(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(rt)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        page = context.new_page()
        dialogs: list[str] = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        page.goto(f"{base}/#/dashboard")
        page.locator("header .chat-open").click()
        fold = page.locator(".chat-changes-fold").first
        fold.wait_for(timeout=10000)
        fold.locator("summary").click()
        fold.locator("[data-chat-undo-all]").click()
        fold.locator(".chip", has_text="Undone").nth(1).wait_for(timeout=10000)
        assert dialogs == ["Undo 2 changes from this answer?"]
        assert fold.locator("[data-chat-undo]").count() == 0
        assert fold.locator("[data-chat-undo-all]").count() == 0
        with rt.engine.connect() as conn:
            from sqlalchemy import select

            from vibesynergy.store.schema import plan_chat_change

            states = [r.status for r in conn.execute(select(plan_chat_change.c.status))]
        assert states == ["undone", "undone"]
        browser.close()


def test_a_weight_from_his_own_words_is_undone_under_the_answer(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    today = today_in(rt.settings.timezone).isoformat()
    args = {"kind": "weight", "weight_kg": 75.2}
    saved = manual_entries.add_weight(rt, day=today, clock=None, kg=75.2)
    _answer(rt, "Opgeslagen.", [_item(rt, "vibesynergy_manual_add", args, saved)])
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        page.add_init_script(axe_script())
        page.goto(f"{base}/#/planning")
        page.locator("header .chat-open").click()
        fold = page.locator(".chat-changes-fold")
        fold.locator("summary").tap()
        assert "75" in fold.locator(".chat-change-fields").inner_text()
        assert run_axe(page) == []
        if shots := os.environ.get("PART_SHOT"):
            fold.screenshot(path=f"{shots}/manual.png")
        with page.expect_response("**/api/manual/undo*") as sent:
            fold.locator("[data-chat-undo]").tap()
        assert sent.value.ok
        fold.locator(".chip").wait_for()
        assert manual_entries.gone(rt.engine, [saved["id"]])
        browser.close()


def test_the_line_says_that_the_helper_is_looking_further(rt, monkeypatch) -> None:
    """#1053: the helper model took over, and its first words are still to come."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    session = chat_q.main_session(rt.engine)
    chat_q.start_turn(rt.engine, session["id"], "Is my season still right?")
    # No turn runs here: without this the page would call the answer cut off.
    monkeypatch.setattr(chat, "recover", lambda *_args, **_kwargs: None)
    event = f"event: tool\ndata: {json.dumps({'tool': chat.PLAN_TOOL})}\n\n"
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport=PHONE)
        page.route(
            "**/api/chat/messages/*/stream*",
            lambda route: route.fulfill(content_type="text/event-stream", body=event),
        )
        page.goto(f"{base}/#/dashboard")
        page.locator("header .chat-open").click()
        page.locator(".chat-doing", has_text="Looking further into this…").wait_for(timeout=10000)
        browser.close()
