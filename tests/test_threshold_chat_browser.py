"""Zones & thresholds opens the threshold-test function in the main chat at phone width."""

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

pytestmark = pytest.mark.integration
BUTTON = "[data-threshold-talk]"
CHAT = "dialog.chat-dialog[open]"


@pytest.fixture
def zones_page(runtime, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    if getattr(request, "param", "on") == "on":
        enable(runtime)
    fake = FakeModel(
        tool_use("chat_function_start", {"function": "threshold", "ask": ["test"]}),
        said("Welke test wil je doen?"),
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
        try:
            page.goto(f"{base}/#/zones")
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            page.locator("[data-zones-status]").wait_for(state="attached")
            yield page
        finally:
            browser.close()


@pytest.mark.parametrize("keyboard", [False, True], ids=["touch", "keyboard"])
def test_open_threshold_test_planning(zones_page, keyboard):
    page = zones_page
    button = page.get_by_role("button", name="Plan een test met je AI-coach")
    assert button.is_visible()
    layout_settled(page, 375)
    assert run_axe(page) == []
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as sent:
        if keyboard:
            assert tab_until(
                page, "() => document.activeElement?.matches('[data-threshold-talk]')", steps=200
            )
            page.keyboard.press("Enter")
        else:
            button.tap()
    assert sent.value.post_data_json["form"] == {"function": "threshold", "answers": {}}
    form = page.locator(f'{CHAT} .chat-ask[data-function="threshold"]')
    form.locator("[data-chat-ask-send]").wait_for(timeout=30000)
    assert "Een drempeltest plannen" in page.locator(f"{CHAT} .chat-mine").inner_text()
    assert page.locator(CHAT).evaluate("el => el.contains(document.activeElement)")
    layout_settled(page, 375)
    assert run_axe(page) == []


@pytest.mark.parametrize("zones_page", ["off"], indirect=True)
def test_threshold_button_is_greyed_with_a_way_to_set_up_the_ai_coach(zones_page):
    page = zones_page
    assert page.locator(BUTTON).count() == 0  # nothing opens the chat
    off = page.locator("[data-coach-talk-off]")
    off.wait_for()
    assert (
        off.get_by_role("button", name="Plan een test met je AI-coach").get_attribute(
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
