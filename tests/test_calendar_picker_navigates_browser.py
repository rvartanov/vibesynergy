"""The calendar's date picker (the button "December 2026") goes where it is told, with a
mouse click, in the Day, Week and Month views (#616): a week row in the Week view opens that
week, a day-view pick of a month opens that month's day, a month pick in the Month view opens
that month. Today is a fixed made-up day (Thursday 10-12-2026) and the clock is fixed, so no
test depends on the real weekday. Axe clean with the popup open. All data is made up."""

from __future__ import annotations

import json
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from browser_helpers import portal_server, require_browser, run_axe
from test_dashboard_phone import _seed
from test_day_view_browser import DAY, _open, _serve
from test_week_view_browser import _day

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

TODAY = "2026-12-10"
PICKER = "#view .sched-nav [data-date-pick]"
POPUP = "#view .date-pick-pop[role=dialog]"


def _hash(page) -> str:
    return page.evaluate("location.hash")


def _wait_hash(page, *parts: str) -> None:
    page.wait_for_function(
        "(parts) => parts.every((p) => location.hash.includes(p))", arg=list(parts), timeout=10000
    )


def _start(page, base: str, view: str, day: str = TODAY) -> None:
    page.goto(f"{base}/#/schedule?view={view}&date={day}")
    page.locator(PICKER).wait_for(timeout=20000)


def _asked_month(route) -> None:
    """The days the page asks for, as the app gives them. The fixed days of ``_serve`` hold no
    November, and the Month view puts the first day it did get in the address."""
    asked = parse_qs(urlparse(route.request.url).query)
    first, last = (date.fromisoformat(asked[key][0]) for key in ("start", "end"))
    days = [_day((first + timedelta(days=n)).isoformat()) for n in range((last - first).days + 1)]
    route.fulfill(json={"data": {**DAY, "days": days}, "meta": {"timezone": "UTC"}})


def _clean(page) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)


@pytest.mark.parametrize("width", [1280, 390])
def test_week_row_in_the_picker_opens_that_week(runtime, width) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, width)
        _serve(page)
        _start(page, base, "week")
        assert page.locator(PICKER).inner_text().startswith("December 2026")
        page.locator(PICKER).click()
        page.locator(POPUP).wait_for()
        _clean(page)
        # The week of Monday 14-12-2026 is not the open one (07-12-2026).
        page.locator(f'{POPUP} .date-pick-week[data-week="2026-12-14"]').click(
            position={"x": 4, "y": 10}
        )
        _wait_hash(page, "view=week", "date=2026-12-14")
        page.wait_for_function(
            "() => document.querySelector('#view .page-head .sub')"
            ".textContent.includes('14-12-2026')"
        )
        assert page.locator(POPUP).count() == 0
        # A day of a row opens that week with the day in the address; in the open week too.
        page.locator(PICKER).click()
        page.locator(
            f'{POPUP} .date-pick-week[data-week="2026-12-07"] [data-date="2026-12-08"]'
        ).click()
        _wait_hash(page, "view=week", "date=2026-12-08")
        page.locator('#view .wv-day[data-day="2026-12-08"] > details[open]').wait_for(timeout=20000)
        # And a week before it, through the same picker.
        page.locator(PICKER).click()
        page.locator(f'{POPUP} .date-pick-week[data-week="2026-11-30"]').click(
            position={"x": 4, "y": 10}
        )
        _wait_hash(page, "date=2026-11-30")
        page.wait_for_function(
            "() => document.querySelector('#view .page-head .sub')"
            ".textContent.includes('30-11-2026')"
        )
        assert not errors, errors
        browser.close()


def test_day_in_the_picker_opens_that_day(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 1280)
        _serve(page)
        _start(page, base, "day")
        page.locator(PICKER).click()
        page.locator(POPUP).wait_for()
        _clean(page)
        page.locator(f'{POPUP} [data-day="2026-12-15"]').click()
        _wait_hash(page, "view=day", "date=2026-12-15")
        page.wait_for_function(
            "() => document.querySelector('#view .sched-nav [data-date-pick]')"
            ".textContent.includes('15-12-2026')"
        )
        assert page.locator(POPUP).count() == 0
        # Another month through the same picker: its day opens, even when it is not today's month.
        page.locator(PICKER).click()
        page.locator(f"{POPUP} [data-step='1']").click()
        page.locator(f'{POPUP} [data-day="2027-01-20"]').click()
        _wait_hash(page, "view=day", "date=2027-01-20")
        assert not errors, errors
        browser.close()


def test_month_pick_in_the_month_view_opens_that_month(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 1280)
        _serve(page)
        page.route("**/api/schedule?*", _asked_month)
        _start(page, base, "month")
        page.locator(PICKER).click()
        page.locator(POPUP).wait_for()
        _clean(page)
        page.locator(f"{POPUP} [data-step='-1']").click()
        page.locator(f"{POPUP} [data-pick-go]").click()
        page.wait_for_function(
            "() => document.querySelector('#view .sched-nav [data-date-pick]')"
            ".textContent.startsWith('November 2026')"
        )
        # Drawn, and the address still says so.
        page.locator('#view .sched-cell[data-day="2026-11-01"][aria-pressed="true"]').wait_for()
        _wait_hash(page, "view=month", "date=2026-11-01")
        assert not errors, errors
        browser.close()


# Safari gives a tapped button no focus: it goes to the nearest element around it that takes
# focus, here <main tabindex="-1">.
SAFARI_FOCUS = """
document.addEventListener("mousedown", (event) => {
  const button = event.target.closest?.("button");
  if (!button) return;
  event.preventDefault();
  const around = button.parentElement.closest("[tabindex], a[href]");
  if (around) around.focus({ preventScroll: true });
  else document.activeElement?.blur();
});
"""


def test_a_tap_counts_when_the_browser_does_not_focus_buttons(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, 390)
        page.add_init_script(SAFARI_FOCUS)
        _serve(page)
        _start(page, base, "week")
        page.locator(PICKER).click()
        page.locator(f'{POPUP} .date-pick-week[data-week="2026-12-14"]').click(
            position={"x": 4, "y": 10}
        )
        _wait_hash(page, "view=week", "date=2026-12-14")
        assert page.locator(POPUP).count() == 0
        # The arrows keep the popup open; a day opens that day.
        _start(page, base, "day")
        page.locator(PICKER).click()
        page.locator(f"{POPUP} [data-step='1']").click()
        page.locator(f'{POPUP} [data-day="2027-01-20"]').click()
        _wait_hash(page, "view=day", "date=2027-01-20")
        # Tabbing out still closes it.
        page.locator(PICKER).click()
        page.locator(POPUP).wait_for()
        page.locator("#view .sched-nav [data-sched-today]").focus()
        page.locator(POPUP).wait_for(state="detached")
        assert not errors, errors
        browser.close()
