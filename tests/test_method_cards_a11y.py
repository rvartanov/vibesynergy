"""Training methods in the one plan form (#252, #253, #433), by keyboard only: the methods
on offer fit the sport and distance (the others are greyed, with the reason), the Methode
group opens with the keyboard, a method is chosen with the space bar and keeps the focus,
and the choices have their one-line help from the knowledge base (the taper's, in Ritme en
afbouw). Axe clean at desktop and phone width. (The closed card under the choice, the
method's defaults and the greyed tick belonged to the former settings form.) A throwaway
portal with synthetic data."""

import json

import pytest
from browser_helpers import (
    axe_script,
    open_plan_group,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_plan_methods import _help_kb, _method_kb, _workout_kb
from test_replan_task import _season

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration


def test_methods_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    _workout_kb(runtime)
    _method_kb(runtime)
    _help_kb(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)
        # The groups are closed rows (#270), one open at a time (#334): Ritme en afbouw for
        # the taper's help line, then Methode by keyboard.
        open_plan_group(page, "rhythm")
        assert page.locator("#help-taper").inner_text().startswith("Taperweken")
        open_plan_group(page, "method")

        chips = page.locator("[data-fn-field='method'] [data-chip-value]")
        greyed = chips.evaluate_all(
            "els => Object.fromEntries(els.map(e =>"
            " [e.dataset.chipValue, e.getAttribute('aria-disabled') === 'true']))"
        )
        # Marathon: the running methods are offered, the swim and bike methods are greyed
        # with their reason (on the option).
        for fits in ("friel", "daniels", "hansons", "pfitzinger"):
            assert greyed[fits] is False, greyed
        for no in ("css", "coggan"):
            assert greyed[no] is True, greyed

        # Choose Hansons with the keyboard: it is the one pressed, focus stays on it.
        assert tab_until(
            page, "() => document.activeElement?.dataset?.chipValue === 'hansons'", steps=60
        ), "Hansons is not reached by Tab"
        page.keyboard.press("Space")
        page.wait_for_function(
            "() => document.activeElement?.dataset?.chipValue === 'hansons'"
            " && document.activeElement.getAttribute('aria-pressed') === 'true'",
            timeout=5000,
        )
        pressed = page.locator("[data-fn-field='method'] [aria-pressed='true']")
        assert pressed.count() == 1

        page.evaluate("() => Promise.all(document.getAnimations().map((a) => a.finished))")
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        assert not errors, errors
        browser.close()
