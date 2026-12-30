"""A race sheet in Plan → Races opens the race function in the main chat at phone width."""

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
from tests_helpers import add_race

from vibesynergy.coach_runner import runner
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration
BUTTON = "[data-race-talk]"
CHAT = "dialog.chat-dialog[open]"
SHEET = "dialog.item-sheet[open]"


@pytest.fixture
def race_page(runtime, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    race_id = add_race(runtime.engine, "Example Half", DAY + timedelta(days=40), "A")
    if getattr(request, "param", "on") == "on":
        enable(runtime)
    fake = FakeModel(
        tool_use("chat_function_start", {"function": "race", "ask": ["change", "request"]}),
        said("Wat is er veranderd?"),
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
        page.race_id = race_id
        try:
            page.goto(f"{base}/#/planning/events")
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            page.locator("[data-race-open]").first.click()
            page.locator(SHEET).wait_for()
            yield page
        finally:
            browser.close()


@pytest.mark.parametrize("keyboard", [False, True], ids=["touch", "keyboard"])
def test_open_race_change_in_chat(race_page, keyboard):
    page = race_page
    button = page.get_by_role("button", name="Bespreek het schema met je AI-coach")
    button.scroll_into_view_if_needed()
    assert button.is_visible()
    layout_settled(page, 375)
    assert run_axe(page) == []
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as sent:
        if keyboard:
            assert tab_until(
                page, "() => document.activeElement?.matches('[data-race-talk]')", steps=200
            )
            page.keyboard.press("Enter")
        else:
            button.tap()
    assert sent.value.post_data_json["form"] == {
        "function": "race",
        "answers": {"race_id": page.race_id},
    }
    form = page.locator(f'{CHAT} .chat-ask[data-function="race"]')
    form.locator("[data-chat-ask-send]").wait_for(timeout=30000)
    assert form.locator('[name="request"]').is_visible()
    assert page.locator(CHAT).evaluate("el => el.contains(document.activeElement)")
    layout_settled(page, 375)
    assert run_axe(page) == []
    form.locator('[name="request"]').fill("De wedstrijd is een week later.")
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as reply:
        form.locator("[data-chat-ask-send]").click()
    answers = reply.value.post_data_json["form"]["answers"]
    assert answers["request"] == "De wedstrijd is een week later."
    page.locator(f"{CHAT} .chat-coach").get_by_text("Dat nemen we mee.").wait_for()


@pytest.mark.parametrize("race_page", ["off"], indirect=True)
def test_race_button_is_greyed_with_a_way_to_set_up_the_ai_coach(race_page):
    page = race_page
    assert page.locator(BUTTON).count() == 0  # nothing opens the chat
    off = page.locator(f"{SHEET} [data-coach-talk-off]")
    off.scroll_into_view_if_needed()
    assert (
        off.get_by_role("button", name="Bespreek het schema met je AI-coach").get_attribute(
            "aria-disabled"
        )
        == "true"
    )
    assert "Hiervoor is een AI-coach nodig." in off.inner_text()
    assert (
        off.get_by_role("link", name="AI-coach instellen").get_attribute("href")
        == "#/coach/settings"
    )
    layout_settled(page, 375)
    assert run_axe(page) == []
