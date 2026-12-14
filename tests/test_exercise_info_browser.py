"""A workout's exercises open to their explanation (#300), at 390 px in a phone-sized Chrome.

Two planned sessions (a strength and a core session from the workout method) on a fixed day in
the calendar's week list; a tap on one opens it in the item sheet (#424 phase d2). Each
exercise row shows, closed, a symbol for its explanation (and for pictures when there are
any), and opens in place to its explanation from the exercise library, one open at a time
per workout, by tap and by keyboard; the explanation pushes nothing sideways; axe finds no
WCAG 2.2 AA violation in the open workout. Synthetic
data only; the day is fixed, never today."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest
from browser_helpers import (
    AXE_TAGS,
    PLAN_SHEET,
    axe_script,
    open_plan_workout,
    portal_server,
    require_browser,
)

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model, workout_library, workout_method

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}
SHOTS = os.environ.get("VS_SHOTS")
DAY = date(2030, 6, 12)  # a Wednesday, far from any real date

OPEN = """(name) => [...document.querySelectorAll('details.exercise-info')]
  .filter((d) => d.getAttribute('name') === name && d.open).length"""
WIDTH = "() => document.documentElement.scrollWidth"
AXE = """async ([selector, tags]) => {
  const root = document.querySelector(selector);
  const result = await axe.run(root, {runOnly: {type: 'tag', values: tags}});
  return result.violations.map((v) => ({
    id: v.id, help: v.help, nodes: v.nodes.map((n) => n.html.slice(0, 160)),
  }));
}"""


def _plan(rt) -> None:
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=DAY - timedelta(days=2),
        end=DAY + timedelta(days=60),
        reason="new season",
        author="athlete",
    )
    method = workout_method.load(rt.engine)
    for template, sport, slot in (
        ("strength_aa", "WeightTraining", "strength"),
        ("core_hip_stability", "WeightTraining", "core"),
    ):
        built = workout_library.render(template, "nl", method)
        plan_model.set_session(
            rt.engine,
            session_id=None,
            day=DAY,
            name=built["name"],
            sport=sport,
            slot=slot,
            description=built["text"],
            reason="r",
            author="athlete",
        )


def _tap(row) -> None:
    """Tap a row in the middle of the screen, clear of the calendar's sticky week strip."""
    row.evaluate("(el) => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    row.tap()


def test_an_exercise_opens_to_its_explanation_on_a_phone(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _plan(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/schedule?view=week&list=1&date={DAY.isoformat()}")
        openers = page.locator("#view [data-item-open^='plan:']")
        openers.first.wait_for(timeout=15000)
        assert openers.count() == 2
        assert page.evaluate(WIDTH) == PHONE["width"]

        # The strength session: open the workout in its sheet, then its first exercise.
        code = '[data-exercise-code="{}"]'.format
        strength = open_plan_workout(page, code("SQUAT/GOBLET_SQUAT"))
        rows = strength.locator("details.exercise-info")
        assert rows.count() == 8
        group = rows.first.get_attribute("name")
        # Closed, a row shows the exercise, what to do, and a symbol for its explanation.
        first = rows.nth(0).locator(":scope > summary")
        assert first.locator(".exercise-name").inner_text() == "Goblet squat"
        assert first.locator(".exercise-dose").inner_text().strip()
        page.wait_for_function(
            "() => [...document.querySelectorAll('.item-sheet details.exercise-info')]"
            ".every((d) => d.querySelector('[data-mark=explain]'))",
            timeout=10000,
        )
        assert "Uitleg" in first.locator("[data-exercise-marks]").inner_text()
        # The warm-up is a plain numbered line, without a symbol.
        assert strength.locator(".exercise-card.is-plain [data-exercise-marks]").count() == 0
        if SHOTS:
            strength.locator(".workout-exercises").evaluate(
                "(el) => el.scrollIntoView({block: 'start', behavior: 'instant'})"
            )
            page.screenshot(path=f"{SHOTS}/strength-workout-closed.png")
        _tap(first)
        body = rows.nth(0).locator("[data-exercise-body]")
        body.locator(".exercise-cue").wait_for(timeout=10000)
        assert body.inner_text().startswith("Let op:")
        assert "Zo doe je het" in body.inner_text() and "Lichter" in body.inner_text()
        if SHOTS:
            first.evaluate("(el) => el.scrollIntoView({block: 'start', behavior: 'instant'})")
            page.screenshot(path=f"{SHOTS}/strength-workout-open.png")
        assert page.evaluate(WIDTH) == PHONE["width"]

        # Another row closes the first: one open at a time within the workout.
        _tap(rows.nth(2).locator(":scope > summary"))
        rows.nth(2).locator(".exercise-cue").wait_for(timeout=10000)
        assert "Roemeense deadlift" in rows.nth(2).inner_text()
        assert page.evaluate(OPEN, group) == 1
        assert not rows.nth(0).evaluate("(d) => d.open")

        # Keyboard: Enter on a focused row opens it; the summary is a button-like control.
        summary = rows.nth(4).locator(":scope > summary")
        summary.focus()
        page.keyboard.press("Enter")
        rows.nth(4).locator(".exercise-cue").wait_for(timeout=10000)
        assert rows.nth(4).evaluate("(d) => d.open")
        assert page.evaluate(OPEN, group) == 1

        # axe on the open workout, with an explanation open.
        violations = page.evaluate(AXE, [PLAN_SHEET, AXE_TAGS])
        assert violations == [], violations
        strength.locator("[data-item-close]").click()
        page.locator("dialog.item-sheet").wait_for(state="detached")

        # The core session: a timed line without a Garmin exercise is found by its name.
        core = open_plan_workout(page, code("BANDED_EXERCISES/CLAM_SHELLS"))
        core_rows = core.locator("details.exercise-info")
        assert core_rows.first.get_attribute("name") != group
        last = core_rows.nth(core_rows.count() - 1)
        assert last.locator(".exercise-name").inner_text().startswith("Op één been staan")
        _tap(last.locator(":scope > summary"))
        last.locator(".exercise-cue").wait_for(timeout=10000)
        assert "nog geen uitleg" not in last.inner_text()
        assert page.evaluate(WIDTH) == PHONE["width"]
        assert errors == []
        browser.close()
