"""One open collapsible at a time on every main page, at 375 px (#334).

Walks the portal's pages (and the settings tabs) in a phone-sized Chrome with synthetic data.
On each page, for every named `<details>` group with two or more visible rows, it opens the
rows one after the other by tapping and asserts that only one stays open; every closed row of
a group must show a non-empty one-line summary (a `.sub` in its summary, or a
`data-summary` line right next to it). Groups only exist where the page has the data for
them, so the walk also insists on the plan form's groups, which the seed always fills."""

import pytest
from browser_helpers import portal_server, require_browser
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
  window.__groups = seen;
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
    from playwright.sync_api import Error as PlaywrightError

    page.wait_for_timeout(600)  # let the page finish its own redraws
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
            for attempt in (1, 2):  # a page that redraws under the finger gets one more try
                try:
                    row.scroll_into_view_if_needed(timeout=5000)
                    row.tap(timeout=5000)
                    break
                except PlaywrightError:
                    if attempt == 2:
                        raise
                    page.wait_for_timeout(500)
                    row = page.locator(f'details[name="{name}"] > summary').nth(i)
            page.wait_for_timeout(150)
            state = page.evaluate(STATE, name)
            assert state["open"] <= 1, (route, name, i, "several open", state)
            assert not state["bare"], (route, name, i, "closed rows without a summary", state)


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
    assert {"req-groups", "builder-prefs"} <= groups_seen, groups_seen
