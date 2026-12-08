"""Working weights per strength exercise (#448), in a phone-sized Chrome (375 px).

Training -> Performance has the form: pick an exercise, enter a weight with reps and how hard
it felt, Save (never saved while typing), and the earlier entries list below, newest first.
A session's exercise row names where its weight comes from inside the open row only. axe
finds no WCAG 2.2 AA violation. Synthetic data only; the day is fixed."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from browser_helpers import AXE_TAGS, axe_script, portal_server, require_browser

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_model

pytestmark = pytest.mark.integration

PHONE = {"width": 375, "height": 812}
DAY = date(2030, 6, 12)  # far from any real date
WIDTH = "() => document.documentElement.scrollWidth"
AXE = """async ([selector, tags]) => {
  const root = document.querySelector(selector);
  const result = await axe.run(root, {runOnly: {type: 'tag', values: tags}});
  return result.violations.map((v) => ({
    id: v.id, help: v.help, nodes: v.nodes.map((n) => n.html.slice(0, 160)),
  }));
}"""

SESSION = """Example session.

[garmin]
SQUAT/GOBLET_SQUAT sets=3 reps=8 rest=90s weight=20kg src=recent "Goblet squat"
SQUAT/BARBELL_BACK_SQUAT sets=3 reps=8 rest=90s weight=40kg src=baseline "Back squat"
ROW/INVERTED_ROW sets=3 reps=8 rest=90s weight=bw src=basic "Inverted row"
"""


def test_the_form_saves_and_lists_entries_on_a_phone(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        posts: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request",
            lambda req: posts.append(req.url) if req.method == "POST" else None,
        )
        page.goto(f"{base}/#/zones/bests")
        form = page.locator("form.strength-baseline-form")
        form.wait_for(timeout=15000)
        assert page.evaluate(WIDTH) == PHONE["width"]

        # No history: the basics message, and the loaded exercises come first in the list.
        page.select_option("#sb-exercise", "back_squat")
        assert "Begin at the basics" in page.locator("[data-sb-suggestion]").inner_text()
        first_group = form.locator("#sb-exercise optgroup").first.get_attribute("label")
        assert first_group == "With extra weight"

        # Typing sends nothing and keeps focus; only Save stores.
        page.fill("#sb-weight", "60")
        page.fill("#sb-reps", "8")
        page.fill("#sb-felt", "8")
        page.fill("#sb-note", "example note")
        assert posts == []
        assert page.evaluate("document.activeElement.id") == "sb-note"

        # A missing value is named at the field, nothing is sent.
        page.fill("#sb-reps", "")
        form.get_by_role("button", name="Save").click()
        assert "reps" in page.locator("[data-sb-error]").inner_text().lower()
        assert page.evaluate("document.activeElement.id") == "sb-reps"
        assert posts == []
        page.fill("#sb-reps", "8")

        form.get_by_role("button", name="Save").click()
        entries = page.locator("[data-sb-list] .strength-baseline-entries li")
        entries.first.wait_for(timeout=10000)
        assert len(posts) == 1 and posts[0].endswith("/api/strength/baselines")
        assert "60 kg \N{MULTIPLICATION SIGN} 8" in entries.first.inner_text()
        assert "example note" in entries.first.inner_text()
        assert (
            "From a working weight you gave." in page.locator("[data-sb-suggestion]").inner_text()
        )
        assert page.locator("#sb-weight").input_value() == ""  # cleared for the next one

        # A second, older entry sits below the newer one; bodyweight needs no kg.
        page.fill("#sb-weight", "55")
        page.fill("#sb-reps", "8")
        page.fill("#sb-date", (date.today() - timedelta(days=3)).isoformat())
        form.get_by_role("button", name="Save").click()
        expect(entries).to_have_count(2)
        texts = [t.inner_text() for t in entries.all()]
        assert texts[0].startswith("60 kg") and texts[1].startswith("55 kg")
        page.select_option("#sb-exercise", "plank")
        page.check("input[name=bodyweight]")
        assert page.locator("#sb-weight").is_disabled()
        page.fill("#sb-reps", "10")
        form.get_by_role("button", name="Save").click()
        expect(entries).to_have_count(3)
        assert (
            "bodyweight \N{MULTIPLICATION SIGN} 10" in page.locator("[data-sb-list]").inner_text()
        )

        assert page.evaluate(WIDTH) == PHONE["width"]
        violations = page.evaluate(AXE, ["main", AXE_TAGS])
        assert violations == [], violations
        assert errors == []
        browser.close()


def test_a_weights_source_is_only_in_the_open_row(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=DAY - timedelta(days=2),
        end=DAY + timedelta(days=60),
        reason="new season",
        author="athlete",
    )
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=DAY,
        name="Strength",
        sport="WeightTraining",
        slot="strength",
        description=SESSION,
        reason="r",
        author="athlete",
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        page.goto(f"{base}/#/schedule?view=week&list=1&date={DAY.isoformat()}")
        workout = page.locator("details.wv-workout")
        workout.first.wait_for(timeout=15000)
        workout.first.locator(":scope > summary").evaluate(
            "(el) => el.scrollIntoView({block: 'center'})"
        )
        workout.first.locator(":scope > summary").tap()
        rows = workout.first.locator("details.exercise-info")
        assert rows.count() == 3
        for i, source in enumerate(
            ["From your last session", "From a working weight", "No history yet"]
        ):
            row = rows.nth(i)
            summary = row.locator(":scope > summary")
            assert "src" not in summary.inner_text() and source not in summary.inner_text()
            note = row.locator(".exercise-source")
            assert source in note.text_content()
            # closed rows keep the source out of sight
            assert not note.is_visible() or row.evaluate("(d) => d.open")
        assert not rows.nth(0).locator(".exercise-source").is_visible()
        rows.nth(0).locator(":scope > summary").tap()
        assert rows.nth(0).locator(".exercise-source").is_visible()
        assert page.evaluate(WIDTH) == PHONE["width"]
        violations = page.evaluate(AXE, [".wv-workout[open]", AXE_TAGS])
        assert violations == [], violations
        browser.close()
