"""An exercise's pictures in its explanation (#300 part 2), at 390 px in a phone-sized Chrome.

The two test picture sets (stick figures drawn for the tests, tests/fixtures/exercise_sets)
stand in for an installed set. A strength session on a fixed day; its goblet squat opens to
the explanation with both pictures: loaded from the portal itself, with alt text, in a fixed
square on light paper in light and dark, the credit line with the licence below, nothing
pushed sideways, axe clean. Settings → System offers the choice between the two sets and
"No pictures", and the choice saves at once. Synthetic data only; the day is fixed."""

from __future__ import annotations

from pathlib import Path

import pytest
from browser_helpers import (
    AXE_TAGS,
    PLAN_SHEET,
    axe_script,
    open_plan_workout,
    portal_server,
    require_browser,
)
from test_exercise_info_browser import AXE, DAY, PHONE, WIDTH, _plan, _tap

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import exercise_pictures

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent / "fixtures" / "exercise_sets"
LOADED = """(row) => [...row.querySelectorAll('img.exercise-picture')].map((img) => ({
  done: img.complete && img.naturalWidth > 0, alt: img.alt,
  src: new URL(img.src).origin === location.origin,
  w: img.parentElement.getBoundingClientRect().width,
  h: img.parentElement.getBoundingClientRect().height,
  paper: getComputedStyle(img.parentElement).backgroundColor,
}))"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_an_exercise_shows_its_pictures_on_a_phone(runtime, monkeypatch, scheme) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    monkeypatch.setattr(exercise_pictures, "ROOT", FIXTURES)
    _plan(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl", "exercise_pictures": "test-line"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(
            viewport=PHONE, is_mobile=True, has_touch=True, color_scheme=scheme
        )
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/schedule?view=week&list=1&date={DAY.isoformat()}")
        strength = open_plan_workout(page, '[data-exercise-code="SQUAT/GOBLET_SQUAT"]')
        row = strength.locator("details.exercise-info").first
        # Closed, the row already shows a symbol for its explanation and for its pictures.
        marks = row.locator(":scope > summary [data-exercise-marks]")
        marks.locator("[data-mark=pictures]").wait_for(state="attached", timeout=10000)
        assert marks.locator("[data-mark=explain]").count() == 1
        assert "Afbeeldingen" in marks.inner_text()
        # Dozens of rows can be closed on a page: their pictures are not fetched yet.
        assert page.locator("img.exercise-picture").count() > 0
        assert page.locator("img.exercise-picture[src]").count() == 0
        _tap(row.locator(":scope > summary"))
        figure = row.locator("figure.exercise-pictures")
        figure.wait_for(timeout=10000)
        figure.evaluate("(el) => el.scrollIntoView({block: 'center', behavior: 'instant'})")
        # Pictures load when the row opens: wait for this row's.
        row.evaluate(
            "(row) => Promise.all([...row.querySelectorAll('img.exercise-picture')]"
            ".map((i) => i.complete && i.naturalWidth > 0 ? null"
            " : new Promise((ok) => i.addEventListener('load', ok, {once: true}))))"
        )
        shown = row.evaluate(LOADED)
        assert len(shown) == 2, shown
        assert [p["alt"] for p in shown] == [
            "Rechtop staan met het gewicht voor de borst",
            "Diep gezakt, knieën boven de tenen",
        ]
        for picture in shown:
            assert picture["done"] and picture["src"]
            assert abs(picture["w"] - picture["h"]) < 1 and picture["w"] > 80, picture
            assert picture["paper"] == "rgb(255, 255, 255)", picture  # light paper, also dark
        caption = figure.locator("figcaption").inner_text()
        assert caption.startswith("Afbeeldingen: Test drawings") and "CC0 1.0" in caption
        # The cue stays first; the pictures come before the steps.
        assert row.locator("[data-exercise-body]").inner_text().startswith("Let op:")
        assert page.evaluate(WIDTH) == PHONE["width"]
        violations = page.evaluate(AXE, [PLAN_SHEET, AXE_TAGS])
        assert violations == [], violations

        # A row of an exercise this set has no picture for shows no empty box, and no
        # pictures symbol.
        other = strength.locator("details.exercise-info").nth(2)
        assert other.locator(":scope > summary [data-mark=pictures]").count() == 0
        assert other.locator(":scope > summary [data-mark=explain]").count() == 1
        _tap(other.locator(":scope > summary"))
        other.locator(".exercise-cue").wait_for(timeout=10000)
        assert other.locator("figure, img").count() == 0
        assert errors == []
        browser.close()


def test_settings_offers_the_picture_sets_and_saves_at_once(runtime, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    monkeypatch.setattr(exercise_pictures, "ROOT", FIXTURES)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/settings/system")
        section = page.locator("[data-exercise-pictures]")
        section.wait_for(timeout=15000)
        choice = section.locator("select[name=exercise_pictures]")
        assert choice.input_value() == "test-dots"  # the first installed set by default
        labels = choice.locator("option").all_inner_texts()
        assert labels == [
            "Test dot drawings (CC BY 4.0)",
            "Test line drawings (CC0 1.0)",
            "No pictures",
        ]
        fill = section.locator("input[name=exercise_pictures_fill]")
        assert fill.is_checked() and not fill.is_disabled()  # gaps filled by default
        fill.uncheck()
        page.wait_for_function(
            "() => document.querySelector('[data-exercise-pictures-status]')"
            ".textContent === 'Saved.'",
            timeout=10000,
        )
        assert prefs.load(runtime.settings.data_dir)["exercise_pictures_fill"] is False
        page.evaluate("document.querySelector('[data-exercise-pictures-status]').textContent = ''")
        choice.select_option("none")
        assert fill.is_disabled()
        page.wait_for_function(
            "() => document.querySelector('[data-exercise-pictures-status]')"
            ".textContent === 'Saved.'",
            timeout=10000,
        )
        assert prefs.load(runtime.settings.data_dir)["exercise_pictures"] == "none"
        assert page.evaluate(WIDTH) == PHONE["width"]
        violations = page.evaluate(AXE, ["[data-exercise-pictures]", AXE_TAGS])
        assert violations == [], violations
        assert errors == []
        browser.close()


def test_settings_shows_no_choice_with_one_set(runtime, monkeypatch, tmp_path) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    root = tmp_path / "sets"
    root.mkdir()
    (root / "test-line").symlink_to(FIXTURES / "test-line", target_is_directory=True)
    monkeypatch.setattr(exercise_pictures, "ROOT", root)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport=PHONE).new_page()
        page.goto(f"{base}/#/settings/system")
        page.locator("[data-about-host] [data-about]").wait_for(timeout=15000)
        page.wait_for_load_state("networkidle")
        assert page.locator("[data-exercise-pictures]").count() == 0
        browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_shipped_picture_shows_on_a_phone(runtime, scheme) -> None:
    """The real Workout Guide drawing of the goblet squat (no test set): loaded, legible on
    its paper in light and dark, credited with its licence, nothing pushed sideways."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _plan(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(
            viewport=PHONE, is_mobile=True, has_touch=True, color_scheme=scheme
        )
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/schedule?view=week&list=1&date={DAY.isoformat()}")
        strength = open_plan_workout(page, '[data-exercise-code="SQUAT/GOBLET_SQUAT"]')
        row = strength.locator("details.exercise-info").first
        _tap(row.locator(":scope > summary"))
        figure = row.locator("figure.exercise-pictures")
        figure.wait_for(timeout=10000)
        figure.evaluate("(el) => el.scrollIntoView({block: 'center', behavior: 'instant'})")
        # Pictures load when the row opens: wait for this row's.
        row.evaluate(
            "(row) => Promise.all([...row.querySelectorAll('img.exercise-picture')]"
            ".map((i) => i.complete && i.naturalWidth > 0 ? null"
            " : new Promise((ok) => i.addEventListener('load', ok, {once: true}))))"
        )
        shown = row.evaluate(LOADED)
        assert [p["alt"] for p in shown] == [
            "Standing tall with a dumbbell at the chest",
            "Squatting deep with the weight at the chest, knees over the toes",
        ]
        for picture in shown:
            assert picture["done"] and picture["src"]
            assert abs(picture["w"] - picture["h"]) < 1 and picture["w"] > 80, picture
            assert picture["paper"] == "rgb(255, 255, 255)", picture
        caption = figure.locator("figcaption").inner_text()
        assert "Bryl Lim, Workout Guide" in caption and "CC BY-SA 4.0" in caption
        link = figure.locator("figcaption a")
        assert link.get_attribute("href") == "https://creativecommons.org/licenses/by-sa/4.0/"
        assert page.evaluate(WIDTH) == PHONE["width"]
        violations = page.evaluate(AXE, [PLAN_SHEET, AXE_TAGS])
        assert violations == [], violations
        assert errors == []
        browser.close()
