"""Compact or All open per screen, Refresh and Compact as icon buttons, a collapsed More (#618).

Which parts are open is kept per screen for every device (#960).

Synthetic data, a phone-sized Chrome (375 and 320 px)."""

import pytest
from browser_helpers import layout_settled, portal_server, require_browser
from test_phone_bottom_bar import _seed

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

OPEN_DAYS = "() => document.querySelectorAll('details[name], details[data-group]').length"
OPEN_NOW = "() => [...document.querySelectorAll('#view details[open]')].length"

# All open is kept on the server, with this many parts that were opened by hand.
SAVED = """async (parts) => {
  const { data } = await (await fetch("api/open-parts")).json();
  return Object.values(data).some((screen) => screen.all_open
    && Object.values(screen.parts || {}).filter(Boolean).length >= parts);
}"""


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
        by_hand = 0
        for i in range(2):  # open the two first parts, whichever one was open
            if not days.nth(i).evaluate("d => d.open"):
                by_hand += 1
                days.nth(i).locator(":scope > summary").click()
        assert days.nth(0).evaluate("d => d.open") and days.nth(1).evaluate("d => d.open")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")

        # Remembered per screen: it survives a reload, and another screen stays Compact.
        page.wait_for_function(SAVED, arg=by_hand)  # one after another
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


TILES = "() => [...document.querySelectorAll('details[data-tile][open]')].map(d => d.dataset.tile)"


def _tap(page, tile: str) -> None:
    with page.expect_response(lambda r: r.url.endswith("/api/open-parts") and r.ok):
        page.locator(f"details[data-tile='{tile}'] > summary").click()


def test_open_parts_are_the_same_on_every_device(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)

        def device(path: str, width: int = 375):
            page = browser.new_context(viewport={"width": width, "height": 812}).new_page()
            page.goto(f"{base}/#/{path}")
            _ready(page)
            return page

        phone = device("dashboard")
        assert phone.evaluate(TILES) == ["advice"]  # the page's own default
        _tap(phone, "recovery")
        assert phone.evaluate(TILES) == ["recovery"]

        # Another device, and another day on the same screen, open the same way.
        laptop = device("dashboard", 1280)
        assert laptop.evaluate(TILES) == ["recovery"]
        # A link to one tile still opens that tile.
        assert device("dashboard?section=calendar").evaluate(TILES) == ["ahead"]

        # Closed by hand stays closed, the default included.
        _tap(laptop, "recovery")
        assert laptop.evaluate(TILES) == []
        assert device("dashboard").evaluate(TILES) == []

        # Leaving the screen and coming back in the same tab.
        _tap(laptop, "ahead")
        laptop.goto(f"{base}/#/schedule?view=week")
        _ready(laptop)
        laptop.goto(f"{base}/#/dashboard")
        _ready(laptop)
        assert laptop.evaluate(TILES) == ["ahead"]

        # All open goes along too, with every part that was open.
        with laptop.expect_response(lambda r: r.url.endswith("/api/open-parts")):
            laptop.locator("[data-page-compact]").click()
        _tap(laptop, "recovery")
        other = device("dashboard")
        assert other.locator("[data-page-compact]").get_attribute("aria-pressed") == "false"
        assert sorted(other.evaluate(TILES)) == ["ahead", "recovery"]

        # A day in the week view belongs to its date: today is open again on the next visit.
        week = device("schedule?view=week")
        today = "() => [...document.querySelectorAll('.wv-day details[open]')].length"
        before = week.evaluate(today)
        week.locator(".wv-day details:not([open]) > summary").first.click()
        assert device("schedule?view=week").evaluate(today) == before
        browser.close()
