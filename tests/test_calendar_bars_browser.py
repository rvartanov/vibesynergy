"""Plan against done in the month views (Plan → Calendar): the same bars as the week view, in
the compact size. The month's grid shows the picked day's week below it; the month's Overview
shows each week. Fill, tick and hatching, the total first, an accessible sentence per row (a
status icon, not colour alone), the key line, axe clean and nothing sideways at 320 and 375 px.

The data is served by the test (``page.route``): December 2026, today Thursday 10-12-2026,
all of it made up."""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_dashboard_phone import _seed

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots
TODAY = "2026-12-10"


def _days() -> list[dict]:
    first = date(2026, 11, 30)
    out = []
    for i in range(35):
        d = (first + timedelta(days=i)).isoformat()
        planned = []
        if d in ("2026-12-07", TODAY, "2026-12-13"):
            planned = [
                {
                    "session_id": f"s-{d}",
                    "title": "Long run",
                    "sport": "running",
                    "status": "done" if d < TODAY else "planned",
                    "planned_s": 3600,
                    "done": [{"id": "a1", "moving_s": 3600}] if d < TODAY else [],
                }
            ]
        out.append({"date": d, "planned": planned, "done": [], "skipped": []})
    return out


def _sport(family, goal, done, expected, state):
    return {
        "family": family,
        "goal_s": goal,
        "done_s": done,
        "expected_s": expected,
        "state": state,
        "behind_s": max(0, expected - done) if state == "behind" else 0,
    }


WEEKS = {
    "2026-12-07": {
        "has_plan": True,
        "totals": {"goal_s": 21600, "done_s": 3600, "expected_s": 7200, "state": "behind"},
        "sports": [
            _sport("run", 7200, 3600, 3600, "on_track"),
            _sport("ride", 12600, 0, 3600, "behind"),
            _sport("strength", 1800, 0, 0, "on_track"),
        ],
    },
    "2026-12-14": {
        "has_plan": True,
        "totals": {"goal_s": 18000, "done_s": 0, "expected_s": 0, "state": None},
        "sports": [_sport("run", 10800, 0, 0, None), _sport("swim", 7200, 0, 0, None)],
    },
}
NO_PLAN = {"has_plan": False, "totals": {}, "sports": []}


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
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _shot(page, name: str) -> None:
    if SHOTS:
        if page.locator("[data-release-news-close]").count():
            page.locator("[data-release-news-close]").first.click()
        page.screenshot(path=f"{SHOTS}/{name}.png", full_page=True)


def _rows(page, scope: str) -> None:
    rows = page.locator(f"{scope} .wv-sports .wv-sport")
    assert rows.count() >= 4
    assert rows.first.get_attribute("aria-label").startswith("Total:")
    assert rows.first.locator(".wv-sigma").count() == 1
    for i in range(rows.count()):
        row = rows.nth(i)
        assert row.get_attribute("role") == "img" and row.get_attribute("aria-label")
        assert row.locator(".wv-track .wv-fill").count() == 1
        assert row.locator(".wv-track .wv-tick").count() == 1
    behind = page.locator(f"{scope} .wv-sport[data-state=behind]")
    assert behind.count() >= 1
    assert behind.first.locator(".cal-ic").count() == 1  # an icon with a name, not colour alone
    assert "behind schedule" in behind.first.get_attribute("aria-label")
    hatched = page.evaluate(
        "(s) => getComputedStyle(document.querySelector("
        "`${s} .wv-sport[data-state=behind] .wv-fill`)).backgroundImage",
        scope,
    )
    assert "repeating-linear-gradient" in hatched
    assert page.locator(f"{scope} .wv-sports.is-compact").count() >= 1


@pytest.mark.parametrize("width", [375, 320, 1280])
def test_the_month_grid_shows_the_week_as_bars(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        _serve(page)
        page.goto(f"{base}/#/schedule?view=month&date={TODAY}")
        # The bars wait in a closed row at the bottom of the week's card (13-12-2026), which
        # says the hours; it stays open from week to week.
        fold = page.locator("#view [data-sched-bars-fold]:not([hidden])")
        fold.wait_for(timeout=20000)
        assert fold.get_attribute("open") is None
        assert "1.0 / 6.0 h" in fold.locator("> summary").inner_text()
        assert page.locator("#view .sched-summary .wv-sport").first.is_hidden()
        fold.locator("> summary").click()
        page.locator("#view .sched-summary .wv-sport").first.wait_for(timeout=5000)
        _rows(page, "#view .sched-summary")
        assert page.locator("#view .sched-summary .wv-key").count() == 1
        assert page.locator("#view .sched-summary a[href='#/planning/progress']").count() == 1
        assert page.locator("#view .sched-summary .sched-sports").count() == 0
        # A week without a plan keeps the time done and has no bars.
        page.locator('.sched-cell[data-day="2026-12-21"]').click()
        page.locator("#view .sched-summary [data-sched-time]").wait_for(timeout=5000)
        assert page.locator("#view .sched-summary .wv-sport").count() == 0
        assert page.locator("#view [data-sched-bars-fold]").is_hidden()
        page.locator('.sched-cell[data-day="2026-12-16"]').click()
        page.locator("#view .sched-summary .wv-sport").first.wait_for(timeout=5000)
        assert page.locator("#view .sched-summary [data-sched-time]").count() == 0
        page.locator('.sched-cell[data-day="2026-12-10"]').click()
        page.locator("#view .sched-summary .wv-sport[data-state=behind]").first.wait_for()
        _clean(page, width)
        _shot(page, f"month-grid-{width}")
        browser.close()


@pytest.mark.parametrize("width", [375, 320, 1280])
def test_the_month_overview_shows_every_week_as_bars(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        _serve(page)
        page.goto(f"{base}/#/schedule?view=month&list=1&date={TODAY}")
        # The bars are at the bottom of the week's closed bar: open the week to see them.
        week = page.locator('#view details.sched-week-text[data-week="2026-12-07"]')
        week.wait_for(timeout=20000)
        assert week.locator(".wv-sport").first.is_hidden()
        week.locator("> summary").click()
        week.locator(".wv-sport").first.wait_for(timeout=5000)
        _rows(page, '#view details.sched-week-text[data-week="2026-12-07"]')
        last = week.evaluate("(d) => d.lastElementChild.classList.contains('sched-week-bars')")
        assert last, "the bars close the week's bar"
        assert week.locator(".wv-key").count() == 1
        assert page.locator("#view .sched-day-key").count() == 0
        # The controls stay in view while the days scroll.
        page.mouse.wheel(0, 2500)
        page.wait_for_timeout(200)
        sticky = page.locator("#view [data-sched-sticky]").bounding_box()
        header = page.locator("header.top, .top").first.bounding_box()
        assert sticky and header and abs(sticky["y"] - header["height"]) <= 2, (sticky, header)
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/month-overview-scrolled-{width}.png")
        page.mouse.wheel(0, -5000)
        page.wait_for_timeout(200)
        labels = page.locator("#view .sched-list-week .wv-sports").evaluate_all(
            "els => els.map((e) => e.getAttribute('aria-label'))"
        )
        assert len(set(labels)) == len(labels) >= 2
        _clean(page, width)
        _shot(page, f"month-overview-{width}")
        browser.close()
