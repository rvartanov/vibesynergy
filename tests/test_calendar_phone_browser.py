"""Plan → Calendar · Week on a phone (#463): the first day is in the first screen.

At 390x844 the status is one short line, and what needs you (the watch check, a waiting group
training) and the week talk (the AI entry) stay above the days. Plan against done and the icon
key are one closed row below the days. Nothing is dropped: the row opens on the bars, the
figures of the status and the key, and a sport row still filters the days. On a wide screen the
bars stay above the days. The week is the made-up one of ``test_week_view_browser``."""

from __future__ import annotations

import os

import pytest
from browser_helpers import portal_server, require_browser
from test_dashboard_phone import _seed
from test_week_view_browser import START, TODAY, _clean, _open, _serve_week

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news

pytestmark = pytest.mark.integration

PHONE_HEIGHT = 844
BOTTOM_BAR = 64  # the fixed bottom bar of the phone


def test_first_day_is_on_the_first_screen(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)  # the release card is seen: it would fill the first screen
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 390, PHONE_HEIGHT)
        _serve_week(page)
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        view = page.locator("#view .week-view.is-stacked")
        view.wait_for(timeout=20000)
        if os.environ.get("VS_SHOTS"):
            page.screenshot(path=f"{os.environ['VS_SHOTS']}/week-phone-first.png")

        # The first day starts on the first screen. Every day is open (not folded) and plan
        # against done is a closed row above them, so the days that follow are a scroll away.
        head = view.locator(".wv-days > .wv-day .wv-day-head").first.bounding_box()
        assert head and head["y"] < PHONE_HEIGHT, head

        # The status is one line: the conclusion in a few words; the figures are in the row.
        conclusion = view.locator(".wv-conclusion")
        assert conclusion.inner_text().strip() == "Behind schedule."
        box = conclusion.bounding_box()
        line = conclusion.evaluate("(el) => parseFloat(getComputedStyle(el).lineHeight)")
        assert box and box["height"] <= line * 1.5, (box, line)

        # What needs you, the week talk and the closed row of bars stay above the days.
        order = view.evaluate(
            """(el) => {
              const top = (sel) => el.querySelector(sel)?.getBoundingClientRect().top ?? null;
              return {
                conclusion: top('.wv-conclusion'), watch: top('details.wv-watch'),
                group: top('[data-wv-group]'), days: top('.wv-days'), more: top('[data-wv-more]'),
                barsInDays: !!el.querySelector('.wv-days .wv-sports'),
              };
            }"""
        )
        assert order["watch"] is not None and order["group"] is not None, order
        assert order["conclusion"] < order["watch"] < order["more"] < order["days"], order
        assert not order["barsInDays"]
        assert view.locator(".wv-talk, [data-coach-talk-off]").count() >= 1
        assert view.locator("[data-wv-more] .wv-talk").count() == 0

        # The closed row says the week's figures; opening it shows everything that moved.
        more = view.locator("details[data-wv-more]")
        assert more.get_attribute("open") is None
        summary = more.locator(":scope > summary").inner_text()
        assert "Plan against done" in summary and "/" in summary, summary
        assert not more.locator(".wv-sports").first.is_visible()
        more.locator(":scope > summary").click()
        assert more.locator(".wv-sports").is_visible()
        assert more.locator("details.wv-legend").count() == 1
        assert more.locator('[data-chips="bars-unit"]').is_visible()
        assert "You did" in more.locator(".wv-detail-in").inner_text()

        # A sport row still filters the days, and the row stays open.
        more.locator('button.wv-sport[data-wv-filter="bike"]').click()
        view.locator(".wv-filter").wait_for()
        assert page.locator("details[data-wv-more]").get_attribute("open") is not None
        sports = view.locator(".wv-item").evaluate_all("(els) => els.map((e) => e.dataset.sport)")
        assert sports and set(sports) == {"bike"}, sports

        _clean(page, 390)
        assert not errors, errors
        browser.close()


def test_a_wide_screen_puts_the_bars_on_top_closed(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)  # the release card is seen: it would fill the first screen
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 1280, 900)
        _serve_week(page)
        page.goto(f"{base}/#/schedule?view=week&date={TODAY}")
        view = page.locator("#view .week-view.is-wide")
        view.wait_for(timeout=20000)
        # Plan against done is one closed row above the days on every width; the days are a
        # grid of seven open blocks.
        more = view.locator("[data-wv-more]")
        assert more.count() == 1 and more.get_attribute("open") is None
        more.locator("> summary").click()
        bars = view.locator(".wv-sports").bounding_box()
        days = view.locator(".wv-days").bounding_box()
        assert bars and days and bars["y"] < days["y"]
        assert view.locator(".wv-day.is-flat").count() == 7
        assert view.locator(".wv-days details[name^=wv-day]").count() == 0
        assert "You did" in view.locator(".wv-conclusion").inner_text()
        assert START in page.url or TODAY in page.url
        assert not errors, errors
        browser.close()
