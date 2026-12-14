"""Plan → Progress (13-12-2026): plan against done as a card per week (this week and the
three before it, the calendar's bars with the conclusion and a link to the week), then the
chart per week. The former address (#/zones/plan, Training → Form → Plan against done) leads
here. Phone and wide screen, axe clean, nothing sideways. The data is served by the test (the
same made-up December 2026 as the calendar's bars: today Thursday 10-12-2026)."""

from __future__ import annotations

import os

import pytest
from browser_helpers import axe_script, portal_server, require_browser
from test_calendar_bars_browser import _clean, _serve
from test_dashboard_phone import _seed

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news

pytestmark = pytest.mark.integration
SHOTS = os.environ.get("VS_SHOTS")


@pytest.mark.parametrize("width", [375, 1280])
def test_progress_is_a_plan_tab_with_a_card_per_week(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)  # the release card is seen
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        _serve(page)
        page.goto(f"{base}/#/zones/plan")
        page.wait_for_function("() => location.hash === '#/planning/progress'")
        page.get_by_role("heading", level=1, name="Progress").wait_for(timeout=20000)
        current = page.locator("nav.home-tabs .home-tabs-row a[aria-current]")
        assert current.inner_text() == "Progress"
        assert page.locator("[data-progress-week]").count() == 4
        this_week = page.locator('[data-progress-week="2026-12-07"]')
        this_week.locator(".wv-sport").first.wait_for(timeout=20000)
        assert this_week.locator(".wv-sport[data-state=behind]").count() >= 1
        assert "behind" in this_week.locator(".wv-conclusion").inner_text().lower()
        link = this_week.get_by_role("link", name="Open the week in the calendar")
        assert link.get_attribute("href") == "#/schedule?view=week&date=2026-12-07"
        assert this_week.locator(".wv-key").count() == 1
        last_week = page.locator('[data-progress-week="2026-11-30"]')
        last_week.get_by_text("No plan for this week.").wait_for()
        page.get_by_role("heading", level=2, name="Per week").wait_for()
        page.get_by_role("heading", name="Nothing to compare yet").wait_for()
        _clean(page, width)
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/progress-{width}.png", full_page=True)
        browser.close()
