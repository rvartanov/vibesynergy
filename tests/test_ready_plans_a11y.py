"""Ready-made plans in the browser (#430): choose, preview, put in the calendar, remove, at
phone widths, axe clean and nothing sideways. A throwaway portal with synthetic data."""

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("width", [375, 320])
def test_ready_plan_from_choice_to_calendar_and_back(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def clean() -> None:
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"

        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-ready] > summary").click()
        page.locator("input[name='ready-plan']").first.wait_for(timeout=20000)

        # Two training days: every plan is greyed with its reason.
        for day in (5, 6):
            page.locator(f"[data-ready-form] input[name='days'][value='{day}']").uncheck()
        page.wait_for_function(
            "() => [...document.querySelectorAll(\"input[name='ready-plan']\")]"
            ".every(e => e.disabled)"
        )
        assert "trainingsdagen" in page.locator("[data-ready-list]").inner_text()
        clean()
        for day in (5, 6):
            page.locator(f"[data-ready-form] input[name='days'][value='{day}']").check()
        plan = page.locator("input[name='ready-plan'][value='run-10k']:not([disabled])")
        plan.wait_for()
        # Picked while the answer to an earlier change is on its way: the choice stays.
        with page.expect_response("**/plan/ready?*"):
            page.evaluate(
                "() => { document.querySelector(\"[data-ready-form] input[name='days']\")"
                ".dispatchEvent(new Event('change', { bubbles: true }));"
                " document.querySelector(\"input[value='run-10k']\").click(); }"
            )
        page.wait_for_timeout(100)
        assert plan.is_checked()

        page.locator("[data-ready-form] button[type=submit]").click()
        page.locator("[data-ready-apply]").wait_for()
        assert page.locator(".ready-week").count() == 10
        clean()
        assert plan_model.current_plan_id(runtime.engine) is None

        page.locator("[data-ready-apply]").click()
        page.locator("[data-ready-remove]").wait_for()
        clean()
        assert plan_model.current_plan_id(runtime.engine) == "ready-run-10k"
        page.locator("[data-ready-remove]").click()
        page.locator("[data-ready-remove]").wait_for(state="detached")
        assert not errors, errors
        context.close()
        browser.close()
