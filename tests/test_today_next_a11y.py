"""Today without a connected source: the check-in and the next workout of the plan come first,
the steps to get started below them; on a rest day the advice names the next workout. Axe
clean and nothing sideways at phone and desktop width. A throwaway portal, synthetic data."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest
from browser_helpers import (
    axe_at_top,
    axe_script,
    describe_violations,
    forget_open_parts,
    portal_server,
    require_browser,
)
from test_start_page_browser import _seed

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model, release_news

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots

pytestmark = pytest.mark.integration


def _plan(runtime, days: int) -> None:
    today = today_in(runtime.settings.timezone)
    plan_model.create_plan(
        runtime.engine,
        name="Example 27",
        start=today,
        end=today + timedelta(days=60),
        reason="new season",
        author="athlete",
    )
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=today + timedelta(days=days),
        name="Rustige duurloop 35'",
        sport="Run",
        description="Praattempo.\n\n- 35m Z2 HR",
        reason="test",
        author="athlete",
    )


def test_today_works_before_a_source_is_connected(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _plan(runtime, 9)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    release_news.news(runtime.engine)  # seen: no card with changes above the page
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (320, 375, 1280):
            forget_open_parts(runtime)  # an opened workout stays open on every device
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/dashboard")
            following = page.locator("[data-next-workout]")
            following.wait_for(timeout=20000)
            page.locator("[data-dash-checkin] button").first.wait_for()
            text = following.inner_text()
            assert "Vandaag rust. Volgende training:" in text
            assert "Rustige duurloop 35 min" in text and "Gevoel 3 van 10" in text
            if SHOTS:
                page.screenshot(path=f"{SHOTS}/today-{width}.png", full_page=True)
            tops = [
                page.locator(s).bounding_box()["y"]
                for s in ("[data-dash-checkin]", "[data-next-workout]", "[data-setup-guide]")
            ]
            assert tops == sorted(tops), (width, tops)
            assert not (found := axe_at_top(page)), describe_violations(found)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, width
            # An opened part is remembered on the server, and may still be from the last width.
            if following.locator("[data-next-steps]").get_attribute("open") is None:
                following.locator("summary", has_text="Bekijk").click()
            assert "je kunt hele zinnen praten" in following.inner_text()
            assert not errors, errors
            context.close()
        # All questions answered: the page goes on with today's advice.
        page = browser.new_context(viewport={"width": 375, "height": 900}).new_page()
        page.goto(f"{base}/#/dashboard")
        rows = page.locator("[data-first-days] .ql-q")
        rows.first.wait_for(timeout=20000)
        for n in range(rows.count()):
            rows.nth(n).locator("button").nth(3).click()
        page.locator("[data-tile=advice]").wait_for(timeout=20000)
        assert page.locator("[data-first-days]").count() == 0
        browser.close()


def test_a_rest_day_names_the_next_workout(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright
    from sqlalchemy import delete

    from vibesynergy.store.schema import planned_item

    _seed(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(delete(planned_item))
    _plan(runtime, 2)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    release_news.news(runtime.engine)  # seen: no card with changes above the page
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": 375, "height": 900}).new_page()
        page.goto(f"{base}/#/dashboard?section=advice")
        following = page.locator("[data-tile=advice] [data-next-workout]")
        following.wait_for(timeout=20000)
        assert "Volgende training:" in following.inner_text()
        assert "Rustige duurloop 35 min" in following.inner_text()
        browser.close()
