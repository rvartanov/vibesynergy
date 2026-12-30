"""Settings → System → Localisation (#436) in a real browser, synthetic data only.

Picking a region fills every part and saves at once; a part changed under "Custom choices"
is kept on its own and named in the closed row's summary; with the United States region the
calendar and its mini calendar start the week on Sunday and dates read mm/dd/yyyy. The
section passes axe, and nothing scrolls sideways on a phone."""

from __future__ import annotations

import json
import time

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core import localisation
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}
SECTION = "#view [data-localisation]"


def _stored(runtime):
    return prefs.load(runtime.settings.data_dir).get("localisation")


def _wait_stored(page, runtime, expected: dict) -> None:
    """The page shows a choice at once and saves it after that: wait for the save itself."""
    deadline = time.monotonic() + 15
    while _stored(runtime) != expected and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert _stored(runtime) == expected


def _wait(page, expression: str, arg=None) -> None:
    page.wait_for_function(expression, arg=arg, timeout=15000)


def test_region_fills_parts_custom_part_and_sunday_calendar(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        page.goto(f"{base}/#/settings/system")
        page.locator(f"{SECTION} [name=region]").wait_for(timeout=20000)
        assert page.locator(f"{SECTION} [name=region]").input_value() == "nl"
        # The custom parts stay folded away (the System tab's height limit on a phone).
        assert page.locator(f"{SECTION} [data-localisation-custom]").get_attribute("open") is None

        page.locator(f"{SECTION} [name=region]").select_option("us")
        _wait(
            page,
            "() => /Saved/.test(document.querySelector('[data-localisation-status]').textContent)",
        )
        for part, value in (
            ("clock", "12"),
            ("distance", "mi"),
            ("week_start", "sun"),
            ("weight", "lb"),
        ):
            assert page.locator(f"{SECTION} [name=loc_{part}]").input_value() == value, part
        assert _stored(runtime) == {"region": "us", "custom": {}}

        page.locator(f"{SECTION} [data-localisation-custom] > summary").click()
        page.locator(f"{SECTION} [name=loc_temperature]").select_option("c")
        _wait(
            page,
            "() => /Temperature/.test(document.querySelector('[data-custom-summary]').textContent)",
        )
        _wait_stored(page, runtime, {"region": "us", "custom": {"temperature": "c"}})
        assert localisation.for_settings(runtime.settings).temperature == "c"
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

        # The calendar: weeks start on Sunday, dates read month/day/year.
        page.goto(f"{base}/#/schedule?view=month&date=2026-12-09")
        head = page.locator("#view .sched-head span").first
        head.wait_for(timeout=20000)
        assert head.inner_text().strip() == "Sun"
        page.locator("#view [data-date-pick]").click()
        page.locator("#view .date-pick-head span").first.wait_for(timeout=5000)
        assert page.locator("#view .date-pick-head span").first.inner_text().strip() == "Sun"
        page.keyboard.press("Escape")

        # The week view is the training week: its title, its columns and the rows of its mini
        # calendar all start on the same Monday (#1178).
        page.goto(f"{base}/#/schedule?view=week&date=2027-01-01")
        first = page.locator("#view .wv-days [data-day]").first
        first.wait_for(timeout=20000)
        assert first.get_attribute("data-day") == "2026-12-28"
        assert "Monday 12/28/2026" in page.locator("#view .page-head .sub").inner_text()
        page.locator("#view [data-date-pick]").click()
        page.locator("#view .date-pick-head span").first.wait_for(timeout=5000)
        assert page.locator("#view .date-pick-head span").first.inner_text().strip() == "Mon"
        page.keyboard.press("Escape")

        # Picking a region again fills every part, custom ones included.
        page.goto(f"{base}/#/settings/system")
        page.locator(f"{SECTION} [name=region]").wait_for(timeout=20000)
        page.locator(f"{SECTION} [name=region]").select_option("nl")
        _wait(
            page,
            "() => /Saved/.test(document.querySelector('[data-localisation-status]').textContent)",
        )
        _wait_stored(page, runtime, {"region": "nl", "custom": {}})
        assert not errors, json.dumps(errors)
        browser.close()
