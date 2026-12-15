"""Compact or All open per screen, Refresh and Compact as icon buttons, a collapsed More (#618).

Synthetic data, a phone-sized Chrome (375 and 320 px)."""

import pytest
from browser_helpers import layout_settled, portal_server, require_browser
from test_phone_bottom_bar import _seed

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

OPEN_DAYS = "() => document.querySelectorAll('details[name], details[data-group]').length"
OPEN_NOW = "() => [...document.querySelectorAll('#view details[open]')].length"


def _ready(page) -> None:
    page.wait_for_function(
        "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash",
        timeout=20000,
    )
    layout_settled(page)


@pytest.mark.parametrize("width", [375, 320])
def test_compact_toggle_and_collapsed_more(runtime, width: int) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 812}, has_touch=True)
        page = context.new_page()
        page.goto(f"{base}/#/schedule?view=week")
        _ready(page)

        refresh = page.locator("[data-page-refresh-now]")
        compact = page.locator("[data-page-compact]")
        for button in (refresh, compact):
            assert button.is_visible()
            assert (button.get_attribute("aria-label") or "").strip()
            assert button.get_attribute("title")
            box = button.bounding_box()
            assert box["width"] >= 24 and box["height"] >= 24, box
        # Both sit on the left, before the "Data from" text.
        assert refresh.bounding_box()["x"] < width / 3
        assert compact.get_attribute("aria-pressed") == "true"

        # All open: a second part can be opened without closing the first.
        compact.click()
        assert compact.get_attribute("aria-pressed") == "false"
        days = page.locator("details[data-group]")
        assert days.count() >= 2
        for i in range(2):  # open the two first parts, whichever one was open
            if not days.nth(i).evaluate("d => d.open"):
                days.nth(i).locator(":scope > summary").click()
        assert days.nth(0).evaluate("d => d.open") and days.nth(1).evaluate("d => d.open")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")

        # Remembered per screen: it survives a reload, and another screen stays Compact.
        page.reload()
        _ready(page)
        assert page.locator("[data-page-compact]").get_attribute("aria-pressed") == "false"
        # The parts that were open come back open, both of them (All open, #340).
        days = page.locator("details[data-group]")
        assert days.nth(0).evaluate("d => d.open") and days.nth(1).evaluate("d => d.open")
        page.goto(f"{base}/#/dashboard")
        _ready(page)
        other = page.locator("[data-page-compact]")
        assert other.count() == 0 or other.get_attribute("aria-pressed") == "true"

        # Back to Compact: at most one part of the group stays open.
        page.goto(f"{base}/#/schedule?view=week")
        _ready(page)
        page.locator("[data-page-compact]").click()
        assert (
            page.locator("details[name]").evaluate_all("els => els.filter(d => d.open).length") <= 1
        )

        # The More menu: sections collapsed, one opens on its heading.
        page.locator(".more-toggle").click()
        groups = page.locator("#more-menu details.more-group")
        assert groups.count() >= 1
        assert groups.evaluate_all("els => els.filter(d => d.open).length") == 0
        groups.first.locator("summary").click()
        assert groups.first.evaluate("d => d.open")
        assert groups.first.locator("a").first.is_visible()
        browser.close()
