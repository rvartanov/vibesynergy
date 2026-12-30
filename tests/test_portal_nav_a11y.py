"""The menu (#247) in a browser: five homes in the header (1280 px) or in a bar at the bottom
(390 px), the open home's tabs as one row with aria-current, More by keyboard (Escape
closes it and focus returns), each home opening on its last tab, the menu name as the page's
h1, old addresses redirecting, no sideways scroll and axe clean at both widths. A throwaway
portal without data."""

import json

import pytest
from browser_helpers import (
    axe_script,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration


def _open(page, base: str, route: str) -> None:
    # A hash route changes in the same document: wait for the new page's h1, not the old one.
    page.evaluate("() => document.querySelector('#view h1')?.setAttribute('data-old', '')")
    page.goto(f"{base}/{route}")
    # The h1 can be drawn before the rest of the page: the route is published once the whole
    # render is done.
    page.wait_for_function(
        """() => document.querySelector('#view h1:not([data-old])')
          && document.querySelector('#view').dataset.renderedRoute === location.hash""",
        timeout=20000,
    )


def _wait_h1(page, name: str) -> None:
    page.wait_for_function(
        "(name) => document.querySelector('#view h1')?.textContent === name", arg=name
    )


def _h1(page) -> str:
    return page.evaluate("() => document.querySelector('#view h1').textContent")


def _current_tab(page) -> str | None:
    return page.evaluate(
        "() => document.querySelector('nav.home-tabs .home-tabs-row [aria-current]')"
        "?.textContent || null"
    )


def _current_home(page) -> str | None:
    return page.evaluate(
        "() => document.querySelector('nav.homes [aria-current]')?.textContent.trim() || null"
    )


def _sideways(page) -> int:
    return page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )


def test_homes_tabs_and_more(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width, height in ((1280, 900), (390, 844)):
            where = f"{width}px"
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            # Today has two tabs, Vandaag and Dagboek (#336).
            _open(page, base, "#/dashboard")
            homes = page.evaluate(
                "() => [...document.querySelectorAll('nav.homes a')].map(a => a.textContent.trim())"
            )
            assert homes == ["Vandaag", "Plan", "Training", "Gezondheid", "Coach"], where
            assert page.get_by_role("navigation", name="Hoofdmenu").is_visible(), where
            assert page.locator("nav.home-tabs").is_visible(), where
            assert _current_tab(page) == "Vandaag", where
            assert (
                page.evaluate(
                    "() => document.querySelector('nav.homes [data-home=today]')"
                    ".getAttribute('aria-current')"
                )
                == "true"
            ), where
            bar = page.evaluate(
                "() => { const r = document.querySelector('nav.homes').getBoundingClientRect();"
                " return {top: r.top, bottom: r.bottom}; }"
            )
            if width == 390:  # the bottom bar
                assert abs(bar["bottom"] - height) < 2 and bar["top"] > height - 80, bar
                assert page.locator("header .search-link").is_hidden()
                assert page.locator("header .gear").is_hidden()
            else:
                assert bar["top"] < 80, bar
                assert page.locator("header .search-link").is_visible()

            # Plan: three tabs, Calendar open, the menu name is the h1 (#424: Week is gone).
            page.locator("nav.homes [data-home=plan]").click()
            page.wait_for_function("() => location.hash.startsWith('#/schedule')")
            _wait_h1(page, "Kalender")
            tabs = page.evaluate(
                "() => [...document.querySelectorAll('nav.home-tabs .home-tabs-row a')]"
                ".map(a => a.textContent)"
            )
            assert tabs == ["Kalender", "Wedstrijden", "Plan bouwen", "Voortgang"], (where, tabs)
            assert page.get_by_role("navigation", name="Plan").is_visible(), where
            assert _current_tab(page) == "Kalender" and _current_home(page) == "Plan", where
            # The former Week tab's address opens the calendar's week view.
            _open(page, base, "#/planning")
            page.wait_for_function("() => location.hash.startsWith('#/schedule?view=week')")
            _wait_h1(page, "Kalender")
            assert _current_tab(page) == "Kalender", where
            page.locator("nav.home-tabs a[data-tab=events]").click()
            _wait_h1(page, "Wedstrijden")
            assert _current_tab(page) == "Wedstrijden", where

            # Training → Form took in the former Training analysis: its old address
            # redirects. Plan against done is Plan → Progress (13-12-2026). Performance and
            # Complaints carry the menu name as their title.
            _open(page, base, "#/planning/analysis?sport=run")
            page.wait_for_function("() => location.hash === '#/zones/form?sport=run'")
            _wait_h1(page, "Vorm")
            assert _current_home(page) == "Training" and _current_tab(page) == "Vorm", where
            assert page.locator("nav.home-tabs .home-subtabs").count() == 0, where
            # Plan → Progress: a card per week and the chart; the old address leads there.
            _open(page, base, "#/zones/plan")
            page.wait_for_function("() => location.hash === '#/planning/progress'")
            _wait_h1(page, "Voortgang")
            assert _current_home(page) == "Plan" and _current_tab(page) == "Voortgang", where
            page.get_by_role("heading", level=2, name="Per week").wait_for()
            _open(page, base, "#/zones/bests")
            assert _h1(page) == "Prestaties" and _current_tab(page) == "Prestaties", where
            _open(page, base, "#/injuries")
            assert _h1(page) == "Klachten" and _current_home(page) == "Gezondheid", where
            _open(page, base, "#/diary")
            assert _h1(page) == "Dagboek" and _current_tab(page) == "Dagboek", where
            assert _current_home(page) == "Vandaag", where
            # The coach prompts are a row of Settings → AI coach (#463); the old address opens
            # it, and the Coach home has no tab for them.
            _open(page, base, "#/coach/prompts")
            page.wait_for_function("() => location.hash === '#/coach/settings?open=advanced'")
            assert _h1(page) == "AI-coach" and _current_home(page) is None, where
            _open(page, base, "#/coach")
            assert "Coach-instructies" not in page.locator("nav.home-tabs").inner_text(), where
            # The AI coach's settings sit under Settings → AI coach, outside the homes.
            _open(page, base, "#/coach/tasks")
            page.wait_for_function("() => location.hash === '#/coach/settings?open=tasks'")
            assert _current_home(page) is None and page.locator("nav.home-tabs").is_hidden()
            assert (
                page.get_by_role("link", name="AI-coach").first.get_attribute("aria-current")
                == "page"
            ), where

            # Each home opens on the tab you were last on.
            _open(page, base, "#/dashboard")
            assert page.locator("nav.homes [data-home=plan]").get_attribute("href") == (
                "#/planning/progress"
            ), where
            assert page.locator("nav.homes [data-home=training]").get_attribute("href") == (
                "#/zones/bests"
            ), where

            # Old addresses redirect: the calendar is Plan → Calendar.
            _open(page, base, "#/calendar")
            page.wait_for_function("() => location.hash.startsWith('#/schedule')")
            assert _current_tab(page) == "Kalender", where

            # More by keyboard: open, go to Metrics, Escape closes and focus returns.
            _open(page, base, "#/dashboard")
            page.reload()
            page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
            assert tab_until(
                page, "() => document.activeElement?.classList.contains('more-toggle')", steps=40
            ), where
            page.keyboard.press("Enter")
            assert page.locator("#more-menu").is_visible(), where
            assert page.locator(".more-toggle").get_attribute("aria-expanded") == "true"
            items = page.evaluate(
                "() => [...document.querySelectorAll('#more-menu a')].map(a => a.textContent)"
            )
            assert items == [
                "Zoeken",
                "Meetwaarden",
                "Correlaties",
                "SQL",
                "Methodes",
                "Workouts",
                "Artikelen",
                "Regels",
                "Bronnen",
                "Wijzigingen",
                "Instellingen",
            ], items
            # The open menu itself (it covers part of the page below it, as any menu does).
            violations = page.evaluate(
                """async () => (await axe.run('header.top', {runOnly: {type: 'tag',
                  values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}}))
                  .violations.map((v) => v.id)"""
            )
            assert not violations, (where, violations)
            page.keyboard.press("Escape")
            assert page.locator("#more-menu").is_hidden(), where
            assert page.evaluate("() => document.activeElement.classList.contains('more-toggle')")
            page.keyboard.press("Enter")
            page.keyboard.press("Tab")  # Search
            page.keyboard.press("Tab")  # the collapsed Insight heading (#618)
            page.keyboard.press("Enter")  # opens its section
            page.keyboard.press("Tab")
            page.keyboard.press("Enter")
            page.wait_for_function("() => location.hash === '#/metrics'")
            _wait_h1(page, "Meetwaarden")
            assert page.locator("#more-menu").is_hidden(), where
            assert _current_tab(page) == "Meetwaarden", where
            assert (
                page.evaluate(
                    "() => document.querySelector('#more-menu a[aria-current=page]')?.textContent"
                )
                == "Meetwaarden"
            ), where

            # A long tab row wraps on a phone (#463): nothing clipped, never the page sideways.
            _open(page, base, "#/gear")
            assert _current_tab(page) == "Materiaal", where
            assert _sideways(page) <= 0, (where, _sideways(page))
            if width == 390:
                inside = page.evaluate(
                    """() => {
                      const row = document.querySelector('nav.home-tabs .home-tabs-row');
                      const open = row.querySelector('[aria-current]').getBoundingClientRect();
                      return row.scrollWidth <= row.clientWidth + 1 && open.right <= innerWidth + 1;
                    }"""
                )
                assert inside, "the open tab is in view and the row does not clip"
                # The last control on the page is not hidden under the bottom bar.
                # The footer's text is fetched apart from the page: a scroll before it is in
                # stops short of the end once it lands.
                page.wait_for_function("() => document.querySelector('#foot p')")
                layout_settled(page, width)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                foot = page.evaluate(
                    "() => document.querySelector('.foot .bug-report')"
                    ".getBoundingClientRect().bottom"
                )
                top = page.evaluate(
                    "() => document.querySelector('nav.homes').getBoundingClientRect().top"
                )
                assert foot <= top + 1, (foot, top)
            violations = run_axe(page)
            assert not violations, (where, json.dumps(violations, indent=2))
            # The refresh line (#266) is still there on every page.
            assert page.locator("[data-page-refresh-now]").is_visible(), where
            assert not errors, errors
            context.close()
        browser.close()


def test_an_address_that_leads_nowhere_says_so(runtime) -> None:
    """A heading, a sentence and a way on, for an unknown page and for a missing activity."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        for route, title, link in (
            ("#/nonexistent", "Page not found", "#/dashboard"),
            ("#/activity/garmin:999", "Activity not found", "#/activities"),
            ("#/activity/nonsense", "Activity not found", "#/activities"),
        ):
            page.goto(f"{base}/{route}")
            _wait_h1(page, title)
            view = page.locator("#view")
            assert view.locator(f'a[href="{link}"]').is_visible()
            assert "vibesynergy_" not in view.inner_text()
            assert _sideways(page) <= 0
            violations = run_axe(page)
            assert not violations, (route, json.dumps(violations, indent=2))
        browser.close()


def test_a_long_sql_table_can_be_reached_and_has_a_name(runtime) -> None:
    """A result that is narrow but long scrolls down in its own box."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        _open(page, base, "#/sql")
        page.locator("#view textarea").first.fill(
            " UNION ALL ".join(f"SELECT {i} AS n" for i in range(90))
        )
        page.locator("#view").get_by_role("button", name="Run", exact=True).click()
        table = page.locator(".sql-table")
        table.wait_for()
        page.wait_for_function("() => document.querySelector('.sql-table').tabIndex === 0")
        assert table.get_attribute("aria-label")
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        browser.close()
