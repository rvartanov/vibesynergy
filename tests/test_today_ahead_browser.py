"""Today, Coach and Health after the de-duplication (#463), at 390x844.

Today has one Ahead tile (the former This week and Coming up) and no "The day in numbers" tile;
the former section names still open Ahead. The day's numbers of today are a closed row on
Health → Recovery & sleep, loaded when it opens. Coach → Messages does not repeat today's
advice card. Made-up data (the phone dashboard's)."""

from __future__ import annotations

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_dashboard_phone import PHONE, _seed

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news

pytestmark = pytest.mark.integration


def _rendered(page, route: str) -> None:
    page.wait_for_function(
        "(route) => document.querySelector('#view').dataset.renderedRoute === route", arg=route
    )


def test_today_has_one_ahead_tile_and_the_day_is_under_health(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        page.goto(f"{base}/#/dashboard")
        page.locator("details[data-tile='ahead']").wait_for(timeout=20000)
        tiles = page.eval_on_selector_all(
            "details[data-tile]", "els => els.map((el) => el.dataset.tile)"
        )
        assert "ahead" in tiles
        assert not {"week", "upcoming", "day"} & set(tiles), tiles
        page.wait_for_function(
            "() => document.querySelector(\"[data-block='ahead'] [data-tile-line]\")"
            ".textContent.includes('Long run')",
            timeout=20000,
        )
        # The former section names open Ahead.
        for name in ("week", "upcoming", "calendar"):
            page.goto(f"{base}/#/dashboard?section={name}")
            page.wait_for_function(
                "() => document.querySelector(\"details[data-tile='ahead']\")?.open"
            )
        layout_settled(page, 390)
        violations = run_axe(page)
        assert not violations, violations

        # Today's numbers: a closed row on Health, loaded when it opens.
        page.goto(f"{base}/#/recovery")
        _rendered(page, "#/recovery")
        row = page.locator("details[data-health-row='day']")
        assert row.get_attribute("open") is None
        assert page.locator("[data-day-numbers] .tile, [data-day-numbers] .grid").count() == 0
        row.locator("> summary").click()
        page.locator("[data-day-numbers] .grid.tiles").wait_for(timeout=20000)
        assert page.locator("[data-day-numbers] .grid.tiles > *").count() >= 1
        layout_settled(page, 390)
        violations = run_axe(page)
        assert not violations, violations
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1

        # Coach → Messages does not repeat today's advice.
        page.goto(f"{base}/#/coach")
        _rendered(page, "#/coach")
        page.locator("#view h1").first.wait_for(timeout=20000)
        assert page.locator("[data-advice-state]").count() == 0
        assert page.locator("#coach-advice-title:visible").count() == 0
        assert not errors, errors
        browser.close()
