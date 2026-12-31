"""The season chart (#1191) in its four places, in a real browser: the preview of a changed
plan, Training → Form, the calendar's week view and the Ahead tile. By keyboard and by tap, axe
clean in light and dark, nothing sideways at 375 px and at 200 % zoom, and Today asks for it
only when the tile opens. A throwaway portal with synthetic data."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from sqlalchemy import select
from test_replan_task import _season, _today
from tests_helpers import add_race

from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model, release_news
from vibesynergy.store.schema import plan_week

pytestmark = pytest.mark.integration

CHART = "[data-season-chart]"
SIDEWAYS = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
# The asked colours are on the page: two frames, and every colour transition at its end
# (evaluate waits for a promise, wait_for_function does not).
PAINTED = """async () => {
  const frame = () => new Promise((done) => requestAnimationFrame(done));
  await frame();
  await frame();
  const running = document.getAnimations().filter((a) => a instanceof CSSTransition);
  await Promise.allSettled(running.map((a) => a.finished));
  await frame();
}"""
VALUE = "() => document.querySelector('[data-sc-plot]').getAttribute('aria-valuetext')"
PREVIEW = """async () => {
  const own = performance.getEntriesByType('resource').map((e) => e.name)
    .find((n) => n.endsWith('/js/i18n.js')).replace('i18n.js', 'plan_preview.js');
  const { previewChange } = await import(own);
  previewChange({ edits: [{ subject: 'settings', settings: { hours_min: 6, hours_max: 10 } }] });
}"""


@pytest.fixture
def season(runtime):
    _plan, race = _season(runtime)
    today = _today(runtime)
    add_race(runtime.engine, "Hometown Marathon", race, "A", kind="race", sport="run")
    rows = [
        Activity(
            f"synthetic-{n}",
            datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=7),
            day,
            "running",
            moving_s=3000,
            distance_m=9000.0,
            avg_hr=145,
            name="Synthetic run",
        )
        for n in range(20)
        for day in [today - timedelta(days=3 * n)]
    ]
    raw = runtime.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="season-chart",
        payload=b"synthetic",
        content_type="text/plain",
    )
    with runtime.engine.begin() as conn:
        write_records(conn, rows, source="garmin", raw_item_id=raw.id)
    unify.rebuild(runtime.engine)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    release_news.news(runtime.engine)
    return runtime


@pytest.fixture
def portal(season):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(season)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900}, locale="en-GB", reduced_motion="reduce"
        )
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        yield page, base
        assert errors == []
        browser.close()


def _checked(page, where: str, again: Callable[[], None] | None = None) -> None:
    """Axe clean and nothing sideways: wide, on a phone and at 200 % zoom, light and dark.
    ``again`` brings the page back after it is loaded anew in those colours: Chromium keeps
    the old ones in the closed days of the calendar after a switch."""
    for width, scheme in ((1280, "light"), (640, "dark"), (375, "light"), (375, "dark")):
        page.set_viewport_size({"width": width, "height": 900})
        page.emulate_media(color_scheme=scheme)
        if again:
            page.reload()
            again()
        layout_settled(page, width)
        page.evaluate(PAINTED)
        assert page.evaluate(SIDEWAYS) <= 0, f"{where} runs sideways at {width}"
        found = run_axe(page)
        assert not found, f"{where} {width} {scheme}: {json.dumps(found, indent=1)}"
    page.set_viewport_size({"width": 1280, "height": 900})
    layout_settled(page, 1280)


def test_form_by_keyboard(portal) -> None:
    page, base = portal
    page.goto(f"{base}/#/zones/form")
    page.locator(CHART).wait_for(timeout=20000)
    assert "Hometown Marathon" in page.locator(".sc-say").inner_text()
    plot = page.locator("[data-sc-plot]")
    plot.focus()
    first = page.evaluate(VALUE)
    page.keyboard.press("ArrowRight")
    assert page.evaluate(VALUE) != first
    assert page.locator("[data-sc-overview] h3").is_visible()
    assert page.locator("[data-sc-overview] .sc-days li").count() > 0
    assert page.evaluate("() => document.activeElement.hasAttribute('data-sc-plot')")
    page.locator("[data-sc-metric=hours]").focus()
    page.keyboard.press("Enter")
    assert page.evaluate("() => document.activeElement.dataset.scMetric") == "hours"
    assert " h " in page.locator(".sc-say").inner_text()

    def opened() -> None:
        page.locator("[data-sc-fitness]").click()
        page.locator(".sc-fitness polyline.is-ahead").wait_for(state="attached", timeout=20000)
        # The page remembers an open part (#960), so after a reload the table can be open.
        if not page.evaluate("() => document.querySelector('[data-sc-table]').open"):
            page.locator("[data-sc-table] > summary").click()
        page.locator(".sc-table").wait_for()

    opened()
    weeks = page.locator("[data-sc-week]").count()
    assert page.locator(".sc-table tbody tr").count() == weeks >= 15
    _checked(page, "Form", opened)


def test_calendar_week_shows_the_week_in_its_season(portal) -> None:
    page, base = portal
    page.goto(f"{base}/#/schedule?view=week")
    page.locator(CHART).wait_for(timeout=20000)
    assert page.locator("[data-sc-week]").count() == 9
    facts = page.locator("[data-sc-overview] .sc-facts")
    assert facts.is_visible() and facts.locator("tbody tr").count() == 3
    # The page has this week's workouts already; another week brings its own.
    assert page.locator(".sc-days").count() == 0
    page.locator("[data-sc-week]").nth(6).click(position={"x": 5, "y": 100})
    page.locator(".sc-days").wait_for()
    link = page.locator("[data-sc-overview] a[href*='#/schedule?view=week']")
    assert link.is_visible()
    before = page.evaluate("() => location.hash")
    page.locator("[data-sc-plot]").focus()
    page.keyboard.press("ArrowLeft")
    assert page.evaluate("() => location.hash") == before  # the page's own arrows stay out
    _checked(page, "Calendar", lambda: page.locator(CHART).wait_for(timeout=20000))


def test_another_target_draws_the_season_again(portal, season) -> None:
    """The hours line of the week changes the target: the chart below follows."""
    page, base = portal
    page.goto(f"{base}/#/schedule?view=week")
    page.locator(CHART).wait_for(timeout=20000)
    target = page.locator("[data-hours-choice=target]")
    if not target.count():
        today = _today(season)
        monday = today - timedelta(days=today.weekday())
        with season.engine.connect() as conn:
            n = conn.scalar(select(plan_week.c.n).where(plan_week.c.monday == monday))
        plan_model.set_week(
            season.engine,
            week=n,
            targets={"run": {"time_s": 36000}},
            reason="test",
            author="athlete",
        )
        page.reload()
        page.locator(CHART).wait_for(timeout=20000)
    hours = "() => document.querySelectorAll('.sc-facts tbody tr')[1].cells[1].textContent"
    before = page.evaluate(hours)
    target.first.click()
    for _ in range(100):
        if page.locator(".sc-facts").count() and page.evaluate(hours) != before:
            break
        page.wait_for_timeout(100)
    assert page.evaluate(hours) != before


@pytest.mark.parametrize("broken", ["**/season_chart.js*", "**/api/season-chart*"])
def test_a_chart_that_does_not_load_says_so_and_tries_again(portal, broken) -> None:
    page, base = portal
    page.route(broken, lambda route: route.abort())
    page.goto(f"{base}/#/zones/form")
    again = page.locator("[data-season-host] [data-season-retry]")
    again.wait_for(timeout=20000)
    assert "could not be loaded" in page.locator("[data-season-host]").inner_text()
    page.unroute(broken)
    again.focus()
    page.keyboard.press("Enter")
    page.locator(CHART).wait_for(timeout=20000)
    assert page.evaluate("() => document.activeElement.matches('[data-season-host]')")


def test_today_reads_it_when_the_tile_opens(portal) -> None:
    page, base = portal
    asked: list[str] = []
    page.on(
        "request",
        lambda r: (
            asked.append(r.url) if re.search(r"season-chart|season_chart\.js", r.url) else None
        ),
    )
    page.goto(f"{base}/#/today")
    tile = page.locator("details[data-tile=ahead]")
    tile.wait_for(timeout=20000)
    page.wait_for_load_state("networkidle")
    assert asked == []
    tile.locator("> summary").click()
    tile.locator(CHART).wait_for(timeout=20000)
    assert sum("/season-chart?" in url for url in asked) == 1
    assert tile.locator("[data-sc-week]").count() == 8
    _checked(page, "Today")


def test_preview_has_the_plan_as_it_is_beside_the_new_one(portal) -> None:
    page, base = portal
    page.goto(f"{base}/#/planning")
    page.wait_for_load_state("networkidle")
    page.evaluate(PREVIEW)
    chart = page.locator(f"dialog.plan-preview-dialog {CHART}")
    chart.wait_for(timeout=30000)
    assert "weeks change" in chart.locator(".sc-say").inner_text()
    assert chart.locator(".sc-outline").count() > 5 and chart.locator(".is-plan").count() > 5
    changed = chart.locator("[data-sc-week]:has(.sc-outline)").nth(3)
    changed.click(position={"x": 5, "y": 100})
    heads = chart.locator(".sc-facts thead th").all_inner_texts()
    assert heads == ["New", "Now"]
    assert page.locator("dialog.plan-preview-dialog[open]").count() == 1
    _checked(page, "Preview")
