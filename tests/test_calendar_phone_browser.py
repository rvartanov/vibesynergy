"""Plan → Calendar · Week on a phone (#463): the first day is in the first screen.

At 390x844 plan against done is in the week's note, one closed row above the days (#617), and
what needs you (the watch check, a waiting group training) and the week talk (the AI entry)
stay above the days. Nothing is dropped: the note opens on the conclusion, the bars and the
icon key, and a sport row still filters the days. On a wide screen the bars stay above the days.
The week is the made-up one of ``test_week_view_browser``."""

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

        # The first day starts on the first screen, below the week note's closed row.
        head = view.locator(".wv-days > .wv-day summary").first.bounding_box()
        assert head and head["y"] < PHONE_HEIGHT, head

        # Plan against done is in the week's note, a closed row above the days: its summary says
        # the hours done against the plan; opening it shows the conclusion line and the bars.
        order = view.evaluate(
            """(el) => {
              const top = (sel) => el.querySelector(sel)?.getBoundingClientRect().top ?? null;
              return {
                watch: top('details.wv-watch'), group: top('[data-wv-group]'),
                days: top('.wv-days'),
                note: top('details[data-week-text]'),
                barsInDays: !!el.querySelector('.wv-days .wv-sports'),
                separate: !!el.querySelector('[data-wv-more]'),
              };
            }"""
        )
        assert order["watch"] is not None and order["group"] is not None, order
        assert order["note"] < order["watch"] < order["days"], order
        assert not order["barsInDays"] and not order["separate"]
        assert view.locator(".wv-talk, [data-coach-talk-off]").count() >= 1
        assert view.locator("details[data-week-text] .wv-talk").count() == 0

        note = view.locator("details[data-week-text]")
        assert note.get_attribute("open") is None
        summary = note.locator(":scope > summary").inner_text()
        assert "Week" in summary and "/" in summary, summary
        assert not note.locator(".wv-sports").first.is_visible()
        note.locator(":scope > summary").click()
        assert note.locator(".wv-conclusion").inner_text().startswith("Behind schedule.")
        assert "You did" in note.locator(".wv-conclusion").inner_text()
        assert note.locator(".wv-sports").is_visible()
        assert note.locator("details.wv-legend").count() == 1
        assert note.locator('[data-chips="bars-unit"]').is_visible()

        # A sport row still filters the days, and the note stays open.
        note.locator('button.wv-sport[data-wv-filter="bike"]').click()
        view.locator(".wv-filter").wait_for()
        assert page.locator("details[data-week-text]").get_attribute("open") is not None
        sports = view.locator(".wv-item").evaluate_all("(els) => els.map((e) => e.dataset.sport)")
        assert sports and set(sports) == {"bike"}, sports

        _clean(page, 390)
        assert not errors, errors
        browser.close()


def test_a_wide_screen_puts_the_bars_in_the_week_note(runtime):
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
        # Plan against done is in the week's note, one closed row above the days on every width.
        more = view.locator("details[data-week-text]")
        assert more.count() == 1 and more.get_attribute("open") is None
        more.locator("> summary").click()
        bars = view.locator(".wv-sports").bounding_box()
        days = view.locator(".wv-days").bounding_box()
        assert bars and days and bars["y"] < days["y"]
        assert view.locator(".wv-day > details[open]").count() == 7
        assert "You did" in view.locator(".wv-conclusion").inner_text()
        assert START in page.url or TODAY in page.url
        assert not errors, errors
        browser.close()
