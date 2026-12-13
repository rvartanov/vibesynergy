"""Plan against done counts time or distance (#518): the Time / Distance chips in the key line
of the bars, at 375 px, axe clean. Default distance when the plan sets one, the choice kept on
the device and applied to every bar view, a sport without distance stays in time and is marked.

The data is served by the test (``page.route``): December 2026, today Thursday 10-12-2026, all of
it made up."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_calendar_bars_browser import NO_PLAN, TODAY, _days, _sport
from test_dashboard_phone import _seed

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration


def _run() -> dict:
    return {
        **_sport("run", 7200, 3600, 3600, "on_track"),
        "goal_distance_m": 40000,
        "done_distance_m": 12000,
        "expected_distance_m": 20000,
        "distance_state": "behind",
        "behind_m": 8000,
    }


WEEKS = {
    "2026-12-07": {
        "has_plan": True,
        "totals": {
            **{"goal_s": 12600, "done_s": 3600, "expected_s": 7200, "state": "behind"},
            "goal_distance_m": 40000,
            "done_distance_m": 12000,
            "expected_distance_m": 20000,
            "distance_state": "behind",
            "behind_m": 8000,
        },
        "sports": [_run(), _sport("strength", 1800, 0, 0, "on_track")],
    },
    "2026-12-14": {
        "has_plan": True,
        "totals": {"goal_s": 3600, "done_s": 0, "expected_s": 0, "state": None},
        "sports": [_sport("strength", 3600, 0, 0, None)],
    },
}


def _serve(page) -> None:
    schedule = {
        "today": TODAY,
        "editable": True,
        "weeks": [],
        "week_planned": {},
        "week_goal_s": {},
        "week_summary": {},
        "races": [],
        "events": [],
        "days": _days(),
    }

    def handle(route) -> None:
        url = urlparse(route.request.url)
        path = url.path
        if path.endswith("/api/meta"):
            reply = route.fetch().json()
            reply["data"]["today"] = TODAY
            route.fulfill(json=reply)
        elif path.endswith("/api/schedule/progress"):
            week = parse_qs(url.query).get("week", [""])[0]
            route.fulfill(json={"data": WEEKS.get(week, NO_PLAN), "meta": {}})
        elif path.endswith("/api/schedule"):
            route.fulfill(json={"data": schedule, "meta": {}})
        elif path.endswith("/api/planning"):
            route.fulfill(json={"data": {"plan": {"weeks": []}, "horizon": {}}, "meta": {}})
        elif path.endswith("/api/weather"):
            route.fulfill(json={"data": {"days": []}, "meta": {}})
        else:
            route.continue_()

    page.route("**/api/**", handle)


def _clean(page, width: int) -> None:
    layout_settled(page, width)
    page.wait_for_timeout(500)  # the chip colour transition has finished
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _in_distance(page, scope: str) -> None:
    assert page.locator(f"{scope} .wv-sports").first.get_attribute("data-bars-mode") == "distance"
    total = page.locator(f"{scope} .wv-sport.is-total")
    assert "km" in total.inner_text() and "km" in total.get_attribute("aria-label")
    run = page.locator(f"{scope} .wv-sport[data-sport=run]")
    assert run.get_attribute("data-state") == "behind"  # the hatching follows the distance
    assert run.locator(".wv-fill").get_attribute("style") == "width:30.0%"
    assert run.locator(".wv-tick").get_attribute("style") == "left:50.0%"
    assert run.locator(".cal-ic").count() == 1
    strength = page.locator(f"{scope} .wv-sport[data-sport=strength]")
    assert strength.get_attribute("data-unit") == "time"
    assert strength.locator(".wv-timemark").count() == 1
    assert "shown in time" in strength.get_attribute("aria-label")
    assert " h" in strength.inner_text()


def _in_time(page, scope: str) -> None:
    assert page.locator(f"{scope} .wv-sports").first.get_attribute("data-bars-mode") == "time"
    assert page.locator(f"{scope} .wv-timemark").count() == 0
    assert "km" not in page.locator(f"{scope} .wv-sport.is-total").inner_text()
    units = page.locator(f"{scope} .wv-sport").evaluate_all("els => els.map((e) => e.dataset.unit)")
    assert set(units) == {"time"}


def test_month_grid_switches_between_time_and_distance(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    width = 375
    scope = "#view .sched-summary"
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        _serve(page)
        page.goto(f"{base}/#/schedule?view=month&date={TODAY}")
        page.locator("#view [data-sched-bars-fold]:not([hidden]) > summary").click()
        page.locator(f"{scope} .wv-sport").first.wait_for(timeout=20000)
        chips = page.locator(f"{scope} [data-chips=bars-unit]")
        assert chips.get_by_role("button", name="Distance").get_attribute("aria-pressed") == "true"
        _in_distance(page, scope)
        _clean(page, width)
        # Time: the same rows in hours; the choice is kept on the device.
        chips.get_by_role("button", name="Time").click()
        _in_time(page, scope)
        assert page.evaluate("localStorage.getItem('vibesynergy-bars-unit')") == "time"
        assert (
            page.locator(f"{scope} .wv-sport[data-sport=run]").get_attribute("data-state")
            == "on_track"
        )
        _clean(page, width)
        page.reload()
        # The portal keeps which rows were open across a reload: the bars are open again.
        page.wait_for_function(
            "() => document.querySelector('#view [data-sched-bars-fold]')?.open === true"
        )
        page.locator(f"{scope} .wv-sport").first.wait_for(timeout=20000)
        _in_time(page, scope)
        chips.get_by_role("button", name="Distance").click()
        _in_distance(page, scope)
        assert page.evaluate("localStorage.getItem('vibesynergy-bars-unit')") == "distance"
        # A week without any distance greys the chip with its reason and counts time.
        page.locator('.sched-cell[data-day="2026-12-16"]').click()
        page.locator(f"{scope} .wv-sport[data-sport=strength]").first.wait_for(timeout=5000)
        _in_time(page, scope)
        grey = page.locator(f"{scope} [data-chips=bars-unit] [data-chip-value=distance]")
        assert grey.get_attribute("aria-disabled") == "true"
        grey.click(force=True)
        assert "no distance" in page.locator(f"{scope} .wv-unit-why").inner_text()
        _clean(page, width)
        browser.close()


def test_month_overview_follows_the_same_choice(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    width = 375
    scope = "#view .sched-list-week"
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        _serve(page)
        page.goto(f"{base}/#/schedule?view=month&list=1&date={TODAY}")
        page.locator('#view details.sched-week-text[data-week="2026-12-07"] > summary').click()
        page.locator(f"{scope} .wv-sport").first.wait_for(timeout=20000)
        opened = page.locator('#view details.sched-week-text[data-week="2026-12-07"]')
        assert opened.locator("[data-chips=bars-unit]").count() == 1
        first = page.locator(f"{scope} .wv-sports").first
        assert first.get_attribute("data-bars-mode") == "distance"
        # The week without a distance stays in time under the same choice.
        assert page.locator(f"{scope} .wv-sports").nth(1).get_attribute("data-bars-mode") == "time"
        opened.get_by_role("button", name="Time").click()
        assert page.locator(f"{scope} .wv-sports[data-bars-mode=distance]").count() == 0
        assert page.evaluate("localStorage.getItem('vibesynergy-bars-unit')") == "time"
        _clean(page, width)
        browser.close()
