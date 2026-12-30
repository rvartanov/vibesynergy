"""Activities and the tab rows on a phone (#463), at 390x844.

Activities is one search box and one closed filter row (sport chips, period and order inside;
what is chosen shows in the row with a count, and Reset filters clears it), and each
activity is a card with its date, name, time and distance instead of a clipped table: nothing
runs sideways. A sport chip filters the list. The Training and Coach tab rows wrap instead of
clipping their last labels, in English and Dutch. A wide screen keeps the table and the
selects. Made-up activities only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}


def _seed(rt) -> None:
    today = today_in(rt.settings.timezone)
    records = []
    for age in range(1, 9):
        day = today - timedelta(days=age)
        ride = age % 3 == 0
        records.append(
            Activity(
                f"act-{age}",
                datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
                day,
                "cycling" if ride else "running",
                moving_s=3600 + age * 60,
                distance_m=30000 if ride else 9000,
                name=f"Made-up {'ride' if ride else 'run'} {age}",
            )
        )
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="acts",
        payload=b"x",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)


def _sideways(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def _tabs_fit(page) -> None:
    fit = page.evaluate(
        """() => { const row = document.querySelector('.home-tabs-row');
          return { sideways: row.scrollWidth - row.clientWidth,
            outside: [...row.querySelectorAll('a')].filter(
              (a) => a.getBoundingClientRect().right > window.innerWidth + 0.5).length }; }"""
    )
    assert fit["sideways"] <= 1 and fit["outside"] == 0, fit


def test_activities_are_cards_with_one_search_and_sport_chips(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/activities")
        page.locator(".act-cards .act-card").first.wait_for(timeout=20000)
        layout_settled(page, 390)

        # Cards, not a table; nothing sideways; the tab row fits.
        assert page.locator("table.activities").count() == 0
        assert page.locator(".act-card").count() == 8
        assert _sideways(page) <= 1
        _tabs_fit(page)
        first = page.locator(".act-card").first
        assert "Made-up" in first.inner_text()
        assert "km" in first.inner_text() and "Time" in first.inner_text()
        assert first.locator("a.act-card-name").get_attribute("href").startswith("#/activity/")

        # One search box and one closed filter row that says nothing is chosen; no reset yet.
        form = page.locator("form.act-filters")
        assert form.locator("input[type=search]").is_visible()
        fold = form.locator("details.act-filter")
        assert fold.get_attribute("open") is None
        assert "All activities" in fold.locator("> summary").inner_text()
        assert not fold.locator("select[name=sort]").is_visible()
        assert form.locator("[data-filter-reset]").count() == 0
        fold.locator("> summary").click()
        chips = form.locator("[data-chips=sport] [data-chip-value]")
        assert chips.count() == 3  # all, running, cycling
        assert fold.locator("select[name=sort]").is_visible()

        # A sport chip filters the list; the row closes again and names the choice, with a
        # count and Reset filters.
        page.locator("[data-chips=sport] [data-chip-value=cycling]").click()
        page.wait_for_function("() => location.hash.includes('sport=cycling')")
        page.wait_for_function("() => document.querySelectorAll('.act-card').length === 2")
        fold = page.locator("form.act-filters details.act-filter")
        assert fold.get_attribute("open") is None
        summary = fold.locator("> summary")
        assert (
            "Cycling" in summary.inner_text()
            and summary.locator(".act-filter-count").inner_text() == "1"
        )
        reset = page.locator("[data-filter-reset]")
        assert reset.is_visible()
        layout_settled(page, 390)
        violations = run_axe(page)
        assert not violations, violations
        assert _sideways(page) <= 1
        reset.click()
        page.wait_for_function("() => document.querySelectorAll('.act-card').length === 8")
        assert page.locator("[data-filter-reset]").count() == 0
        fold.locator("> summary").click()
        assert (
            page.locator("[data-chips=sport] [data-chip-value=cycling]").get_attribute(
                "aria-pressed"
            )
            != "true"
        )
        layout_settled(page, 390)
        violations = run_axe(page)
        assert not violations, violations
        assert _sideways(page) <= 1
        assert not errors, errors
        browser.close()


@pytest.mark.parametrize("language", ["en", "nl"])
def test_training_and_coach_tab_rows_do_not_clip(runtime, language):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": language})
    release_news.news(runtime.engine)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE)
        page = context.new_page()
        # Training has six tabs, Coach four (its prompts are a row of Settings → AI coach).
        for route, tabs in (("activities", 6), ("coach", 4)):
            page.goto(f"{base}/#/{route}")
            page.wait_for_function(
                "(tabs) => document.querySelectorAll('.home-tabs-row a').length >= tabs",
                arg=tabs,
                timeout=20000,
            )
            layout_settled(page, 390)
            _tabs_fit(page)
            assert _sideways(page) <= 1, route
        browser.close()


def test_a_wide_screen_can_show_the_table(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/#/activities")
        # Cards by default; the table is one choice away.
        page.locator(".act-cards .act-card").first.wait_for(timeout=20000)
        page.get_by_role("button", name="Table").click()
        page.locator("table.activities tbody tr").first.wait_for(timeout=20000)
        assert page.locator(".act-cards").count() == 0
        # The same closed filter row; open, the selects show.
        assert not page.locator("select[name=sport]").is_visible()
        page.locator("details.act-filter > summary").click()
        assert page.locator("select[name=sport]").is_visible()
        browser.close()


def test_a_sport_chip_keeps_the_focus(runtime):
    """The choice redraws the page and folds the filters: the keyboard is on their row, not
    at the start of the page."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport=PHONE)
        page.goto(f"{base}/#/activities")
        for sport in ("cycling", "running"):
            page.locator("details.act-filter > summary").click()
            page.locator(f"[data-chips=sport] [data-chip-value={sport}]").focus()
            page.keyboard.press("Enter")
            page.wait_for_function(
                "(sport) => location.hash.includes(`sport=${sport}`)"
                " && document.querySelector('#view').dataset.renderedRoute === location.hash",
                arg=sport,
            )
            assert page.evaluate("document.activeElement.matches('.act-filter > summary')")
        browser.close()
