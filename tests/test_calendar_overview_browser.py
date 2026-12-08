"""Calendar → Overview and the mini calendar (#247, interface rules 5 and 41), on a phone
(375 px), with synthetic data only.

Overview: one row per week of the year, this week open and in view, every closed week with a
one-line summary (the season list's line where the plan has one), one week open at a time,
and an open week shows the week view's days. The mini calendar: a month jump in Month view, a
week jump in Week view, a year in Overview, and Escape closes it with the focus back on its
button. Nothing scrolls sideways; axe finds nothing."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from test_phone_bottom_bar import _seed
from test_replan_task import _today

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model, plan_revision

pytestmark = pytest.mark.integration

PHONE = {"width": 375, "height": 812}
PICKER = "#view [data-date-pick]"
POPUP = "#view .date-pick-pop[role=dialog]"


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _plan(rt, today: date) -> None:
    """A synthetic plan whose current week has a phase, a kind and hours."""
    plan_model.create_plan(
        rt.engine,
        name="Synthetic season",
        start=today,
        end=today + timedelta(days=7 * 8),
        reason="new season",
        author="athlete",
    )
    plan_revision.apply(
        rt.engine,
        reason="Synthetic week",
        author="athlete",
        cause={"kind": "settings"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": _monday(today), "phase": "Base", "kind": "load", "hours": {"run": 4.5}}],
    )


def _fits(page, where: str) -> None:
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 0, f"{where}: the page scrolls sideways at 375px"


def _clean(page, where: str) -> None:
    violations = run_axe(page)
    assert not violations, (where, json.dumps(violations, indent=2))


def _hash(page) -> str:
    return page.evaluate("location.hash")


def test_overview_and_mini_calendar_on_a_phone(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    today = _today(runtime)
    _plan(runtime, today)
    this_week = _monday(today).isoformat()
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        # The "What changed" card of a first load sits above the page; close it first, so
        # it does not push the week that was scrolled into view down again.
        page.goto(f"{base}/#/schedule?view=month")
        page.locator(PICKER).wait_for(timeout=20000)
        page.wait_for_load_state("networkidle")
        if page.locator("[data-release-news-close]").count():
            page.locator("[data-release-news-close]").tap()

        # Overview: the weeks of this year, this week open, its days loaded, in view.
        page.evaluate("location.hash = '#/schedule?view=overview'")
        weeks = page.locator("#view details.sched-ov-week")
        weeks.first.wait_for(timeout=20000)
        assert weeks.count() >= 52
        assert page.locator("#view details.sched-ov-week[open]").count() == 1
        current = page.locator(f'#view details.sched-ov-week[data-week="{this_week}"]')
        assert current.get_attribute("open") is not None
        assert current.get_attribute("aria-current") == "date"
        current.locator(".sched-grid.is-week .sched-cell").first.wait_for(timeout=20000)
        assert current.locator(".sched-grid.is-week .sched-cell").count() == 7
        assert current.locator(".sched-summary").count() == 1  # the week's totals
        box = current.locator("summary").bounding_box()
        assert box is not None and 0 <= box["y"] < PHONE["height"], box
        # The closed state says what the season list says: here phase, kind and hours.
        line = current.locator("summary [data-summary]").inner_text()
        assert "Base" in line and "Load week" in line, line
        # Every closed week has a one-line summary.
        bare = page.evaluate(
            """() => [...document.querySelectorAll('details.sched-ov-week:not([open])')]
              .filter((d) => !d.querySelector('summary [data-summary]')?.textContent.trim())
              .length"""
        )
        assert bare == 0
        _fits(page, "overview")
        _clean(page, "overview")

        # Opening another week closes this one; its days come, the closed one lets go.
        other = page.locator("#view details.sched-ov-week").nth(2)
        other.locator("summary").tap()
        other.locator(".sched-grid.is-week .sched-cell").first.wait_for(timeout=20000)
        assert page.locator("#view details.sched-ov-week[open]").count() == 1
        assert current.get_attribute("open") is None
        assert current.locator(".sched-cell").count() == 0
        assert page.locator("#view #sched-week-title").count() == 1

        # Overview's mini calendar picks a year.
        page.locator(PICKER).tap()
        page.locator(POPUP).wait_for()
        assert page.locator(PICKER).get_attribute("aria-expanded") == "true"
        _fits(page, "year picker")
        last_year = today.year - 1
        page.locator(f'{POPUP} [data-year="{last_year}"]').tap()
        page.wait_for_function(f"() => location.hash.includes('date={last_year}-01-01')")
        page.locator(
            f'#view details.sched-ov-week[open][data-week="{_monday(date(last_year, 1, 1))}"]'
        ).wait_for(timeout=20000)

        # Month view: a month jump, then Escape closes with the focus back on the button.
        page.goto(f"{base}/#/schedule?view=month&date={today.isoformat()}")
        page.locator(f"{PICKER}[data-date-pick=month]").wait_for(timeout=20000)
        page.locator(PICKER).tap()
        page.locator(POPUP).wait_for()
        _fits(page, "month picker")
        _clean(page, "month picker")
        page.locator(f"{POPUP} [data-step='1']").tap()
        page.locator(f"{POPUP} [data-step='1']").tap()
        target = date(today.year + (today.month + 1) // 12, (today.month + 1) % 12 + 1, 1)
        assert page.locator(f"{POPUP} [data-pick-month]").input_value() == str(target.month - 1)
        page.locator(f"{POPUP} [data-pick-go]").tap()
        page.wait_for_function(
            "(day) => location.hash.includes('view=month') && location.hash.includes(day)",
            arg=f"date={target.isoformat()}",
        )
        page.locator(f'#view .sched-cell[data-day="{target.isoformat()}"]').wait_for(timeout=20000)
        page.locator(PICKER).focus()
        page.keyboard.press("Enter")
        page.locator(POPUP).wait_for()
        assert page.evaluate("document.activeElement.closest('.date-pick-pop') !== null")
        page.keyboard.press("Escape")
        assert page.locator(POPUP).count() == 0
        assert page.evaluate("document.activeElement.matches('[data-date-pick]')")
        assert page.locator(PICKER).get_attribute("aria-expanded") == "false"

        # Week view: a tap on a week row of the grid jumps to that week.
        page.goto(f"{base}/#/schedule?view=week&date={today.isoformat()}")
        page.locator(f"{PICKER}[data-date-pick=week]").wait_for(timeout=20000)
        page.locator(PICKER).tap()
        page.locator(POPUP).wait_for()
        assert page.locator(f'{POPUP} .date-pick-week[aria-pressed="true"]').count() == 1
        row = page.locator(f'{POPUP} .date-pick-week[aria-pressed="false"]').first
        monday = row.get_attribute("data-week")
        row.tap()
        page.wait_for_function("() => location.hash.includes('view=week')")
        page.locator(f'#view .sched-grid.is-week .sched-cell[data-day="{monday}"]').wait_for(
            timeout=20000
        )
        assert page.locator(POPUP).count() == 0
        _fits(page, "week view")

        assert not errors, errors
        browser.close()
