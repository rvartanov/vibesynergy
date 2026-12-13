"""A diary note opens the diary function in the main chat at phone width."""

from datetime import timedelta
from urllib.parse import urlsplit

import pytest
from browser_helpers import (
    axe_script,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_chat import DAY, NOW, FakeModel, enable, said, tool_use
from test_chat_functions import freeze

from vibesynergy.coach_runner import runner
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal

pytestmark = pytest.mark.integration
BUTTON = "[data-note-talk]"
CHAT = "dialog.chat-dialog[open]"


@pytest.fixture
def diary_page(runtime, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    note = journal.add_note(
        runtime.engine,
        text="Sore throat since last night.",
        start=DAY - timedelta(days=1),
        tags=["sick"],
    )
    if getattr(request, "param", "on") == "on":
        enable(runtime)
    fake = FakeModel(
        tool_use("chat_function_start", {"function": "diary", "ask": ["want", "request"]}),
        said("Wat wil je dat er gebeurt?"),
        said("Dat nemen we mee."),
    )
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        page.note_id = note["id"]
        try:
            page.goto(f"{base}/#/diary")
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            page.locator("[data-diary-days]").wait_for()
            yield page
        finally:
            browser.close()


@pytest.mark.parametrize("keyboard", [False, True], ids=["touch", "keyboard"])
def test_open_diary_note_in_chat(diary_page, keyboard):
    page = diary_page
    button = page.get_by_role("button", name="Bespreek met je AI-coach")
    assert button.is_visible()
    layout_settled(page, 375)
    assert run_axe(page) == []
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as sent:
        if keyboard:
            assert tab_until(
                page, "() => document.activeElement?.matches('[data-note-talk]')", steps=200
            )
            page.keyboard.press("Enter")
        else:
            button.tap()
    assert sent.value.post_data_json["form"] == {
        "function": "diary",
        "answers": {"note_id": page.note_id},
    }
    form = page.locator(f'{CHAT} .chat-ask[data-function="diary"]')
    form.locator("[data-chat-ask-send]").wait_for(timeout=30000)
    assert form.locator('[name="request"]').is_visible()
    assert "dagboeknotitie" in page.locator(f"{CHAT} .chat-mine").inner_text()
    assert page.locator(CHAT).evaluate("el => el.contains(document.activeElement)")
    layout_settled(page, 375)
    assert run_axe(page) == []
    form.locator('[name="request"]').fill("Ik wil donderdag graag weer lopen.")
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as reply:
        form.locator("[data-chat-ask-send]").click()
    answers = reply.value.post_data_json["form"]["answers"]
    assert answers["request"] == "Ik wil donderdag graag weer lopen."
    page.locator(f"{CHAT} .chat-coach").get_by_text("Dat nemen we mee.").wait_for()


@pytest.mark.parametrize("diary_page", ["off"], indirect=True)
def test_no_note_button_without_a_working_ai_coach(diary_page):
    assert diary_page.locator("[data-diary-days] li").count() > 0
    assert diary_page.locator(BUTTON).count() == 0
