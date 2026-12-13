"""The phone's bottom bar stays at the bottom edge (#247). On a phone a page that is even a few
pixels wider than the screen widens the layout viewport: the browser lets the page scroll
sideways or zooms out, and the fixed bar (bottom: 0 of that wider, taller viewport) no longer
sits on the screen's bottom edge but floats or drops below it. So every page, with a
complaint opened and a long metric name in the picker, must fit 375 px exactly, and the bar's
bottom must be the screen's bottom. A throwaway portal with synthetic data, in Chrome's
phone emulation (is_mobile: a wider page widens the layout viewport, as on a real phone)."""

from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import portal_server, require_browser

from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity, DailyMetric
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal

pytestmark = pytest.mark.integration

PHONE = {"width": 375, "height": 812}
ROUTES = (
    "dashboard",
    "schedule",
    "schedule?view=week",
    "schedule?view=month&list=1",
    "schedule?view=week&list=1",
    "planning/events",
    "planning/builder",
    "planning/builder/settings",
    "activities",
    "zones/form",
    "zones/bests",
    "planning/progress",
    "zones",
    "gear",
    "recovery",
    "sleep",
    "body",
    "injuries",
    "diary",
    "coach",
    "coach/memory",
    "coach/prompts",
    "kb/methods",
    "kb/rules",
    "kb/changes",
    "coach/log",
    "metrics",
    "correlations",
    "sql",
    "settings",
)

# How far the page reaches past the screen, and where the bar sits, after scrolling down.
MEASURE = """() => {
  const de = document.documentElement;
  scrollTo(0, de.scrollHeight);
  const bar = document.querySelector('nav.homes').getBoundingClientRect();
  return {sideways: de.scrollWidth - de.clientWidth, layoutWidth: innerWidth,
          barBottom: Math.round(bar.bottom), screenBottom: Math.round(visualViewport.height)};
}"""


def _seed(rt) -> None:
    today = today_in(rt.settings.timezone)
    records: list = []
    for age in range(0, 21):
        day = today - timedelta(days=age)
        records.append(DailyMetric(day, "hrv.night_avg", 55, "ms"))
        records.append(DailyMetric(day, "hr.resting", 50 + age % 3, "bpm"))
    for age in range(0, 20, 3):
        day = today - timedelta(days=age)
        records.append(
            Activity(
                f"synthetic-phone-run-{age}",
                datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
                day,
                "running",
                moving_s=2400,
                distance_m=6000,
                name=f"Synthetic easy run {age}",
            )
        )
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="phone",
        payload=b"p",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    for days_ago in (6, 3):
        journal.log_injury(
            rt.engine,
            today=today - timedelta(days=days_ago),
            body_part="calf",
            side="left",
            kind="niggle",
            pain=3,
            when=today - timedelta(days=6),
        )


def _at_bottom(page, where: str) -> None:
    m = page.evaluate(MEASURE)
    assert m["sideways"] <= 0 and m["layoutWidth"] == PHONE["width"], (where, m)
    assert m["barBottom"] == m["screenBottom"] == PHONE["height"], (where, m)


def test_the_bottom_bar_stays_at_the_bottom(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        for route in ROUTES:
            page.goto(f"{base}/#/{route}")
            page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
            page.wait_for_load_state("networkidle")
            _at_bottom(page, route)

            if route == "planning/builder/settings":
                # Opening each section by hand scrolls it into view; the bar stays put.
                sections = page.locator("details.builder-section > summary")
                for i in range(sections.count()):
                    sections.nth(i).scroll_into_view_if_needed()
                    sections.nth(i).tap()
                    page.wait_for_timeout(300)
                    _at_bottom(page, f"builder, section {i + 1} open")
            if route == "injuries":
                # An open complaint (chart, pain form, notes form) fits the screen too.
                page.evaluate("() => scrollTo(0, 0)")
                page.locator(".complaint-row > summary").first.tap()
                page.locator("[data-complaint-row][open] [data-complaint-chart] svg").wait_for(
                    timeout=20000
                )
                _at_bottom(page, "injuries, a complaint open")
            if route == "metrics":
                # A metric name longer than the screen is wide stays inside the picker.
                page.evaluate(
                    """() => document.querySelector('.explorer .picked select').add(
                         new Option('Synthetic metric with a name far too long for any phone'))"""
                )
                _at_bottom(page, "metrics, a long metric name")
        assert not errors, errors
        browser.close()


def test_the_bottom_bar_is_outside_the_sticky_header_and_follows_a_scroll(runtime) -> None:
    """A fixed bar inside the sticky header scrolls along with it in some mobile browsers
    (#509): on a phone the nav sits outside the header and stays on the bottom edge while a
    long page scrolls; on a wide screen it is back in the header."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    in_header = "() => !!document.querySelector('header.top nav.homes')"
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        page = context.new_page()
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        page.wait_for_load_state("networkidle")
        assert not page.evaluate(in_header)
        assert page.locator("nav.homes").get_attribute("aria-label")
        page.evaluate(
            """() => { const s = document.createElement('div');
                       s.style.height = '4000px'; s.id = 'tall';
                       document.querySelector('#view').append(s); }"""
        )
        last = page.evaluate("() => document.documentElement.scrollHeight")
        assert last > 3 * PHONE["height"]
        for y in (0, 300, 1500, last):
            page.evaluate(f"() => scrollTo(0, {y})")
            page.wait_for_timeout(100)
            box = page.evaluate(
                """() => { const r = document.querySelector('nav.homes').getBoundingClientRect();
                           return {bottom: Math.round(r.bottom), y: scrollY,
                                   screen: Math.round(visualViewport.height)}; }"""
            )
            assert box["bottom"] == box["screen"] == PHONE["height"], (y, box)
        # The last content is never covered by the bar.
        page.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
        content_bottom = page.evaluate(
            "() => document.querySelector('footer.foot').getBoundingClientRect().bottom"
        )
        bar_top = page.evaluate(
            "() => document.querySelector('nav.homes').getBoundingClientRect().top"
        )
        assert content_bottom <= bar_top + 1, (content_bottom, bar_top)
        # Wider than a phone, the nav goes back into the header; narrow again, out of it.
        page.set_viewport_size({"width": 900, "height": 800})
        page.wait_for_function(
            "() => !!document.querySelector('header.top nav.homes')", timeout=5000
        )
        page.set_viewport_size(PHONE)
        page.wait_for_function(
            "() => !document.querySelector('header.top nav.homes')", timeout=5000
        )
        browser.close()
