"""The Day view of the calendar (#466) in a browser: Plan → Calendar · Day. The switcher
has Day, Week and Month and remembers the last one; the day is a time line of 48 px per
hour with every timed item at its time and untimed items in a band on top; items that
overlap stand side by side. A tap on an empty hour opens the item sheet at that hour, a tap
on an item opens its sheet; the previous and next buttons move a day; a coming day's page on
Today opens here; every day of the week view leads here. Axe clean and nothing sideways at
320, 375 and 1280 px.

The day's data is served by the test (``page.route``): Thursday 10-12-2026 is today. All of
it is made up."""

from __future__ import annotations

import copy
import json
import os
from urllib.parse import urlparse

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_dashboard_phone import _seed
from test_week_view_browser import PLANNING, PROGRESS, SCHEDULE, TODAY, _day, _session

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots
HOUR = 48
FIRST = 6  # the time line starts at 06:00 unless something is earlier
SHEET = "dialog.item-sheet[open]"

DAY = copy.deepcopy(SCHEDULE)
DAY["events"] += [
    {
        "date": TODAY,
        "title": "Yoga class",
        "id": "ev-yoga",
        "kind": "other",
        "start_time": "12:30",
        "duration_min": 30,
        "runsynergy": False,
        "rs_role": None,
        "origin": "own",
    },
    {
        "date": TODAY,
        "title": "Club run",
        "id": "ev-club",
        "kind": "group_training",
        "start_time": "18:00",
        "duration_min": 60,
        "runsynergy": False,
        "rs_role": None,
        "origin": "own",
    },
    {
        "date": TODAY,
        "title": "Pilates",
        "id": "ev-pilates",
        "kind": "other",
        "start_time": "18:45",
        "duration_min": 60,
        "runsynergy": False,
        "rs_role": None,
        "origin": "own",
    },
]
for entry in DAY["days"]:
    if entry["date"] == TODAY:
        entry["done"] = [
            {
                "id": "a-swim",
                "name": "Pool swim",
                "sport": "swimming",
                "moving_s": 2700,
                "start_utc": f"{TODAY}T07:00:00+00:00",
            }
        ]
DAY["days"].append(_day("2026-12-14", planned=[_session("s9", "Easy run", "running", 2400)]))

ITEM = {
    "id": "ev-yoga",
    "name": "Yoga class",
    "date": TODAY,
    "kind": "other",
    "start_time": "12:30",
    "duration_min": 30,
}


def _serve(page) -> None:
    """Serve the made-up days, today as Thursday 10-12-2026 and the clock in UTC."""
    payloads = {
        "/api/schedule": DAY,
        "/api/schedule/progress": PROGRESS,
        "/api/planning": PLANNING,
        "/api/races/ev-yoga": ITEM,
    }

    def handle(route) -> None:
        path = urlparse(route.request.url).path
        if path.endswith("/api/meta"):
            reply = route.fetch().json()
            reply["data"]["today"] = TODAY
            route.fulfill(json=reply)
            return
        for end, data in payloads.items():
            if path.endswith(end):
                route.fulfill(json={"data": data, "meta": {"timezone": "UTC"}})
                return
        route.continue_()

    page.route("**/api/**", handle)


def _open(playwright, chrome, width: int, height: int = 800):
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_init_script(axe_script())
    page = context.new_page()
    # Midday of the made-up today: the line of the moment now widens the time line when the
    # real clock is early in the morning, which moved every item.
    page.clock.set_fixed_time(f"{TODAY}T12:00:00Z")
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return browser, page, errors


def _clean(page, width: int) -> None:
    layout_settled(page, width)
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _wait_url(page, ending: str) -> None:
    for _ in range(80):
        if page.url.endswith(ending):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"{page.url} does not end with {ending}")


def _box(page, title: str) -> dict:
    """Where an item of the time line sits, relative to the time line."""
    return page.evaluate(
        """(title) => {
          const grid = document.querySelector('.dv-grid').getBoundingClientRect();
          const item = [...document.querySelectorAll('.dv-items > .wv-item')]
            .find((el) => el.textContent.includes(title)).getBoundingClientRect();
          return { top: item.top - grid.top, height: item.height, left: item.left - grid.left,
                   width: item.width };
        }""",
        title,
    )


def _day_url(base: str, date: str = TODAY, extra: str = "") -> str:
    return f"{base}/#/schedule?view=day&date={date}{extra}"


def test_the_day_is_a_time_line_with_items_at_their_time(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve(page)
        page.goto(_day_url(base))
        view = page.locator("[data-day-view]")
        view.wait_for(timeout=20000)

        # The switcher has Day, Week and Month; Day is chosen and kept on this device.
        spans = page.locator('.sched-views[aria-label="Period"] a')
        assert spans.all_inner_texts() == ["Day", "Week", "Month"]
        assert spans.nth(0).get_attribute("aria-current") == "true"
        kept = page.evaluate("JSON.parse(localStorage.getItem('vibesynergy-calendar-view'))")
        assert kept["mode"] == "day"

        # The header: the date, buttons for the day before and after, and Today.
        assert page.locator(".sched-nav [data-date-pick]").inner_text().startswith("Thu 10-12-2026")
        assert page.locator("[data-sched-prev]").get_attribute("aria-label") == "Previous day"

        # Timed items at their time, 48 px per hour; at least 44 px high.
        swim = _box(page, "Pool swim")
        assert swim["top"] == pytest.approx((7 - FIRST) * HOUR, abs=1)
        assert swim["height"] == pytest.approx(45 * HOUR / 60, abs=1) or swim["height"] >= 44
        yoga = _box(page, "Yoga class")
        assert yoga["top"] == pytest.approx((12.5 - FIRST) * HOUR, abs=1)
        assert yoga["height"] >= 44
        assert "12:30\u201313:00" in view.locator(".wv-item", has_text="Yoga class").inner_text()
        # Two that overlap stand side by side.
        club, pilates = _box(page, "Club run"), _box(page, "Pilates")
        assert club["width"] < swim["width"] / 1.5
        assert pilates["left"] > club["left"] + club["width"] - 2
        # An untimed planned session is in the band on top, not on the time line.
        band = view.locator(".dv-allday")
        assert "Strength A" in band.inner_text() and "Tempo run" in band.inner_text()
        assert view.locator(".dv-items", has_text="Strength A").count() == 0
        # Icons, never text labels, each with its name.
        nameless = page.evaluate(
            """() => [...document.querySelectorAll('[data-day-view] .cal-ic')]
              .filter((el) => el.getAttribute('role') !== 'img' || !el.getAttribute('aria-label'))
              .length"""
        )
        assert nameless == 0
        # Today has the line of the moment now.
        assert view.locator("[data-dv-now]").count() == 1
        _clean(page, 375)
        assert not errors, errors
        browser.close()


def test_a_tap_on_an_empty_hour_or_an_item_opens_the_sheet(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve(page)
        page.goto(_day_url(base))
        page.locator("[data-day-view]").wait_for(timeout=20000)

        slot = page.locator('.dv-slot[data-item-time="14:00"]')
        assert slot.get_attribute("aria-label") == "New item at 14:00"
        slot.click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        assert sheet.locator('input[name="date"]').input_value() == TODAY
        assert sheet.locator('input[name="start_time"]').input_value() == "14:00"
        sheet.locator("[data-item-close]").first.click()
        page.locator(SHEET).wait_for(state="detached")

        page.locator(".dv-items .wv-item", has_text="Yoga class").locator("button").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        assert "Yoga class" in sheet.locator("#item-sheet-title").inner_text()
        assert not errors, errors
        browser.close()


def test_previous_next_today_and_the_overview(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 320)
        _serve(page)
        page.goto(_day_url(base))
        page.locator("[data-day-view]").wait_for(timeout=20000)

        page.locator("[data-sched-next]").click()
        _wait_url(page, "date=2026-12-11")
        page.locator('[data-day-view][data-date="2026-12-11"]').wait_for()
        # A coming day: no line for now, and its sentence says what is planned.
        assert page.locator("[data-dv-now]").count() == 0
        assert page.locator(".dv-sentence").inner_text().startswith("Planned:")
        page.locator("[data-sched-prev]").click()
        page.locator("[data-sched-prev]").wait_for()
        _wait_url(page, f"date={TODAY}")
        page.locator(f'[data-day-view][data-date="{TODAY}"]').wait_for()
        page.locator("[data-sched-prev]").click()
        _wait_url(page, "date=2026-12-09")
        page.locator('[data-day-view][data-date="2026-12-09"]').wait_for()
        # Today goes back to today.
        page.locator("[data-sched-today]").click()
        _wait_url(page, f"date={TODAY}&now=1")
        page.locator("[data-dv-now]").wait_for()

        # Overview: the day as a list, in time order; untimed first.
        page.locator('.sched-views[aria-label="Show as"] a', has_text="Overview").click()
        page.locator("[data-day-view].is-list").wait_for()
        rows = page.locator(".dv-list > .wv-item").all_inner_texts()
        assert any("Strength A" in r for r in rows[:2])
        assert next(r for r in rows if "Pool swim" in r or "Club run" in r).startswith("Pool swim")
        _clean(page, 320)
        assert not errors, errors
        browser.close()


def test_a_coming_day_and_the_week_lead_to_the_day_view(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 375)
        _serve(page)
        # The former page of a coming day, and the old /day address, open the Day view.
        page.goto(f"{base}/#/dashboard/2026-12-14")
        page.locator('[data-day-view][data-date="2026-12-14"]').wait_for(timeout=20000)
        assert page.url.endswith("#/schedule?view=day&date=2026-12-14")
        page.goto(f"{base}/#/day/2099-01-05")
        page.locator('[data-day-view][data-date="2099-01-05"]').wait_for(timeout=20000)

        # Every day of the week view has "Day" link to its Day view.
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        today = page.locator(f'.wv-day[data-day="{TODAY}"]')
        today.wait_for(timeout=20000)
        link = today.locator(".wv-day-link a")
        assert link.inner_text().startswith("Day")
        assert link.get_attribute("aria-label").startswith("Day view")
        link.click()
        page.locator(f'[data-day-view][data-date="{TODAY}"]').wait_for()
        assert not errors, errors
        browser.close()


@pytest.mark.parametrize("width", [320, 375, 1280])
def test_the_day_view_is_clean_at_every_width(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, width, 900)
        _serve(page)
        page.goto(_day_url(base))
        page.locator("[data-day-view] .dv-grid").wait_for(timeout=20000)
        _clean(page, width)
        if SHOTS and width in (375, 1280):
            if page.locator("[data-release-news-close]").count():
                page.locator("[data-release-news-close]").first.click()
            page.locator("#view").screenshot(path=f"{SHOTS}/day-{width}.png")
        assert not errors, errors
        browser.close()
