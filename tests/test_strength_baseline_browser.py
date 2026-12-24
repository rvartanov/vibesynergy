"""Working weights per strength exercise (#448), in a phone-sized Chrome (375 px).

Training -> Zones & thresholds has the Starting weights card (#457): a compact list of the
loaded exercises in the coming sessions or done lately, estimates first with a tick, the
source as an icon with a name; a tap on a row opens a sheet (Save is explicit, never saved
while typing).
A session's exercise row names where its weight comes from inside the open row only. axe
finds no WCAG 2.2 AA violation. Synthetic data only; the day is fixed."""

from __future__ import annotations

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
from test_strength_load import BACK, _session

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

PLANNED = """Example session.

[garmin]
SQUAT/GOBLET_SQUAT sets=3 reps=10 rest=90s "Goblet squat"
SQUAT/BARBELL_BACK_SQUAT sets=3 reps=8 rest=90s "Back squat"
"""

SESSION = """Example session.

[garmin]
SQUAT/GOBLET_SQUAT sets=3 reps=8 rest=90s weight=20kg src=recent "Goblet squat"
SQUAT/BARBELL_BACK_SQUAT sets=3 reps=8 rest=90s weight=40kg src=baseline "Back squat"
ROW/INVERTED_ROW sets=3 reps=8 rest=90s weight=bw src=basic "Inverted row"
"""


def _plan_week(runtime) -> None:
    today = date.today()
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=today - timedelta(days=2),
        end=today + timedelta(days=60),
        reason="new season",
        author="athlete",
    )
    plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=today + timedelta(days=3),
        name="Strength",
        sport="WeightTraining",
        slot="strength",
        description=PLANNED,
        reason="r",
        author="athlete",
    )


def test_starting_weights_list_confirm_and_sheet_on_a_phone(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    _plan_week(runtime)
    _session(runtime, "b1", date.today() - timedelta(days=9), [(BACK, 60.0, 5)], rpe=8)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        posts: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        # What is saved; which parts are open is kept by every page (#960).
        page.on(
            "request",
            lambda req: (
                posts.append(req.url)
                if req.method == "POST" and not req.url.endswith("/api/open-parts")
                else None
            ),
        )
        page.goto(f"{base}/#/zones")
        card = page.locator("section.sw-card")
        # The card folds closed like the sport cards; its row says how many exercises it holds.
        body = card.locator("details.sw-body")
        body.wait_for(timeout=15000)
        assert body.get_attribute("open") is None
        assert "2 exercises" in body.locator(":scope > summary").inner_text()
        body.locator(":scope > summary").click()
        card.locator(".sw-item").first.wait_for(timeout=15000)
        assert page.evaluate(WIDTH) == PHONE["width"]
        assert "Starting weights" in card.inner_text()

        # The estimate waits first, with a tick; the known weight follows, without one.
        items = card.locator(".sw-item")
        expect(items).to_have_count(2)
        assert "Goblet squat" in items.nth(0).inner_text()
        assert items.nth(0).locator("[data-confirm]").count() == 1
        assert items.nth(1).locator("[data-confirm]").count() == 0
        assert "Back squat" in items.nth(1).inner_text()
        assert "Max" in items.nth(1).inner_text()
        src = items.nth(0).locator(".sw-src")
        assert src.get_attribute("aria-label") == "Estimate"
        assert "Estimate" not in items.nth(0).inner_text()  # an icon, no text label
        assert "1 to check" in card.inner_text() or "to check" in card.inner_text()

        # A tap on the row opens the sheet; typing sends nothing; Save stores.
        items.nth(1).locator(".sw-row").tap()
        sheet = page.locator("dialog.sw-sheet")
        sheet.wait_for()
        sheet.locator("#sw-max").fill("90")
        assert posts == []
        violations = page.evaluate(AXE, ["dialog.sw-sheet", AXE_TAGS])
        assert violations == [], violations
        sheet.get_by_role("button", name="Save").click()
        expect(sheet).to_have_count(0)
        assert len(posts) == 1 and posts[0].endswith("/api/strength/baselines")
        assert "Max 90 kg" in items.nth(1).inner_text() or "Max 90 kg" in card.inner_text()
        assert card.locator("[data-source=max]").count() == 1

        # A missing weight is named at the field; nothing is sent.
        card.locator(".sw-row", has_text="Goblet").tap()
        sheet.wait_for()
        sheet.locator("#sw-weight").fill("")
        sheet.get_by_role("button", name="Save").click()
        assert "weight" in sheet.locator("[data-sw-error]").inner_text().lower()
        assert len(posts) == 1
        sheet.get_by_role("button", name="Close").click()

        # One tap on the tick confirms the estimate as the athlete's own entry.
        card.locator("[data-confirm]").first.tap()
        expect(card.locator("[data-confirm]")).to_have_count(0)
        assert card.locator("[data-source=baseline]").count() == 1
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
        # A tap on the plan workout opens it in the item sheet (#424 phase d2).
        workout = open_plan_workout(page, "details.exercise-info")
        rows = workout.locator("details.exercise-info")
        assert rows.count() == 3
        for i, source in enumerate(
            ["From your last session", "From a working weight", "No history yet"]
        ):
            row = rows.nth(i)
            summary = row.locator(":scope > summary")
            assert "src" not in summary.inner_text() and source not in summary.inner_text()
            # The closed row shows that there is an explanation (#300).
            summary.locator("[data-mark=explain]").wait_for(state="attached", timeout=10000)
            note = row.locator(".exercise-source")
            assert source in note.text_content()
            # closed rows keep the source out of sight
            assert not note.is_visible() or row.evaluate("(d) => d.open")
        assert not rows.nth(0).locator(".exercise-source").is_visible()
        rows.nth(0).locator(":scope > summary").tap()
        assert rows.nth(0).locator(".exercise-source").is_visible()
        assert page.evaluate(WIDTH) == PHONE["width"]
        violations = page.evaluate(AXE, [PLAN_SHEET, AXE_TAGS])
        assert violations == [], violations
        browser.close()
