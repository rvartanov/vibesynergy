"""Build on your recent training (#251), by keyboard only: the plan builder's checkbox "Bouw
verder op je recente training" is reached by Tab, checked by default and named by its label;
Save shows the preview with the starting point ("Startpunt"), Escape cancels; unchecked, the
preview has no starting point. Axe clean at desktop and phone width. A throwaway portal with
synthetic data."""

import json
from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    open_section,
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


def _open_preview(page) -> str:
    assert tab_until(
        page, "() => document.activeElement?.hasAttribute('data-builder-save')", steps=80
    ), "Save is not reached by Tab"
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.activeElement?.id === 'plan-preview-title'", timeout=20000
    )
    return page.locator("dialog.plan-preview-dialog").inner_text()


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
            page.goto(f"{base}/#/planning/builder/settings")
            page.locator("[data-builder]").wait_for()
            open_section(page, "method")  # the builder's sections are closed rows (#270)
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

            text = _open_preview(page)
            assert "Startpunt" in text and "Laatste 4 weken gemiddeld 6 u" in text, text
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            page.keyboard.press("Escape")
            page.wait_for_function(
                "() => document.activeElement?.hasAttribute('data-builder-save')", timeout=10000
            )

            # Unchecked: the preview has no starting point.
            box.focus()
            page.keyboard.press("Space")
            assert not box.is_checked()
            text = _open_preview(page)
            assert "Startpunt" not in text, text
            page.keyboard.press("Escape")
            assert not errors, errors
            context.close()
        browser.close()
