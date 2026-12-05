"""Training methods in the plan builder (#252, #253), by keyboard only: the methods on offer
fit the sport and distance; only the chosen method has a card, closed, right under the
choice; it opens with the keyboard; choosing another method swaps the card for the new one,
closed again, keeps focus on the choice, fills in the new method's defaults and greys out
what it excludes, with the reason; the choices have their one-line help from the knowledge
base. Axe clean at desktop and phone width, and in the preview after Save. A throwaway
portal with synthetic data."""

import json

import pytest
from browser_helpers import (
    axe_script,
    open_section,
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


def test_method_cards_by_keyboard(runtime):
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
        page.locator("[data-builder]").wait_for()
        # The builder's sections are closed rows (#270), one open at a time (#334): Uren en
        # ritme for the taper's help line, then Methode by keyboard.
        open_section(page, "hours")
        assert page.locator("#help-taper").inner_text().startswith("Taperweken")
        open_section(page, "method")

        options = page.locator("[name=method] option")
        ids = [options.nth(i).get_attribute("value") for i in range(options.count())]
        # Marathon: the running methods are offered, the swim and bike methods are not.
        assert {"friel", "daniels", "hansons", "pfitzinger"} <= set(ids), ids
        assert "css" not in ids and "coggan" not in ids

        # One card only: the chosen method's, closed, right under the choice.
        cards = page.locator("[data-method-card]")
        assert cards.count() == 1
        assert cards.get_attribute("data-method-card") == "friel"
        assert cards.get_attribute("open") is None
        assert page.locator(".method-field > [data-method-card='friel']").count() == 1

        # The next stop after the choice is the card, and Enter opens it.
        page.locator("[name=method]").focus()
        page.keyboard.press("Tab")
        assert page.evaluate(
            "() => document.activeElement?.tagName === 'SUMMARY'"
            " && document.activeElement.closest('[data-method-card=\"friel\"]') !== null"
        ), "the card is not the next Tab stop after the method"
        assert "Friel" in page.locator("[data-method-card='friel'] summary").inner_text()
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('[data-method-card=\"friel\"]').open", timeout=5000
        )
        friel = page.locator("[data-method-card='friel']").inner_text()
        assert "Kernprincipes" in friel and "Bronnen" in friel and "Voordelen" in friel

        # Choose Hansons with the keyboard: the card swaps to Hansons, closed; its defaults
        # come in, tests and doubles are greyed out with the reason.
        method = page.locator("[name=method]")
        method.focus()
        for _ in range(len(ids)):
            if method.input_value() == "hansons":
                break
            page.keyboard.press("ArrowDown")
            page.wait_for_function("() => document.activeElement?.name === 'method'", timeout=5000)
            method = page.locator("[name=method]")
        assert method.input_value() == "hansons"
        page.wait_for_function(
            "() => document.querySelector('[name=tests]')?.disabled", timeout=5000
        )
        assert not page.locator("[name=tests]").is_checked()
        assert "Past niet bij" in page.locator("label:has([name=tests])").inner_text()
        assert page.evaluate("() => document.activeElement?.name") == "method"
        cards = page.locator("[data-method-card]")
        assert cards.count() == 1
        assert cards.get_attribute("data-method-card") == "hansons"
        assert cards.get_attribute("open") is None
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('[data-method-card=\"hansons\"]').open", timeout=5000
        )

        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        page.set_viewport_size({"width": 1280, "height": 900})

        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-builder-save')", steps=200
        ), "Save is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.id === 'plan-preview-title'", timeout=30000
        )
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        page.keyboard.press("Escape")
        assert not errors, errors
        browser.close()
