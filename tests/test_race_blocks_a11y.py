"""Mixed-sport seasons in the plan builder (#254), by keyboard only: the races of the season
with their priority or the one VibeSynergy proposes, the question whether to train the other
sport and with which method, and in the preview after Save the race block that does not fit
with its choices; a choice runs the preview again. Axe clean at desktop and phone width, and
in the preview. A throwaway portal with synthetic data."""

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
from test_plan_methods import _method_kb, _workout_kb
from test_race_blocks import _ride_season
from tests_helpers import add_race

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_builder

pytestmark = pytest.mark.integration


def test_race_blocks_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _workout_kb(runtime)
    _method_kb(runtime)
    a_race = _ride_season(runtime)
    stored = plan_builder.chosen_settings(runtime.settings.data_dir)
    prefs.save(
        runtime.settings.data_dir,
        {"language": "nl", "plan_builder": {**stored, "hours_min": 4, "hours_max": 5}},
    )
    add_race(
        runtime.engine,
        "Canal Half",
        a_race - timedelta(weeks=8),
        "B",
        sport="run",
        distance_m=21100.0,
    )
    add_race(
        runtime.engine,
        "Park 10K",
        a_race - timedelta(weeks=12),
        None,
        sport="run",
        distance_m=10000.0,
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()
        # The builder's sections are closed rows (#270): Wedstrijden opens by keyboard.
        open_section(page, "races")

        table = page.locator(".builder-season-races").inner_text()
        assert "Canal Half" in table and "Park 10K" in table
        assert "voorgesteld door VibeSynergy" in table
        box = page.locator("[data-block-sport='run']")
        assert "lopen" in box.inner_text()
        assert (
            box.locator("[name=block_method_run]").input_value() == "friel"
        )  # Friel names itself for running

        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        page.set_viewport_size({"width": 1280, "height": 900})

        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-builder-save')", steps=250
        ), "Save is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.id === 'plan-preview-title'", timeout=60000
        )
        dialog = page.locator("dialog.plan-preview-dialog")
        assert "Raceblokken in een andere sport" in dialog.inner_text()
        assert dialog.locator("[data-preview-choice]").count() >= 3
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)

        # Accept the risk with the keyboard: the preview runs again with that choice.
        assert tab_until(
            page,
            "() => document.activeElement?.dataset?.previewChoice !== undefined"
            " && document.activeElement.textContent.includes('Risico')",
            steps=80,
        ), "the choice is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('[data-preview-status]')?.textContent.includes('keuze')",
            timeout=60000,
        )
        assert page.evaluate("document.activeElement?.id") == "plan-preview-title"
        assert "risico geaccepteerd" in dialog.inner_text()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        page.keyboard.press("Escape")
        assert not errors, errors
        browser.close()
