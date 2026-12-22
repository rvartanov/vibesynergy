"""A completed workout opens the feedback form in the main chat at phone width."""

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
from test_evidence import put

from vibesynergy.coach_runner import runner
from vibesynergy.model import Activity
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration
BUTTON = "[data-activity-talk]"
CHAT = "dialog.chat-dialog[open]"


@pytest.fixture
def activity_page(runtime, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    put(
        runtime,
        "garmin",
        Activity("example", NOW, DAY, "running", name="Synthetic run", elapsed_s=1800),
    )
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    mode = getattr(request, "param", "own")
    if mode == "coaching":
        from vibesynergy.query import coaching

        coaching.set_override(runtime.engine, "garmin:example", True)
    if mode != "off":
        enable(runtime)
    fake = FakeModel(
        tool_use(
            "chat_function_start",
            {"function": "activity", "ask": ["feel", "observation", "request"]},
        ),
        said("Hoe voelde het?"),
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
            page.goto(f"{base}/#/activity/garmin:example")
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            yield page
        finally:
            browser.close()


@pytest.mark.parametrize("keyboard", [False, True], ids=["touch", "keyboard"])
def test_open_activity_feedback(activity_page, keyboard):
    page = activity_page
    button = page.get_by_role("button", name="Bespreek het met je AI-coach")
    assert button.is_visible()
    layout_settled(page, 375)
    assert run_axe(page) == []
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as sent:
        if keyboard:
            assert tab_until(
                page, "() => document.activeElement?.matches('[data-activity-talk]')", steps=200
            )
            page.keyboard.press("Enter")
        else:
            button.tap()
    assert sent.value.post_data_json["form"] == {
        "function": "activity",
        "answers": {"activity_id": "garmin:example"},
    }
    form = page.locator(f'{CHAT} .chat-ask[data-function="activity"]')
    form.locator("[data-chat-ask-send]").wait_for(timeout=30000)
    assert form.locator('[name="observation"]').is_visible()
    assert "Feedback op een activiteit" in page.locator(f"{CHAT} .chat-mine").inner_text()
    assert page.locator(CHAT).evaluate("el => el.contains(document.activeElement)")
    layout_settled(page, 375)
    assert run_axe(page) == []
    form.locator('[name="observation"]').fill("Mijn benen voelden zwaar.")
    form.locator('[name="request"]').fill("Wat betekent dit voor morgen?")
    with page.expect_request(
        lambda r: r.method == "POST" and urlsplit(r.url).path == "/api/chat/messages"
    ) as reply:
        form.locator("[data-chat-ask-send]").click()
    assert reply.value.post_data_json["text"] == "Wat betekent dit voor morgen?"
    assert (
        reply.value.post_data_json["form"]["answers"]["observation"] == "Mijn benen voelden zwaar."
    )
    page.locator(f"{CHAT} .chat-coach").get_by_text("Dat nemen we mee.").wait_for()


@pytest.mark.parametrize("activity_page", ["coaching"], indirect=True)
def test_no_activity_button_on_irrelevant_page(activity_page):
    assert activity_page.locator(BUTTON).count() == 0
    assert activity_page.locator("[data-coach-talk-off]").count() == 0


@pytest.mark.parametrize("activity_page", ["off"], indirect=True)
def test_activity_button_is_greyed_with_a_way_to_set_up_the_ai_coach(activity_page):
    page = activity_page
    assert page.locator(BUTTON).count() == 0  # nothing opens the chat
    name = "Bespreek het met je AI-coach"
    off = page.locator("[data-coach-talk-off]").filter(has=page.get_by_role("button", name=name))
    off.wait_for()
    button = off.get_by_role("button", name=name)
    assert button.get_attribute("aria-disabled") == "true"
    assert "Hiervoor is een AI-coach nodig." in off.inner_text()
    link = off.get_by_role("link", name="AI-coach instellen")
    assert link.get_attribute("href") == "#/coach/settings"
    layout_settled(page, 375)
    assert run_axe(page) == []
