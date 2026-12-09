"""A day in the future (#8) opens the calendar's Day view (#466, choice 4a): Today's page for
a coming day sends you there, and the next day leads further into the future. Keyboard and
axe. A throwaway portal."""

import json
import urllib.request
from datetime import date, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration


def _wait_url(page, ending: str) -> None:
    for _ in range(80):
        if page.url.endswith(ending):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"{page.url} does not end with {ending}")


def test_a_future_day_opens_the_day_view(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        with urllib.request.urlopen(f"{base}/api/meta") as reply:
            today = json.loads(reply.read())["data"]["today"]
        coming = (date.fromisoformat(today) + timedelta(days=5)).isoformat()
        page.goto(f"{base}/#/dashboard/{coming}")
        _wait_url(page, f"#/schedule?view=day&date={coming}")
        page.locator(f'[data-day-view][data-date="{coming}"]').wait_for(timeout=20000)
        # A coming day has nothing measured and no line for now; it says what is planned.
        assert page.locator("[data-day-numbers]").count() == 0
        assert page.locator("[data-dv-now]").count() == 0
        assert page.locator(".dv-sentence").inner_text()
        # The next day is a link here too, and leads further into the future.
        page.locator("[data-sched-next]").focus()
        page.keyboard.press("Enter")
        later = (date.fromisoformat(coming) + timedelta(days=1)).isoformat()
        _wait_url(page, f"date={later}")
        page.locator(f'[data-day-view][data-date="{later}"]').wait_for()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        # Today itself stays the start page.
        page.goto(f"{base}/#/dashboard/{today}")
        page.locator("#view h1").first.wait_for(timeout=20000)
        page.wait_for_timeout(500)
        assert "/schedule" not in page.url
        assert not errors, errors
        browser.close()
