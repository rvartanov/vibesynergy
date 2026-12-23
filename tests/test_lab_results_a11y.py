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


CSV = """Datum;Bepaling;Uitslag;Eenheid;Referentie
01-09-2026;Ferritine;21,5;ug/l;30 - 400
01-09-2026;Natrium;140;mmol/L;130-150
01-09-2026;Voorbeeldstof X;1,5;mmol/L;
01-09-2026;Kalium;?;mmol/L;
01-09-2026;CRP;< 5;mg/L;< 10
"""


@pytest.mark.parametrize("width", [320, 375, 1280])
def test_results_from_a_file(runtime, width):
    """From a file (#219): read in the browser, checked, saved together, taken back."""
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
        sent: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request",
            lambda r: sent.append(f"{r.url} {r.post_data or ''}") if r.method == "POST" else None,
        )
        page.goto(f"{base}/#/lab")
        page.locator("[data-lab-import]").focus()
        page.keyboard.press("Enter")
        page.get_by_role("heading", name="Uitslagen uit een bestand").wait_for()
        _clean(page, width)

        def choose(text: str, name: str = "person-a.csv") -> None:
            page.locator("[data-lab-import-host] input[type=file]").set_input_files(
                {"name": name, "mimeType": "text/csv", "buffer": text.encode()}
            )

        choose("a;b\n1;2\n")
        page.get_by_role("alert").filter(has_text="Geen uitslagen gevonden").wait_for()
        _clean(page, width)
        choose(CSV)
        page.get_by_role("heading", name="Kijk 5 uitslagen na").wait_for()
        _clean(page, width)
        rows = page.locator("[data-import-row]")
        save = page.locator("[data-import-save]")
        assert page.locator("#lab-import-date").input_value() == "2026-09-01"
        assert "Staat er al" in rows.nth(0).inner_text()
        assert "komt erbij als eigen test" in rows.nth(2).inner_text()
        assert [rows.nth(i).get_by_role("checkbox").is_enabled() for i in range(5)] == [
            False,
            True,
            True,
            False,
            False,
        ]
        assert save.inner_text() == "2 uitslagen opslaan"

        # Fill in what was not clear; the check survives a reload, half-typed input too.
        rows.nth(3).get_by_role("button", name="Invullen: Kalium").focus()
        page.keyboard.press("Enter")
        page.locator("#lab-import-3-value").fill("4,5")
        _clean(page, width)
        page.reload()
        page.locator("#lab-import-3-value").wait_for()
        assert page.locator("#lab-import-3-value").input_value() == "4,5"
        save.click()
        assert page.locator("[data-import-error]").is_visible()
        page.locator("#lab-import-3-value").focus()
        page.keyboard.press("Enter")
        assert save.inner_text() == "3 uitslagen opslaan"
        rows.nth(2).get_by_role("checkbox").uncheck()
        assert save.inner_text() == "2 uitslagen opslaan"
        # Another day: the first one is no longer there already.
        page.locator("#lab-import-date").fill("2026-09-02")
        page.locator("#lab-import-date").dispatch_event("change")
        assert save.inner_text() == "3 uitslagen opslaan"
        rows.nth(0).get_by_role("checkbox").uncheck()
        assert len(lab_results.results(runtime.engine)) == 4
        save.focus()
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="2 uitslagen opgeslagen.").wait_for()
        _clean(page, width)
        assert lab_results.results(runtime.engine, test="potassium")[0]["value"] == 4.5
        assert lab_results.results(runtime.engine, test="sodium")[0]["date"] == "2026-09-02"
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Ongedaan gemaakt.").wait_for()
        assert len(lab_results.results(runtime.engine)) == 4
        assert page.evaluate("Object.keys(sessionStorage).filter(k => k.includes('lab'))") == []

        # Only the chosen results left the browser: no file, no name, no unticked result.
        posted = " ".join(sent)
        assert "Natrium" not in posted and "sodium" in posted
        assert not [w for w in ("person-a", "Voorbeeldstof", "Bepaling") if w in posted]
        assert not errors, errors
        context.close()
        browser.close()


PDF_PAGE = """<style>body{font:12px sans-serif} td,th{padding:4px 24px 4px 0;text-align:left}
sup{font-size:7px}</style><p>person-a &middot; Geboortedatum: 01-01-1990</p>
<p>Datum afname: 01-09-2026</p><table>
<tr><th>Bepaling</th><th>Uitslag</th><th>Eenheid</th><th>Referentiewaarden</th></tr>
<tr><td>Natrium</td><td>140</td><td>mmol/L</td><td>130 - 150</td></tr>
<tr><td>Leukocyten</td><td>5,5</td><td>10<sup>9</sup>/L</td><td>4 - 10</td></tr>
<tr><td>CRP</td><td>&lt; 5</td><td>mg/L</td><td>&lt; 10</td></tr></table>"""


def test_results_from_a_pdf(runtime):
    """A PDF with text is read in the browser; one without text is named a scan."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        maker = browser.new_page()
        maker.set_content(PDF_PAGE)
        report = maker.pdf()
        maker.set_content("<svg width=99 height=99><rect width=99 height=99 /></svg>")
        scan = maker.pdf()
        page = browser.new_page()
        errors: list[str] = []
        posts: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        page.goto(f"{base}/#/lab")
        page.locator("[data-lab-import]").click()
        file = page.locator("[data-lab-import-host] input[type=file]")
        file.set_input_files({"name": "a.pdf", "mimeType": "application/pdf", "buffer": scan})
        page.get_by_role("alert").filter(has_text="waarschijnlijk is het een scan").wait_for()
        file.set_input_files({"name": "a.pdf", "mimeType": "application/pdf", "buffer": report})
        page.get_by_role("heading", name="Kijk 3 uitslagen na").wait_for()
        assert page.locator("#lab-import-date").input_value() == "2026-09-01"
        rows = [r.inner_text() for r in page.locator("[data-import-row]").all()]
        assert "140 mmol/L" in rows[0] and "Referentie 130" in rows[0]
        assert "5,5 10^9/L" in rows[1]
        assert "Geen exact getal" in rows[2]
        assert not [p for p in posts if "lab" in p]
        page.locator("[data-import-save]").click()
        page.locator("[data-lab-status]", has_text="2 uitslagen opgeslagen.").wait_for()
        assert [r["value"] for r in lab_results.results(runtime.engine)] == [140, 5.5]
        assert not errors, errors
        browser.close()
