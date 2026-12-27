"""Build on your recent training (#251), by keyboard only: the one plan form's checkbox "Bouw
verder op je recente training" (in Testweken en startpunt) is reached by Tab, checked by
default, named by its label, and turned off with the space bar, which the group's summary
follows. Axe clean at desktop and phone width. (The preview after Save with the starting
point ("Startpunt") belonged to the former settings form.) A throwaway portal with synthetic
data."""

import json
import os
from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    open_plan_group,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_recent_start import RECENT, _activity, _kb
from test_replan_task import _next_monday, _today

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model

pytestmark = pytest.mark.integration


def _setup(runtime) -> None:
    today = _today(runtime)
    monday = today - timedelta(days=today.weekday())
    start = monday - timedelta(weeks=4)
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=start,
        end=start + timedelta(days=7 * 30 - 1),
        reason="new season",
        author="athlete",
    )
    for n in range(1, 6):
        plan_model.set_week(
            runtime.engine,
            week=n,
            phase="base",
            kind="recovery" if n == 5 else "load",
            hours={"run": 6.0},
            reason="season layer",
            author="athlete",
        )
    for k in range(1, 5):
        _activity(runtime, monday - timedelta(weeks=k, days=-2), "running", 6.0)
    _kb(runtime, RECENT)
    race = _next_monday(today) + timedelta(weeks=15, days=6)
    prefs.save(
        runtime.settings.data_dir,
        {
            "language": "nl",
            "plan_builder": {
                "goal": {"new": {"name": "Hometown Marathon", "date": race.isoformat()}},
                "sport": "run",
                "distance": "marathon",
                "type": "road",
                "hours_min": 4,
                "hours_max": 9,
                "rhythm": "3:1",
                "taper_weeks": 2,
                "strength": False,
                "tests": False,
            },
        },
    )


def test_the_recent_checkbox_and_the_starting_point_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _setup(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for viewport in ({"width": 1280, "height": 900}, {"width": 390, "height": 844}):
            context = browser.new_context(viewport=viewport)
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/planning/builder")
            page.locator("[data-plan-details]").wait_for(timeout=20000)
            open_plan_group(page, "tests")  # the form's groups are closed rows (#270)
            assert tab_until(page, "() => document.activeElement?.name === 'recent'", steps=80), (
                "the recent checkbox is not reached by Tab"
            )
            box = page.get_by_role("checkbox", name="Bouw verder op je recente training")
            assert box.is_checked()
            # Axe on the whole form from its top: scrolled, the sticky header covers a
            # field above the focus, which axe reads as a small target.
            page.evaluate("window.scrollTo(0, 0)")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)

            # Unchecked: the group's summary says it starts from zero.
            box.focus()
            page.keyboard.press("Space")
            assert not box.is_checked()
            line = page.locator("[data-detail-summary='tests']").inner_text()
            assert "begint bij nul" in line, line
            assert not errors, errors
            context.close()
        browser.close()


def test_a_calmer_start_is_offered_with_an_open_complaint_and_is_off(runtime):
    """The athlete decides: the choice shows only while a complaint is open, and is off."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    from vibesynergy.query import journal

    name = "Eerste weken rustiger opbouwen"
    _setup(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.add_init_script(axe_script())
        page = context.new_page()

        def opened():
            page.goto(f"{base}/#/planning/builder")
            page.reload()
            page.locator("[data-plan-details]").wait_for(timeout=20000)
            open_plan_group(page, "tests")
            page.get_by_role("checkbox", name="Bouw verder op je recente training").wait_for()
            return page.get_by_role("checkbox", name=name)

        assert opened().count() == 0
        journal.log_injury(
            runtime.engine, today=_today(runtime), body_part="calf", side="left", pain=3
        )
        box = opened()
        assert not box.is_checked()
        page.evaluate("window.scrollTo(0, 0)")
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        box.focus()
        page.keyboard.press("Space")
        assert box.is_checked()
        if shot := os.environ.get("VS_SHOT"):
            box.scroll_into_view_if_needed()
            page.screenshot(path=f"{shot}-calm.png")
        browser.close()
