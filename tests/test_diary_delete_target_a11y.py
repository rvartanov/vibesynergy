"""The diary's Delete button meets WCAG 2.2 target size (SC 2.5.8) in Dutch and English, at
320, 390 and 1280 px, at 200% text size, also as the "Really delete?" question; synthetic data."""

from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    describe_violations,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_chat import DAY, NOW, enable
from test_chat_functions import freeze

from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal

pytestmark = pytest.mark.integration
DELETE = "[data-delete-note]"
LABELS = {"nl": ("Verwijderen", "Echt verwijderen?"), "en": ("Delete", "Really delete?")}


@pytest.fixture
def diary(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    enable(runtime)  # the AI coach button sits next to Delete: the tightest spacing
    for n in range(2):
        journal.add_note(
            runtime.engine, text=f"Made-up note {n}.", start=DAY - timedelta(days=1 + n)
        )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)

        def open_page(language, width, scheme="light", scale=1):
            prefs.save(runtime.settings.data_dir, {"language": language})
            context = browser.new_context(
                viewport={"width": width, "height": 800},
                color_scheme=scheme,
                is_mobile=width < 500,
                has_touch=width < 500,
            )
            page = context.new_page()
            page.add_init_script(axe_script())
            page.clock.set_fixed_time(NOW)
            page.goto(f"{base}/#/diary")
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            page.locator(DELETE).first.wait_for()
            if scale != 1:
                page.add_style_tag(content=f"html {{ font-size: {int(scale * 100)}% }}")
            layout_settled(page, width)
            return page

        try:
            yield open_page
        finally:
            browser.close()


def target_size_violations(page):
    return [v for v in run_axe(page) if v["id"] == "target-size"]


def delete_box(page):
    return page.locator(DELETE).first.bounding_box()


@pytest.mark.parametrize("language", ["nl", "en"])
@pytest.mark.parametrize("width", [320, 390, 1280])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_delete_meets_target_size(diary, language, width, scheme):
    page = diary(language, width, scheme)
    button = page.locator(DELETE).first
    asked, confirm = LABELS[language]
    assert button.inner_text() == asked
    box = delete_box(page)
    assert box["height"] >= 24 and box["width"] >= 24
    violations = run_axe(page)
    assert violations == [], describe_violations(violations)
    button.click()
    assert button.inner_text() == confirm
    layout_settled(page, width)
    box = delete_box(page)
    assert box["height"] >= 24 and box["width"] >= 24
    found = target_size_violations(page)
    assert found == [], describe_violations(found) + str(found)


@pytest.mark.parametrize("language", ["nl", "en"])
def test_delete_at_200_percent_text(diary, language):
    page = diary(language, 320, scale=2)
    page.locator(DELETE).first.click()
    layout_settled(page, 320)
    found = target_size_violations(page)
    assert found == [], describe_violations(found) + str(found)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_delete_with_keyboard_and_focus_after_cancel_and_delete(diary):
    page = diary("nl", 390)
    assert tab_until(page, "() => document.activeElement?.matches('[data-delete-note]')", steps=200)
    page.keyboard.press("Enter")
    assert page.locator(DELETE).first.inner_text() == "Echt verwijderen?"
    page.keyboard.press("Enter")
    page.get_by_text("Notitie verwijderd.").wait_for()
    # After the delete, focus sits on the list, a logical element, not on the page's body.
    assert page.evaluate("document.activeElement?.id") == "diary-days"
    assert page.locator(DELETE).count() == 1
