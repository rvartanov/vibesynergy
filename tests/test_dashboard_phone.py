"""Phone dashboard: today's advice and plan fill the first screen, the check-in follows.

The other tiles are one row each of a one-open accordion (#168): closed, a title and one live
line of key figures; opening one closes the one that was open; nothing runs sideways.

The start page leads with today's advice (docs/design/README.md, route map): the
advice-and-plan card must fit in the first screen of a 390x844 phone, and the check-in card
comes right after it, starting inside that first screen so it is in view without searching.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity, DailyMetric, PlannedItem, ZoneSet
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

RUN_NAME = "Phone easy run"
PHONE = {"width": 390, "height": 844}


def _seed(rt: Runtime) -> None:
    today = today_in(rt.settings.timezone)
    records: list = [
        ZoneSet(
            "hr",
            "running",
            today - timedelta(days=30),
            (120, 140, 155, 170, 185),
            max_value=190,
        ),
        Activity(
            "phone-run",
            datetime(today.year, today.month, today.day, 7, tzinfo=UTC),
            today,
            "running",
            moving_s=3000,
            distance_m=8000,
            avg_hr=140,
            name=RUN_NAME,
        ),
        PlannedItem(
            "plan-easy",
            today,
            "workout",
            title="Easy run",
            sport="running",
            extra={"duration": 3000, "distance": 8000, "ascent_m": 40},
        ),
        PlannedItem(
            "plan-long",
            today + timedelta(days=1),
            "workout",
            title="Long run",
            sport="running",
            extra={"duration": 5400, "distance": 16000, "ascent_m": 120},
        ),
        PlannedItem(
            "harbor",
            today + timedelta(days=40),
            "event",
            title="Harbor 10 km",
            is_race=True,
            primary=True,
        ),
    ]
    for age in range(14):
        morning = today - timedelta(days=age)
        records.append(DailyMetric(morning, "sleep.duration", 8 * 3600, "s"))
        records.append(DailyMetric(morning, "hrv.night_avg", 55, "ms"))
        records.append(DailyMetric(morning, "hr.resting", 48, "bpm"))
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="phone",
        payload=b"synthetic",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)


def _open_tiles(page) -> list[str]:
    return page.eval_on_selector_all(
        "details[data-tile][open]", "els => els.map((el) => el.dataset.tile)"
    )


def test_phone_dashboard_leads_with_today(tmp_path, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    config = tmp_path / "config.toml"
    config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n[sources.demo]\nenabled = true\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    rt = Runtime.open(load_settings())
    rt.migrate()
    try:
        _seed(rt)
        # The everyday start page: the "What changed" card of a release (#140) shows once,
        # above it, and is already seen here.
        from vibesynergy.query import release_news

        release_news.news(rt.engine)
        axe = axe_script()
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport=PHONE)
            context.add_init_script(axe)
            page = context.new_page()
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            page.locator(".dash-today").wait_for(timeout=20000)
            deadline = time.time() + 20
            while time.time() < deadline:
                text = page.locator("#view").inner_text()
                if "Loading…" not in text and "Laden…" not in text:
                    break
                time.sleep(0.1)
            else:
                pytest.fail("dashboard stayed on Loading")
            checkin = page.locator(".dash-checkin").bounding_box()
            today = page.locator(".dash-today").bounding_box()
            assert checkin is not None and today is not None
            first_screen = PHONE["height"]
            today_bottom = today["y"] + today["height"]
            assert today_bottom <= first_screen, (today, first_screen)
            # The check-in follows the advice and starts in the first screen; it may scroll.
            assert checkin["y"] >= today_bottom, (checkin, today)
            assert checkin["y"] + 48 <= first_screen, (checkin, first_screen)
            # The tab row (Today / Diary) sits above the page, as on every page.
            tabs_box = page.locator("nav.home-tabs").bounding_box()
            view_box = page.locator("#view").bounding_box()
            assert tabs_box is not None and view_box is not None
            assert tabs_box["y"] + tabs_box["height"] <= view_box["y"] + 1, (tabs_box, view_box)
            dashboard_tabs_top = tabs_box["y"]
            # The tiles in the athlete's order (#247): advice, check-in, recovery, form,
            # the week and what is coming up; complaints only with open complaints.
            tops = page.evaluate(
                """() => ['.dash-today', '.dash-checkin', '.dash-recovery', '.dash-week',
                    '.dash-upcoming-card'].map(
                    (sel) => document.querySelector(sel)?.getBoundingClientRect().top ?? null)"""
            )
            assert None not in tops and tops == sorted(tops), tops
            # Only today's advice is open. Every other tile is closed to a title and one
            # line, the line on one row (cut, never wrapped or running sideways).
            assert _open_tiles(page) == ["advice"]
            lines = page.evaluate(
                """() => [...document.querySelectorAll('details[data-tile]:not([open])')].map(
                    (d) => {
                        const line = d.querySelector('[data-tile-line]');
                        const box = line.getBoundingClientRect();
                        const tall = parseFloat(getComputedStyle(line).lineHeight) * 1.5;
                        return [d.dataset.tile, line.textContent.trim(), box.height <= tall,
                            box.right <= window.innerWidth];
                    })"""
            )
            assert {tile for tile, *_ in lines} >= {"recovery", "form", "week", "upcoming"}
            for tile, text, one_row, inside in lines:
                assert text and one_row and inside, (tile, text, one_row, inside)
            # Coming up's line comes in when it has loaded: the next day with a plan.
            upcoming = page.locator("[data-block='upcoming'] [data-tile-line]")
            deadline = time.time() + 20
            while "Long run" not in upcoming.inner_text() and time.time() < deadline:
                time.sleep(0.1)
            assert "Long run" in upcoming.inner_text()
            assert not page.locator("[data-block='upcoming'] .dash-upcoming").is_visible()
            # The Form tile (#230): closed, form and its zone; open, fitness, fatigue and form
            # with the six-week chart.
            form = page.locator("[data-block='form']")
            assert form.count() == 1
            assert form.locator("[data-tile-line]").inner_text().startswith("Form")
            assert not form.locator(".dash-form-numbers").is_visible()
            assert not form.locator("[data-form-chart-host]").is_visible()
            # One "Updated · Refresh" in the header (#266), no second one on the page or
            # at the bottom.
            assert page.locator("[data-dashboard-refresh]").count() == 0
            assert page.locator("[data-page-refresh-now]").count() == 1
            assert "updated" not in page.locator("#foot").inner_text().lower()
            width = page.evaluate("() => document.documentElement.scrollWidth")
            assert width <= PHONE["width"], width
            today_text = page.locator(".dash-today").inner_text()
            assert "Easy run" in today_text
            assert RUN_NAME in today_text
            violations = run_axe(page)
            assert not violations, violations
            page.keyboard.press("Tab")
            assert "skip-main" in (page.locator(":focus").get_attribute("class") or "")
            found = False
            seen: list[str] = []
            for _ in range(80):
                page.keyboard.press("Tab")
                # Read the focused element directly: the native date picker in the header
                # takes several Tab stops, and a `:focus` locator stalls on its inner button.
                text = page.evaluate("() => document.activeElement?.innerText || ''")
                seen.append(text.replace("\n", " ")[:60])
                if RUN_NAME in text:
                    found = True
                    break
            assert found, seen
            page.click("details[data-tile='form'] > summary")
            form.locator(".dash-form-chart svg").first.wait_for(timeout=20000)
            assert form.locator(".dash-form-numbers").is_visible()
            # One open at a time: the advice closed to its line, still on the first screen.
            assert _open_tiles(page) == ["form"]
            advice_line = page.locator("[data-block='advice'] [data-tile-line]")
            assert advice_line.is_visible()
            # Opening scrolls the opened tile's title into view at once.
            title = page.locator("#dash-form-title").bounding_box()
            assert title is not None and 0 <= title["y"] <= PHONE["height"], title
            width = page.evaluate("() => document.documentElement.scrollWidth")
            assert width <= PHONE["width"], width
            violations = run_axe(page)
            assert not violations, violations
            # Keyboard: Enter on a closed tile's title opens it and closes the form tile.
            page.focus("details[data-tile='recovery'] > summary")
            page.keyboard.press("Enter")
            deadline = time.time() + 10
            while _open_tiles(page) != ["recovery"] and time.time() < deadline:
                time.sleep(0.1)
            assert _open_tiles(page) == ["recovery"]
            # A header warning gets its own row: it used to sit on top of the name.
            page.evaluate(
                """() => {
                    const box = document.createElement('div');
                    box.className = 'header-warn-notices';
                    box.innerHTML = '<span class="header-sync-chip warn"><span>Rust vandaag.'
                        + '</span><button type="button" class="btn small">&times;</button></span>';
                    document.querySelector('header.top .brand').after(box);
                }"""
            )
            brand = page.locator("header.top .brand-name").bounding_box()
            notice = page.locator(".header-warn-notices").bounding_box()
            assert brand is not None and notice is not None
            assert notice["y"] >= brand["y"] + brand["height"], (brand, notice)
            assert notice["x"] + notice["width"] <= PHONE["width"], notice
            page.screenshot(path=str(tmp_path / "phone-header-notice.png"))
            # The Diary has its tab row in the same place: above the view, same position.
            page.evaluate("() => document.querySelector('.header-warn-notices')?.remove()")
            page.goto(base + "/#/diary", wait_until="domcontentloaded")
            page.locator("nav.home-tabs a[aria-current]").wait_for(timeout=20000)
            diary_tabs = page.locator("nav.home-tabs").bounding_box()
            diary_view = page.locator("#view").bounding_box()
            assert diary_tabs is not None and diary_view is not None
            assert diary_tabs["y"] + diary_tabs["height"] <= diary_view["y"] + 1
            assert abs(diary_tabs["y"] - dashboard_tabs_top) <= 1, (diary_tabs, dashboard_tabs_top)
            browser.close()
    finally:
        rt.close()
