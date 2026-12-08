"""Calendar → Overview and the mini calendar (#247, interface rules 5 and 41), on a phone
(375 px), with synthetic data only.

Overview is a list mode of the view (#424): Month + Overview lists the month by day, today
marked and in view, Today scrolls back to it; Week + Overview lists the week, with the week's
text from the plan on top; the calendar remembers the last view, and the former year overview
address opens the month as a list. The mini calendar: a month jump in Month view, a week jump
in Week view, and Escape closes it with the focus back on its button. Nothing scrolls
sideways; axe finds nothing."""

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

        # Month + Overview: the month as one list by day, today marked and in view.
        page.locator("#view .sched-nav a", has_text="Overview").tap()
        page.wait_for_function(
            "() => location.hash.includes('view=month') && location.hash.includes('list=1')"
        )
        days = page.locator("#view .sched-day-list > .sched-list-day")
        days.first.wait_for(timeout=20000)
        next_month = date(today.year + today.month // 12, today.month % 12 + 1, 1)
        month_days = (next_month - timedelta(days=1)).day
        assert days.count() == month_days
        assert not page.locator("#view details.sched-ov-week, #view .sched-grid").count()
        current = page.locator(f'#view .sched-list-day[data-day="{today.isoformat()}"]')
        assert current.get_attribute("aria-current") == "date"
        assert "Today" in current.locator(".sched-list-date").inner_text()
        box = current.bounding_box()
        assert box is not None and 0 <= box["y"] < PHONE["height"], box
        chosen = page.locator("#view .sched-nav a[aria-current=true]", has_text="Overview")
        assert chosen.count() == 1
        _fits(page, "month list")
        _clean(page, "month list")

        # Today scrolls back to today, also when the address already says today.
        page.evaluate("window.scrollTo(0, 0)")
        page.locator("[data-sched-today]").tap()
        page.wait_for_function(
            """(day) => { const r = document.querySelector(`.sched-list-day[data-day="${day}"]`)
              .getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight - 40; }""",
            arg=today.isoformat(),
        )

        # Week + Overview: that week as a list, with the week's text from the plan on top.
        page.locator("#view .sched-nav a", has_text="Week").first.tap()
        page.wait_for_function(
            "() => location.hash.includes('view=week') && location.hash.includes('list=1')"
        )
        page.wait_for_function(
            "() => document.querySelectorAll('#view .wv-days > .wv-day').length === 7"
            " && document.querySelector('#view [data-week-text]')",
            timeout=20000,
        )
        text = page.locator("#view [data-week-text]")
        assert "Base" in text.inner_text() and "Load week" in text.inner_text(), text.inner_text()
        _fits(page, "week list")
        _clean(page, "week list")

        # The calendar remembers the last view: without a view in the address, the week list.
        page.goto(f"{base}/#/schedule")
        page.wait_for_function(
            "() => document.querySelectorAll('#view .wv-days > .wv-day').length === 7"
            " && document.querySelector('#view .wv-day[aria-current=date] > details[open]')",
            timeout=20000,
        )
        chosen = page.locator("#view .sched-nav a[aria-current=true]", has_text="Overview")
        assert chosen.count() == 1
        # Back to the grid: the week keeps the week's text on top, only today open.
        page.locator("#view .sched-nav a", has_text="Grid").tap()
        page.wait_for_function("() => !location.hash.includes('list=1')")
        page.wait_for_function(
            "() => document.querySelectorAll('#view .wv-days > .wv-day').length === 7"
            " && document.querySelectorAll('#view .wv-day > details[open]').length === 1",
            timeout=20000,
        )
        assert page.locator("#view [data-week-text]").count() == 1
        assert "list=1" not in _hash(page)
        # The former Overview address (a year of weeks) opens the month as a list.
        page.goto(f"{base}/#/schedule?view=overview&date={this_week}")
        page.locator("#view .sched-day-list > .sched-list-day").first.wait_for(timeout=20000)
        assert page.locator("#view .sched-day-list > .sched-list-day").count() >= 28

        # Month view: a month jump, then Escape closes with the focus back on the button.
        page.goto(f"{base}/#/schedule?view=month&date={today.isoformat()}")
        page.locator(f"{PICKER}[data-date-pick=month]").wait_for(timeout=20000)
        page.locator("#view .sched-grid[role=group]:not(.is-week)").wait_for(timeout=20000)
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
        page.locator(f'#view .wv-days > .wv-day[data-day="{monday}"]').wait_for(timeout=20000)
        assert page.locator(POPUP).count() == 0
        _fits(page, "week view")

        assert not errors, errors
        browser.close()
