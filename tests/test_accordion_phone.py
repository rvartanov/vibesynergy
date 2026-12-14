"""One open collapsible at a time on every main page, at 375 px (#334).

Walks the portal's pages (and the settings tabs) in a phone-sized Chrome with synthetic data.
On each page, for every named `<details>` group with two or more visible rows, it opens the
rows one after the other by tapping and asserts that only one stays open; every closed row of
a group must show a non-empty one-line summary (a `.sub` in its summary, or a
`data-summary` line right next to it). Groups only exist where the page has the data for
them, so the walk also insists on the plan form's groups, which the seed always fills."""

import pytest
from browser_helpers import layout_settled, portal_server, require_browser
from test_phone_bottom_bar import PHONE, ROUTES, _seed

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

SETTINGS_TABS = ("account", "sharing", "sync", "sources", "alerts", "system")

# The groups of every visible named row: {name: [index among visible rows, …]}.
GROUPS = """() => {
  const seen = {};
  for (const d of document.querySelectorAll('details[name]')) {
    const s = d.querySelector(':scope > summary');
    if (!s || !s.offsetParent) continue;
    (seen[d.getAttribute('name')] ||= []).push(d);
  }
  return Object.fromEntries(Object.entries(seen).map(([k, v]) => [k, v.length]));
}"""

# How many rows of the group are open, and which closed rows have no summary line.
STATE = """(name) => {
  const rows = [...document.querySelectorAll('details[name]')]
    .filter((d) => d.getAttribute('name') === name
      && d.querySelector(':scope > summary')?.offsetParent);
  const bare = rows.filter((d) => {
    if (d.open) return false;
    const inside = d.querySelector(':scope > summary .sub, :scope > summary [data-summary]');
    const next = d.parentElement.querySelector(':scope > [data-summary]');
    return !((inside || next)?.textContent || '').trim();
  }).map((d) => d.querySelector(':scope > summary').textContent.trim().slice(0, 40));
  return {open: rows.filter((d) => d.open).length, bare};
}"""


def _walk(page, route: str, groups_seen: set[str]) -> None:
    _settled(page)
    sizes = page.evaluate(GROUPS)
    for name, count in sizes.items():
        groups_seen.add(name)
        state = page.evaluate(STATE, name)
        assert state["open"] <= 1, (route, name, "more than one open on load", state)
        assert not state["bare"], (route, name, "closed rows without a summary", state)
        if count < 2:
            continue
        summaries = page.locator(f'details[name="{name}"] > summary')
        for i in range(summaries.count()):
            row = summaries.nth(i)
            if not row.is_visible():
                continue
            row.scroll_into_view_if_needed(timeout=5000)
            row.tap(timeout=5000)
            layout_settled(page)
            state = page.evaluate(STATE, name)
            assert state["open"] <= 1, (route, name, i, "several open", state)
            assert not state["bare"], (route, name, i, "closed rows without a summary", state)


def _settled(page) -> None:
    # Hash-only navigation does not reset Playwright's load state. In particular, Week
    # can still be visible while Month/Overview is loading (the heading is identical).
    page.wait_for_function(
        "() => document.querySelector('#view')?.dataset.renderedRoute === location.hash",
        timeout=20000,
    )
    layout_settled(page)


def test_one_collapsible_open_per_group_on_every_page(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    routes = [*ROUTES, *(f"settings/{tab}" for tab in SETTINGS_TABS)]
    groups_seen: set[str] = set()
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        for route in dict.fromkeys(routes):
            page.goto(f"{base}/#/{route}")
            page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
            page.wait_for_load_state("networkidle")
            if route.startswith("planning/builder"):  # the one plan form (#433)
                page.locator("[data-plan-details]").wait_for(timeout=20000)
            _walk(page, route, groups_seen)
        assert not errors, errors
        browser.close()
    assert {"wv-day", "req-groups", "builder-prefs"} <= groups_seen, groups_seen


@pytest.mark.parametrize("destination", ["month&list=1", "week&list=1"])
def test_calendar_navigation_waits_for_new_rows(runtime, destination: str) -> None:
    """Keep the old Week visible until the next calendar response is explicitly released.

    The old heading and load state must not pass the accordion walk's readiness check.
    Overview replaces wv-day with per-day groups; Month removes the week rows entirely.
    """
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script("""(() => {
          const fetch = window.fetch;
          window.fetch = async (...args) => {
            if (window.__holdSchedule &&
                new URL(args[0], location.href).pathname.endsWith('/api/schedule')) {
              window.__waitingSchedule = true;
              await new Promise(resolve => { window.__releaseSchedule = resolve; });
            }
            return fetch(...args);
          };
        })()""")
        page = context.new_page()
        page.goto(f"{base}/#/schedule?view=week")
        _settled(page)
        assert page.locator('details[name="wv-day"]').count() == 7
        page.evaluate("window.__holdSchedule = true")
        page.goto(f"{base}/#/schedule?view={destination}")
        page.wait_for_function("() => window.__waitingSchedule")
        assert page.locator("#view h1").is_visible()
        assert page.locator('details[name="wv-day"]').count() == 7
        assert not page.evaluate(
            "document.querySelector('#view').dataset.renderedRoute === location.hash"
        )
        page.evaluate("window.__holdSchedule = false; window.__releaseSchedule()")
        _settled(page)
        assert page.locator('details[name="wv-day"]').count() == 0
        if destination.startswith("week"):
            # Week + Overview: every day an open block, none folded (13-12-2026).
            assert page.locator(".wv-day.is-flat").count() == 7
        _walk(page, destination, set())
        browser.close()
