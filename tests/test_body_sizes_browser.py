"""Girths and skinfolds (#955) on Health → Body and in quick add, in a browser: add, change,
delete and undo with an explicit Save, a chart per line, unsaved input offered back. Axe clean
and no sideways scroll at 320, 375 and 1280 px, in Dutch. Made-up values only."""

import json
from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import body_sizes, release_news

pytestmark = pytest.mark.integration

WAIST = "body.girth.waist"
THIGH = "body.girth.thigh"
FOLDS = ("triceps", "subscapular", "abdominal", "front_thigh")


def _clean(page, width: int) -> None:
    layout_settled(page, width)
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


@pytest.fixture
def opened(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    release_news.news(runtime.engine)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        errors: list[str] = []

        def visit(width: int = 375, at: str = "#/body"):
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(f"{base}/{at}")
            return page

        yield visit
        assert not errors, errors
        browser.close()


def _seed(rt) -> None:
    today = today_in(rt.settings.timezone)
    for days, waist, fold in ((60, 86, 10), (30, 85, 9.5), (1, 84, 9)):
        values = {WAIST: waist, THIGH: 56.5, **{f"body.skinfold.{s}": fold for s in FOLDS}}
        body_sizes.save(rt, day=str(today - timedelta(days=days)), clock=None, values=values)


@pytest.mark.parametrize("width", [320, 375, 1280])
def test_lines_chart_and_form(runtime, opened, width) -> None:
    _seed(runtime)
    page = opened(width)
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary", has_text="Taille 84,0 cm").first.focus()
    page.keyboard.press("Enter")
    row.locator(".sizes-chart svg, .sizes-chart canvas").first.wait_for(timeout=20000)
    assert row.locator("form").is_hidden()
    lines = row.locator("[data-sizes-line]")
    assert lines.count() == 3
    assert "-1,0 sinds" in lines.first.inner_text().replace("\u2212", "-")
    assert "som van 4" in lines.last.inner_text() and "36,0 mm" in lines.last.inner_text()
    lines.last.focus()
    page.keyboard.press("Enter")
    assert row.locator('[data-sizes-line="sum"][aria-pressed="true"]').count() == 1
    assert "som van 4" in row.locator(".sizes-chart").get_attribute("aria-label")
    _clean(page, width)
    row.locator("[data-sizes-all]").click()
    assert row.locator("[data-sizes-entry]").count() == 3
    _clean(page, width)
    row.locator("[data-sizes-add]").click()
    assert row.locator("#sizes-girth-waist").get_attribute("placeholder") == "84"
    row.locator(".sizes-others summary").first.click()
    _clean(page, width)


def test_add_change_delete_and_undo(runtime, opened) -> None:
    page = opened()
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary", has_text="Nog niets gemeten").first.click()
    _clean(page, 375)
    row.locator("[data-sizes-add]").click()
    save = row.locator("form [type=submit]")
    save.click()
    row.locator("[data-sizes-error]", has_text="minstens één plek").wait_for()
    row.locator("#sizes-girth-waist").fill("veel")
    save.click()
    row.locator(
        "[data-sizes-error]", has_text="Taille: vul een getal in van 5,0 cm tot 300,0 cm."
    ).wait_for()
    row.locator("#sizes-girth-waist").fill("84,5")
    save.click()
    status = row.locator("[data-sizes-status]")
    status.get_by_text("Opgeslagen.").wait_for()
    assert row.locator("form").is_hidden()
    assert "Taille 84,5 cm" in row.locator("summary").first.inner_text()

    def values():
        return [e["values"] for e in body_sizes.entries(runtime.engine)]

    assert values() == [{WAIST: 84.5}]
    row.locator("[data-sizes-all]").click()
    row.locator("[data-sizes-edit]").click()
    assert row.locator("#sizes-girth-waist").input_value() == "84,5"
    row.locator("#sizes-girth-waist").fill("83")
    row.locator("#sizes-skinfold-triceps").fill("8,5")
    save.click()
    status.get_by_text("Opgeslagen.").wait_for()
    assert values() == [{WAIST: 83, "body.skinfold.triceps": 8.5}]
    row.locator("[data-sizes-undo]").click()
    status.get_by_text("Ongedaan gemaakt.").wait_for()
    assert values() == [{WAIST: 84.5}]

    row.locator("[data-sizes-delete]").click()
    assert len(values()) == 1
    row.locator("[data-sizes-delete]").click()
    status.get_by_text("Verwijderd.").wait_for()
    assert values() == []
    row.locator("[data-sizes-undo]").click()
    status.get_by_text("Ongedaan gemaakt.").wait_for()
    assert values() == [{WAIST: 84.5}]


def test_typed_input_comes_back_after_a_reload_until_it_is_saved(runtime, opened) -> None:
    _seed(runtime)
    page = opened()
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary").first.click()
    row.locator("[data-sizes-all]").click()
    row.locator("[data-sizes-edit]").first.click()
    row.locator("#sizes-girth-waist").fill("83,2")
    page.reload()
    page.get_by_role("button", name="Terugzetten").click()
    assert row.locator("#sizes-girth-waist").input_value() == "83,2"
    assert row.locator("form h3").inner_text() == "Meting wijzigen"
    yesterday = today_in(runtime.settings.timezone) - timedelta(days=1)
    assert f"{yesterday:%d-%m-%Y}" in row.locator('[data-day-shown="date"]').inner_text()
    row.locator("form [type=submit]").click()
    row.locator("[data-sizes-status]", has_text="Opgeslagen.").wait_for()
    entries = body_sizes.entries(runtime.engine)
    assert len(entries) == 3 and entries[-1]["values"][WAIST] == 83.2
    page.reload()
    row.locator("summary", has_text="83,2").first.wait_for()
    assert page.get_by_role("button", name="Terugzetten").count() == 0


def test_a_kept_change_of_a_deleted_entry_asks_before_it_becomes_a_new_one(runtime, opened):
    _seed(runtime)
    page = opened()
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary").first.click()
    row.locator("[data-sizes-all]").click()
    edit = row.locator("[data-sizes-entry]").first
    ident = edit.get_attribute("data-sizes-entry")
    edit.locator("[data-sizes-edit]").click()
    row.locator("#sizes-girth-waist").fill("83,2")
    body_sizes.remove(runtime, ident)
    page.reload()
    page.get_by_role("button", name="Terugzetten").click()
    row.locator("form [type=submit]").click()
    row.locator("[data-sizes-error]", has_text="Deze meting is verwijderd").wait_for()
    assert len(body_sizes.entries(runtime.engine)) == 2
    assert row.locator("form h3").inner_text() == "Meting toevoegen"
    row.locator("form [type=submit]").click()
    row.locator("[data-sizes-status]", has_text="Opgeslagen.").wait_for()
    assert len(body_sizes.entries(runtime.engine)) == 3


def test_quick_add_has_girths_too(runtime, opened) -> None:
    page = opened(at="#/schedule?view=month")
    page.locator(".quick-add").click()
    dialog = page.locator("dialog.quick-dialog[open]")
    dialog.locator('[data-quick="measure"]').click()
    dialog.locator('[name="quick_kind"][value="sizes"]').check(force=True)
    dialog.locator("#quick-girth-waist").fill("84")
    _clean(page, 375)
    dialog.locator('form [type="submit"]').click()
    dialog.locator("[data-quick-said]", has_text="Taille 84,0 cm").wait_for()
    assert len(body_sizes.entries(runtime.engine)) == 1
    dialog.locator("[data-quick-undo]").click()
    dialog.locator("[data-quick-said]", has_text="Weer weggehaald.").wait_for()
    assert body_sizes.entries(runtime.engine) == []


def test_inches_for_a_region_that_uses_them(runtime, opened) -> None:
    prefs.save(runtime.settings.data_dir, {"language": "en", "localisation": {"region": "us"}})
    page = opened()
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary").first.click()
    row.locator("[data-sizes-add]").click()
    row.locator("#sizes-girth-waist").fill("33")
    row.locator("form [type=submit]").click()
    row.locator("summary", has_text="33.0 in").first.wait_for()
    assert body_sizes.entries(runtime.engine)[0]["values"][WAIST] == 83.82


def test_quick_add_over_the_page_shows_there(runtime, opened) -> None:
    page = opened()
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary", has_text="Nog niets gemeten").first.wait_for()
    page.locator(".quick-add").click()
    dialog = page.locator("dialog.quick-dialog[open]")
    dialog.locator('[data-quick="measure"]').click()
    dialog.locator('[name="quick_kind"][value="sizes"]').check(force=True)
    dialog.locator("#quick-girth-waist").fill("80")
    dialog.locator('form [type="submit"]').click()
    row.locator("summary", has_text="Taille 80,0 cm").first.wait_for()


def test_leaving_during_save_does_not_offer_it_again(runtime, opened) -> None:
    page = opened()
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary").first.click()
    row.locator("[data-sizes-add]").click()
    row.locator("#sizes-girth-waist").fill("84")

    def slow(route):
        page.wait_for_timeout(1000)
        route.continue_()

    page.route("**/api/manual/sizes", slow)
    row.locator("form [type=submit]").click()
    page.evaluate("location.hash = '#/injuries'")
    page.get_by_role("heading", level=1, name="Klachten").wait_for()
    page.wait_for_timeout(1500)
    page.evaluate("location.hash = '#/body'")
    row.locator("summary", has_text="Taille 84,0 cm").first.wait_for()
    assert page.get_by_role("button", name="Terugzetten").count() == 0


def test_a_tap_before_the_form_has_loaded_is_not_lost(runtime, opened) -> None:
    page = opened(at="#/settings")
    page.get_by_role("heading", level=1).first.wait_for()

    def slow(route):
        page.wait_for_timeout(1500)
        route.continue_()

    page.route("**/calendar_item.js*", slow)
    page.goto(page.url.split("#")[0] + "?again=1#/body")
    row = page.locator('[data-body-row="sizes"]')
    row.locator("summary").first.click()
    row.locator("[data-sizes-add]").click()
    row.locator("#sizes-girth-waist").fill("84", timeout=5000)
