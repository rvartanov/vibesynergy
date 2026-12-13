"""The week in Plan → Calendar opens the week review in the main chat at phone width."""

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
BUTTON = "[data-week-talk]"
CHAT = "dialog.chat-dialog[open]"


@pytest.fixture
def week_page(runtime, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    if getattr(request, "param", "on") == "on":
        enable(runtime)
    fake = FakeModel(
        tool_use("chat_function_start", {"function": "week", "ask": ["feel", "next_week"]}),
        said("Hoe voelde de week?"),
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
            page.goto(f"{base}/#/schedule?view=week&date={DAY.isoformat()}")
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            page.locator("[data-week-view]").wait_for()
            yield page
        finally:
            browser.close()


@pytest.mark.parametrize("keyboard", [False, True], ids=["touch", "keyboard"])
def test_open_week_review(week_page, keyboard):
    page = week_page
    button = page.get_by_role("button", name="Bespreek de week met je AI-coach")
    assert button.is_visible()
    layout_settled(page, 375)
    assert run_axe(page) == []
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as sent:
        if keyboard:
            assert tab_until(
                page, "() => document.activeElement?.matches('[data-week-talk]')", steps=200
            )
            page.keyboard.press("Enter")
        else:
            button.tap()
    assert sent.value.post_data_json["form"] == {
        "function": "week",
        "answers": {"week": "this"},
    }
    form = page.locator(f'{CHAT} .chat-ask[data-function="week"]')
    form.locator("[data-chat-ask-send]").wait_for(timeout=30000)
    assert form.locator('[name="next_week"]').is_visible()
    assert "De week terugkijken" in page.locator(f"{CHAT} .chat-mine").inner_text()
    assert page.locator(CHAT).evaluate("el => el.contains(document.activeElement)")
    layout_settled(page, 375)
    assert run_axe(page) == []
    form.locator('[name="next_week"]').fill("Minder hardlopen.")
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as reply:
        form.locator("[data-chat-ask-send]").click()
    assert reply.value.post_data_json["form"]["answers"]["next_week"] == "Minder hardlopen."
    page.locator(f"{CHAT} .chat-coach").get_by_text("Dat nemen we mee.").wait_for()


@pytest.mark.parametrize("week_page", ["off"], indirect=True)
def test_week_button_is_greyed_with_a_way_to_set_up_the_ai_coach(week_page):
    page = week_page
    assert page.locator(BUTTON).count() == 0  # nothing opens the chat
    off = page.locator("[data-coach-talk-off]")
    off.wait_for()
    assert (
        off.get_by_role("button", name="Bespreek de week met je AI-coach").get_attribute(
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
