# ruff: noqa: F811
"""Full AI mode (#844) in the portal at phone width: the card in Settings → AI coach, the
icon in the chat and the list with Undo on the Coach page. Axe clean, no sideways scroll, in
Dutch and English. All data is synthetic."""

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_coach_runner import enable
from test_full_ai import save
from test_full_ai_changes import _data, _monday, plan, rt, set_ride  # noqa: F401

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration
SIZES = [("en", 375), ("nl", 320)]


@pytest.fixture
def eased(rt, plan):
    """A change the AI coach made by itself, before the browser runs its own event loop."""
    return _data(set_ride(rt, plan[0], _monday(rt), 40))["change_id"]


@pytest.fixture
def open_page():
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)

        def start(width):
            page = browser.new_page(
                viewport={"width": width, "height": 800}, is_mobile=True, has_touch=True
            )
            page.add_init_script(axe_script())
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            return page

        yield start
        browser.close()
    assert errors == []


def fits(page, width):
    layout_settled(page, width)
    page.evaluate("window.scrollTo(0, 0)")
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= width + 1


def test_without_an_ai_coach_the_switch_is_greyed_with_its_reason(runtime, open_page):
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base:
        page = open_page(375)
        page.goto(f"{base}/#/coach/settings")
        card = page.locator("[data-full-ai]")
        switch = card.get_by_role("switch")
        switch.wait_for()
        assert switch.is_disabled() and not switch.is_checked()
        assert "Set up and switch on the AI coach first." in card.inner_text()
        card.get_by_role("link", name="Open Limits and provider").click()
        assert page.locator('details[data-row="limits"]').get_attribute("open") is not None


@pytest.mark.parametrize(("language", "width"), SIZES)
def test_the_card_switches_the_mode_and_its_limits(runtime, open_page, language, width):
    enable(runtime)
    prefs.save(runtime.settings.data_dir, {"language": language})
    saved = {"en": "Saved.", "nl": "Opgeslagen."}[language]
    with portal_server(create_portal_app(runtime)) as base:
        page = open_page(width)
        page.goto(f"{base}/#/coach/settings")
        card = page.locator("[data-full-ai]")
        status = card.locator("[data-full-ai-status]")
        switch = card.get_by_role("switch")
        switch.wait_for()
        assert not switch.is_checked()  # off by default
        switch.check()
        status.get_by_text(saved, exact=True).wait_for()
        assert runner_settings.load(runtime).full_ai["active"]
        assert switch.evaluate("(el) => el === document.activeElement")
        more = card.locator("[data-full-ai-more]")
        assert more.get_attribute("open") is None
        more.locator("summary").click()
        assert card.locator('[name="full_ai_level"][value="plan"]').is_checked()
        card.locator('[name="full_ai_level"][value="days"]').check()
        status.get_by_text(saved, exact=True).wait_for()
        assert more.get_attribute("open") is not None  # stays as he left it
        card.locator('[name="full_ai_messages"]').select_option("4")
        page.wait_for_function(
            "() => document.activeElement?.name === 'full_ai_messages'"
            " && document.querySelector('[data-full-ai-status]').textContent"
        )
        found = runner_settings.load(runtime).full_ai
        assert (found["level"], found["messages_per_day"]) == ("days", 4)
        fits(page, width)


@pytest.mark.parametrize(("language", "width"), SIZES)
def test_the_chat_icon_and_the_list_with_undo(rt, eased, open_page, language, width):
    prefs.save(rt.settings.data_dir, {"language": language})
    name = {"en": "Full AI mode is on", "nl": "Volledige AI-modus staat aan"}[language]
    undone = {"en": "Undone.", "nl": "Ongedaan gemaakt."}[language]
    with portal_server(create_portal_app(rt)) as base:
        page = open_page(width)
        page.goto(f"{base}/#/coach")
        section = page.locator("[data-full-ai-section]")
        item = section.locator(f'[data-full-ai-change="change:{eased}"]')
        item.wait_for()
        fits(page, width)
        item.locator("[data-full-ai-undo]").click()
        section.locator("[data-full-ai-note]").get_by_text(undone, exact=True).wait_for()
        assert item.locator("button").count() == 0

        page.locator("header .chat-open").click()
        mark = page.locator(".chat-dialog").get_by_role("link", name=name, exact=True)
        mark.wait_for()
        box = mark.bounding_box()
        assert box["width"] >= 24 and box["height"] >= 24
        fits(page, width)
        mark.click()
        page.locator("[data-full-ai]").get_by_role("switch").wait_for()
        assert not page.locator(".chat-dialog").is_visible()


def test_the_section_stays_out_of_sight_without_the_mode(rt, open_page):
    save(rt, on=False)
    with portal_server(create_portal_app(rt)) as base:
        page = open_page(375)
        with page.expect_response("**/coach/full-ai/changes"):
            page.goto(f"{base}/#/coach")
        page.locator("[data-coach-feed]").wait_for()
        assert page.locator("[data-full-ai-section]").is_hidden()
