"""The closed row Best efforts on an activity's page, at phone width (#125, synthetic)."""

from __future__ import annotations

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_activity_efforts import _run

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration
ROW = "[data-activity-efforts]"


@pytest.fixture
def phone(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    speed = 1000 / 290
    _run(
        runtime,
        "run-1",
        "running",
        dist=[speed * (i + 1) for i in range(1600)],
        power=[210.0 + (i % 50) for i in range(1600)],
    )
    slower = 1000 / 320
    _run(
        runtime,
        "run-0",
        "running",
        days_ago=20,
        dist=[slower * (i + 1) for i in range(1000)],
        power=[400.0] * 1000,
    )
    _run(runtime, "strength-1", "strength_training", hr=[100.0] * 600)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        try:
            yield page, base
        finally:
            browser.close()


def _open(page, base, key):
    with page.expect_response(lambda r: "/api/activity-efforts" in r.url):
        page.goto(f"{base}/#/activity/files:{key}")
    page.wait_for_function(
        "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
    )


def test_a_run_opens_its_best_efforts(phone):
    page, base = phone
    _open(page, base, "run-1")
    row = page.locator(ROW)
    row.wait_for(state="visible")
    assert row.get_attribute("open") is None
    # The comparison follows; the row that is open or has the focus keeps it.
    page.locator(f"{ROW} .effort-best").first.wait_for(state="attached")
    assert "nieuwe besten" in row.locator("summary").inner_text()
    row.locator("summary").press("Enter")
    assert row.get_by_role("rowheader", name="5 km").is_visible()
    assert "4:50" in row.get_by_role("row").filter(has_text="1 km").first.inner_text()
    assert row.get_by_role("rowheader", name="20 min").is_visible()
    km = row.get_by_role("row").filter(has_text="1 km").first
    assert "5:20" in km.inner_text() and km.get_by_role("img", name="Nieuwe beste").count() == 1
    five = row.get_by_role("row").filter(has_text="5 km").first
    assert "—" in five.inner_text() and five.get_by_role("img").count() == 0
    power = row.get_by_role("row").filter(has_text="5 min").first
    assert "400 W" in power.inner_text() and power.get_by_role("img").count() == 0
    layout_settled(page, 375)
    assert run_axe(page) == []


def test_an_activity_without_them_has_no_row(phone):
    page, base = phone
    _open(page, base, "strength-1")
    assert not page.locator(ROW).is_visible()
