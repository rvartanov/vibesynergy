"""Health → Lab results (#219) in the browser, by keyboard: add with an explicit Save, the
out-of-range icon with its name, the history with its chart, change, delete with one
question and undo, and unsaved input offered back. Axe clean and no sideways scroll at
320, 375 and 1280 px, in Dutch. Synthetic values only."""

import json
from datetime import date

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import lab_results

pytestmark = pytest.mark.integration


def _seed(engine) -> None:
    today = date(2026, 9, 30)
    for month, value in ((3, 45.0), (6, 38.0), (9, 21.5)):
        lab_results.add(
            engine,
            day=date(2026, month, 1),
            test="ferritin",
            value=value,
            ref_low=30,
            ref_high=400,
            author="portal",
            today=today,
        )
    lab_results.add(
        engine,
        day=date(2026, 9, 1),
        test="A made-up marker with a rather long name",
        value=1.25,
        unit="mmol/L",
        note="synthetic",
        author="portal",
        today=today,
    )


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


@pytest.mark.parametrize("width", [320, 375, 1280])
def test_lab_results_by_keyboard(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime.engine)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/lab")
        page.get_by_role("heading", level=1, name="Labuitslagen").wait_for()
        rows = page.locator("[data-lab-row]")
        rows.first.wait_for()
        # The test outside its range comes first, with a named icon.
        assert rows.count() == 2
        assert "Ferritine" in rows.first.locator("summary").inner_text()
        assert rows.first.get_by_role("img", name="Onder de referentiewaarden").count() >= 1
        assert "01-09-2026" in rows.first.locator("summary").inner_text()
        _clean(page, width)

        rows.first.locator("summary").focus()
        page.keyboard.press("Enter")
        rows.first.locator("[data-lab-chart] svg").wait_for(timeout=20000)
        _clean(page, width)

        # Add by keyboard; nothing is stored before Save.
        page.locator("[data-lab-add]").focus()
        page.keyboard.press("Enter")
        page.locator("#lab-test").select_option("vitamin_d")
        assert page.locator("#lab-unit").input_value() == "nmol/L"
        page.locator("#lab-value").fill("62,5")
        _clean(page, width)
        assert len(lab_results.results(runtime.engine)) == 4
        page.locator("#lab-result [type=submit]").focus()
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Opgeslagen.").wait_for()
        assert page.locator("[data-lab-form-card]").is_hidden()
        assert lab_results.results(runtime.engine, test="vitamin_d")[0]["value"] == 62.5

        # Change one, then delete it (asked once) and undo.
        entry = rows.filter(has_text="Ferritine").locator("[data-lab-entry]").first
        if not rows.filter(has_text="Ferritine").evaluate("el => el.open"):
            rows.filter(has_text="Ferritine").locator("summary").click()
        entry.locator("[data-lab-edit]").click()
        assert page.locator("#lab-value").input_value() == "21,5"
        page.locator("#lab-value").fill("abc")
        page.locator("#lab-result [type=submit]").click()
        assert page.locator("[data-lab-error]").is_visible()
        _clean(page, width)
        page.locator("#lab-value").fill("33")
        page.locator("#lab-result [type=submit]").click()
        page.locator("[data-lab-status]", has_text="Opgeslagen.").wait_for()
        delete = entry.locator("[data-lab-delete]")
        delete.focus()
        page.keyboard.press("Enter")
        assert delete.inner_text() == "Echt verwijderen?"
        assert len(lab_results.results(runtime.engine, test="ferritin")) == 3
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Verwijderd.").wait_for()
        assert len(lab_results.results(runtime.engine, test="ferritin")) == 2
        _clean(page, width)
        page.locator("[data-lab-undo]").focus()
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Ongedaan gemaakt.").wait_for()
        assert len(lab_results.results(runtime.engine, test="ferritin")) == 3

        # What you type survives a reload: offered back, restored on request.
        page.locator("[data-lab-add]").click()
        page.locator("#lab-value").fill("7")
        page.reload()
        restore = page.get_by_role("button", name="Terugzetten")
        restore.wait_for()
        _clean(page, width)
        restore.click()
        assert page.locator("#lab-value").input_value() == "7"

        assert not errors, errors
        context.close()
        browser.close()
