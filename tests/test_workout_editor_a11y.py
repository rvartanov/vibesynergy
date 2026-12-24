"""Training → Workouts, editing an own workout (#443, phase 2) in a browser: Edit opens a form
with name, purpose, sport and the steps and repeat blocks; a sport that lacks a field greys it
with its reason and keeps it usable; a preview of the structure follows the fields; a step moves
and goes; typed fields have an explicit Save, and what was typed is there again after leaving the
page; Save is logged with an Undo; "Save to library" on the item sheet of a planned workout makes
an own one. Axe clean and no sideways scroll at 1280, 375 and 320 px. A throwaway portal; every
name and text is made up."""

from datetime import date, timedelta

import pytest
from browser_helpers import (
    axe_script,
    describe_violations,
    forget_open_parts,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
)

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import knowledge, own_workouts, plan_model

pytestmark = pytest.mark.integration

OWN_TEXT = (
    "Synthetic cue.\n\nWarmup\n- 10m 60-75% LTHR\n\nMain set\n3x\n- 4m Z4 HR 90-95rpm\n"
    "- 2m Z1 HR\n\nCooldown\n- 5m free"
)


def _seed(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="my-synthetic-run",
        author="user",
        title="My synthetic run",
        body_md=own_workouts.body_for(sport="run", purpose="Synthetic purpose.", text=OWN_TEXT),
        topic=own_workouts.TOPIC,
        layer="private",
        status="active",
    )


def _open(page, base: str, route: str) -> None:
    page.evaluate("() => document.querySelector('#view h1')?.setAttribute('data-old', '')")
    page.goto(f"{base}/{route}")
    page.wait_for_function(
        "() => document.querySelector('#view h1:not([data-old])')", timeout=20000
    )
    layout_settled(page)


def _sideways(page) -> int:
    return page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )


def _clean(page, where: str) -> None:
    page.evaluate("() => window.scrollTo(0, 0)")
    layout_settled(page)
    violations = run_axe(page)
    assert not violations, (where, describe_violations(violations))
    assert _sideways(page) <= 1, (where, _sideways(page))


def _row(page, name: str):
    return page.locator("#view details.wk-row", has=page.locator(f"summary:has-text('{name}')"))


def test_editing_an_own_workout(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 375, 320):
            where = f"{width}px"
            _seed(runtime)
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            _open(page, base, "#/workouts")
            # A shipped workout has no Edit (one row is open at a time).
            shipped = _row(page, "Intervals").first
            shipped.locator("summary").click()
            shipped.get_by_role("button", name="Copy").wait_for()
            assert shipped.get_by_role("button", name="Edit").count() == 0, where
            row = _row(page, "My synthetic run")
            row.locator("summary").click()
            row.get_by_role("button", name="Edit").wait_for()
            row.get_by_role("button", name="Edit").click()
            form = row.locator("form.wk-edit")
            form.wait_for()
            assert form.locator("input[name=name]").input_value() == "My synthetic run", where
            assert form.locator("input[name=purpose]").input_value() == "Synthetic purpose.", where
            assert form.locator("select[name=sport]").input_value() == "run", where
            # Warm-up, a repeat block with two steps, a cool-down.
            assert form.locator("> .wk-edit-steps > li").count() == 3, where
            assert form.locator(".wk-edit-repeat .wk-edit-step").count() == 2, where
            # The preview draws the structure of the same steps.
            form.locator("[data-preview] .wk-repeat").wait_for()
            assert "3 times" in form.locator("[data-preview] .wk-times").inner_text(), where
            _clean(page, where + " editing")

            # Typing never redraws: the focused field keeps its text and focus.
            purpose = form.locator("input[name=purpose]")
            purpose.fill("")
            purpose.type("A new purpose")
            assert page.evaluate("() => document.activeElement.name") == "purpose", where
            form.locator("input[data-f=times]").fill("5")
            form.locator("[data-preview] .wk-times:has-text('5 times')").wait_for()

            # Swimming has no cadence: greyed with the reason, still there and usable.
            form.locator("select[name=sport]").select_option("swim")
            note = form.locator("[data-off]")
            note.wait_for()
            assert "Greyed, not used in swimming" in note.inner_text(), where
            assert "cadence" in note.inner_text(), where
            reason = form.locator("[data-reason]:not([hidden])", has_text="Cadence is not used")
            assert "Cadence is not used in swimming" in reason.first.inner_text(), where
            assert form.locator("[data-group=cadence].is-off").count() >= 1, where
            assert form.locator("[data-f=cl]").first.is_enabled(), where
            _clean(page, where + " greyed")
            form.locator("select[name=sport]").select_option("run")
            page.wait_for_function(
                "() => !document.querySelector('.wk-edit [data-off]:not([hidden])')", timeout=20000
            )

            # A step is added, moved up and taken out again; the focus goes somewhere sensible.
            form.get_by_role("button", name="Add a step", exact=True).click()
            assert form.locator("> .wk-edit-steps > li").count() == 4, where
            assert page.evaluate("() => document.activeElement.dataset.f") == "kind", where
            form.get_by_role("button", name="Move step 5 up").click()
            form.get_by_role("button", name="Remove step 4").click()
            assert form.locator("> .wk-edit-steps > li").count() == 3, where
            form.get_by_role("button", name="Add a repeat block").click()
            assert form.locator(".wk-edit-repeat").count() == 2, where
            form.get_by_role("button", name="Remove repeat block 2").click()
            assert form.locator(".wk-edit-repeat").count() == 1, where

            # What was typed is kept when you leave the page and come back; nothing is saved.
            form.locator("input[name=name]").fill("A renamed run")
            _open(page, base, "#/kb/workouts")
            _open(page, base, "#/workouts")
            row = _row(page, "My synthetic run")
            # The row you had open is open again (#960).
            row.get_by_role("button", name="Edit").click()
            form = row.locator("form.wk-edit")
            form.wait_for()
            assert form.locator("input[name=name]").input_value() == "A renamed run", where
            assert "Restored what you had typed" in form.inner_text(), where
            assert form.locator("input[data-f=times]").input_value() == "5", where
            assert knowledge.get_article(runtime.engine, "my-synthetic-run")["title"] == (
                "My synthetic run"
            ), where

            # A broken amount is said, not saved.
            form.locator("input[data-f=times]").fill("x")
            form.get_by_role("button", name="Save", exact=True).click()
            alert = form.locator("[data-error]")
            alert.wait_for()
            assert "whole numbers" in alert.inner_text(), where
            form.locator("input[data-f=times]").fill("5")

            # Save: applied at once, a line with Undo; Undo brings the old version back.
            form.get_by_role("button", name="Save", exact=True).click()
            page.locator("#view [data-flash]:not([hidden])").wait_for()
            assert "Saved “A renamed run”" in page.locator("#view [data-flash]").inner_text(), where
            assert _row(page, "A renamed run").count() == 1, where
            _clean(page, where + " saved")
            open_row = _row(page, "A renamed run")
            open_row.locator(".wk-times:has-text('5 times')").wait_for()
            page.get_by_role("button", name="Undo").click()
            page.wait_for_function(
                "() => document.querySelector('#view [data-flash]')"
                "?.textContent.includes('Undone')",
                timeout=20000,
            )
            assert _row(page, "My synthetic run").count() == 1, where

            # Cancel leaves the workout as it was.
            row = _row(page, "My synthetic run")
            row.locator("summary").click()
            row.get_by_role("button", name="Edit").click()
            row.locator("input[name=name]").fill("Never saved")
            row.get_by_role("button", name="Cancel").click()
            row.get_by_role("button", name="Edit").wait_for()
            assert knowledge.get_article(runtime.engine, "my-synthetic-run")["title"] == (
                "My synthetic run"
            ), where
            assert not errors, errors
            context.close()
            knowledge.upsert_article(
                runtime.engine, slug="my-synthetic-run", author="user", status="archived"
            )
        browser.close()


def test_a_planned_workout_is_saved_to_the_library_from_its_item_sheet(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    plan_model.create_plan(
        runtime.engine,
        name="Synthetic plan",
        start=date.today() - timedelta(days=7),
        end=date.today() + timedelta(days=60),
        reason="test",
        author="athlete",
    )
    saved = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=date.today() + timedelta(days=3),
        name="Synthetic tempo",
        sport="Run",
        description=OWN_TEXT,
        reason="test",
        author="user",
        plan_id=plan_model.current_plan_id(runtime.engine),
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (375, 320):
            where = f"{width}px"
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            _open(page, base, "#/workouts")
            page.evaluate(
                "async (id) => (await import('/static/js/calendar_item.js')).openItemSheet({id})",
                f"plan:{saved['session_id']}",
            )
            sheet = page.locator("dialog.item-sheet[open]")
            sheet.wait_for()
            button = sheet.get_by_role("button", name="Save to library")
            button.click()
            said = sheet.locator("[data-library-said]:not([hidden])")
            said.wait_for()
            assert "Saved to your library as “Synthetic tempo”" in said.inner_text(), where
            assert sheet.get_by_role("link", name="Open the library").is_visible(), where
            violations = run_axe(page)
            assert not violations, (where, describe_violations(violations))
            assert _sideways(page) <= 1, where
            [made] = own_workouts.listing(runtime.engine)
            assert made["name"] == "Synthetic tempo" and made["sport"] == "run", where
            # Undo takes it out again and the button is back.
            sheet.get_by_role("button", name="Undo").click()
            page.wait_for_function(
                "() => document.querySelector('[data-library-said]')?.textContent === 'Undone.'",
                timeout=20000,
            )
            assert own_workouts.listing(runtime.engine) == [], where
            assert button.is_enabled(), where
            context.close()
        browser.close()
