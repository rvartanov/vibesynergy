"""Today → Diary: a day's own numbers (HRV, resting heart rate, sleep) sit in one compact
line above that day's entries, each a link to where it is explained; synthetic data."""

from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_chat import DAY, NOW
from test_chat_functions import freeze

from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal
from vibesynergy.store.schema import daily_unified

pytestmark = pytest.mark.integration
LINE = ".diary-daynums"


@pytest.fixture
def diary_page(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    day = DAY - timedelta(days=1)
    journal.add_note(runtime.engine, text="Made-up note.", start=day)
    rows = [
        ("hrv.night_avg", 52.0, "ms"),
        ("hr.resting", 47.0, "bpm"),
        ("sleep.score", 81.0, "score"),
        ("sleep.duration", 26100.0, "s"),
    ]
    with runtime.engine.begin() as conn:
        conn.execute(
            daily_unified.insert(),
            [
                {
                    "subject_id": 1,
                    "date": day,
                    "metric": m,
                    "value": v,
                    "unit": u,
                    "source": "garmin",
                }
                for m, v, u in rows
            ],
        )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        page.day = day
        try:
            page.goto(f"{base}/#/diary")
            page.wait_for_function(
                "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash"
            )
            page.locator("[data-diary-days]").wait_for()
            yield page
        finally:
            browser.close()


def test_the_days_numbers_are_one_compact_line_with_links(diary_page):
    page = diary_page
    line = page.locator(LINE)
    assert line.count() == 1
    text = line.inner_text()
    assert "HRV 52 ms" in text and "Rusthartslag 47 bpm" in text and "Slaap 81 (7 u 15 min)" in text
    hrv = line.get_by_role("link", name="HRV 52 ms")
    href = hrv.get_attribute("href")
    assert href.startswith("#/metrics?m=hrv.night_avg&") and f"end={page.day}" in href
    assert line.get_by_role("link", name="Slaap 81").get_attribute("href") == f"#/day/{page.day}"
    # The day line comes first, above the note of that day.
    first = page.locator("[data-diary-days] .diary-history > li").first
    assert "diary-daynums" in (first.get_attribute("class") or "")
    layout_settled(page, 375)
    assert run_axe(page) == []
    assert tab_until(
        page, "() => document.activeElement?.closest('.diary-daynums') !== null", steps=200
    )
    page.keyboard.press("Enter")
    page.wait_for_function("() => location.hash.startsWith('#/metrics')")
