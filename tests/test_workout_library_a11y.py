"""Training → Workouts (#443, phase 1) in a browser: the library per sport with a quiet "own"
mark that has an accessible name, a workout opening as steps and repeat blocks, a field the
sport profile does not have greyed with its reason, "Copy" with its Undo, "Use on a date"
opening the item sheet with the workout chosen, and the link from the Knowledge base.
Axe clean and no sideways scroll at 1280, 375 and 320 px. A throwaway portal; every text is
made up."""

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
from vibesynergy.query import knowledge, own_workouts

pytestmark = pytest.mark.integration

OWN_TEXT = (
    "Synthetic cue.\n\nWarmup\n- 10m 60-75%\n\nMain set\n3x\n- 4m Z4 HR 90-95rpm\n- 2m Z1 HR\n\n"
    "Cooldown\n- 5m free"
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


def _row(page, name: str):
    return page.locator("#view details.wk-row", has=page.locator(f"summary:has-text('{name}')"))


def _clean(page, where: str) -> None:
    # An opened row scrolls itself into view: a row above it can sit under the sticky header.
    page.evaluate("() => window.scrollTo(0, 0)")
    layout_settled(page)
    violations = run_axe(page)
    assert not violations, (where, describe_violations(violations))
    assert _sideways(page) <= 1, (where, _sideways(page))


def test_the_workout_library_page(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 375, 320):
            where = f"{width}px"
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            _open(page, base, "#/workouts")
            assert page.locator("#view h1").inner_text() == "Workouts", where
            assert page.locator("nav.home-tabs a[aria-current=page]").inner_text() == "Workouts"
            headings = page.locator("#view .wk-group h2").all_inner_texts()
            assert [h.strip() for h in headings[:3]] == ["Running", "Cycling", "Swimming"], where
            assert page.locator("#view details.wk-row[open]").count() == 0, where

            # The quiet mark of an own workout: an icon with a name, no text label.
            own = _row(page, "My synthetic run")
            mark = own.locator(".wk-own[role=img]")
            assert mark.get_attribute("aria-label") == "Your own workout", where
            assert "own" not in own.locator("summary").inner_text().lower().split(), where
            assert page.locator("#view .wk-own").count() == 1, where

            # A shipped workout opens as steps with a repeat block; shipped ones are never greyed.
            shipped = _row(page, "Intervals")
            shipped.first.locator("summary").click()
            shipped.first.locator(".wk-repeat").first.wait_for()
            assert "times" in shipped.first.locator(".wk-times").first.inner_text(), where
            assert shipped.first.locator(".wk-part.is-off").count() == 0, where
            assert shipped.first.get_by_role("button", name="Use on a date").is_visible(), where
            _clean(page, where + " shipped open")

            # Own: indented repeat, cadence, and power greyed in a run with its reason.
            own.locator("summary").click()
            own.locator(".wk-repeat").wait_for()
            assert own.locator(".wk-repeat .wk-step").count() == 2, where
            off = own.locator(".wk-part.is-off")
            assert off.count() == 1, where
            assert "Power is not used in running" in off.first.inner_text(), where
            assert "Greyed, not used in running: power" in own.inner_text(), where
            assert own.get_by_role("link", name="Read the article").is_visible(), where
            _clean(page, where + " own open")

            # Copy: a new own workout, a line with Undo; Undo takes it away again.
            own.get_by_role("button", name="Copy").click()
            page.locator("#view [data-flash]:not([hidden])").wait_for()
            assert "Copied as" in page.locator("#view [data-flash]").inner_text(), where
            assert page.locator("#view .wk-own").count() == 2, where
            _clean(page, where + " copied")
            page.get_by_role("button", name="Undo").click()
            page.wait_for_function(
                "() => document.querySelectorAll('#view .wk-own').length === 1", timeout=20000
            )
            assert "Undone" in page.locator("#view [data-flash]").inner_text(), where

            # Use on a date: the item sheet, with the workout chosen from the library.
            row = _row(page, "Intervals").first
            row.locator("summary").click()
            row.get_by_role("button", name="Use on a date").click()
            sheet = page.locator("dialog.item-sheet[open]")
            sheet.wait_for()
            page.wait_for_function(
                "() => document.querySelector('dialog.item-sheet select[name=template_id]')?.value",
                timeout=20000,
            )
            chosen = sheet.locator("select[name=template_id]").input_value()
            assert chosen and chosen == row.get_attribute("data-workout"), (where, chosen)
            assert sheet.locator("a[data-open-library]").is_visible(), where
            assert not errors, errors
            context.close()

        browser.close()


def test_the_item_sheet_lists_own_workouts_and_the_knowledge_base_links_to_the_library(
    runtime,
) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        _open(page, base, "#/kb/workouts")
        link = page.get_by_role("link", name="Open the Workouts library")
        assert link.get_attribute("href") == "#/workouts"
        _open(page, base, "#/workouts")
        page.locator("#view details.wk-row").first.wait_for()
        # The library link of the item sheet opens this page for the item's sport.
        page.evaluate(
            "async () => (await import('/static/js/calendar_item.js'))"
            ".openItemSheet({kind: 'workout'})"
        )
        sheet = page.locator("dialog.item-sheet[open]")
        sheet.wait_for()
        sheet.locator("[data-workout-mode=library]").click()
        page.wait_for_function(
            "() => document.querySelectorAll('dialog.item-sheet select[name=template_id] option')"
            ".length > 1",
            timeout=20000,
        )
        options = sheet.locator("select[name=template_id] option").all_inner_texts()
        assert "My synthetic run (own)" in options, options
        sheet.locator("a[data-open-library]").click()
        page.wait_for_function("() => location.hash.startsWith('#/workouts?sport=')")
        browser.close()


def test_a_strength_workout_opens_its_exercises_to_their_explanation(runtime) -> None:
    """The library shows a strength workout's exercises as in a plan workout: each opens in
    place to its explanation from the exercise library, with its symbols; the warm-up stays a
    plain line. Axe clean, nothing sideways at 375 px."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        _open(page, base, "#/workouts?sport=strength")
        row = page.locator("#view section.wk-group details.wk-row").first
        row.locator("summary").click()
        exercise = row.locator("details.exercise-info").first
        exercise.wait_for()
        # Filled as soon as it is on the page: the symbol for an explanation, before opening.
        row.locator("[data-exercise-marks] [data-mark=explain]").first.wait_for()
        exercise.locator("summary").click()
        body = exercise.locator("[data-exercise-body]")
        body.locator(".exercise-cue").wait_for()
        assert "Key point" in body.inner_text()
        assert "How to do it" in body.inner_text()
        # One open at a time within the workout.
        others = row.locator("details.exercise-info")
        if others.count() > 1:
            others.nth(1).locator("summary").click()
            page.wait_for_function(
                "() => document.querySelectorAll('details.exercise-info[open]').length === 1"
            )
        _clean(page, "375px strength open")
        assert not errors, errors
        browser.close()


def test_a_new_workout_from_parts_and_asking_the_coach(runtime, monkeypatch) -> None:
    """**New workout** takes ticked parts of another workout and is saved; "Ask the AI coach"
    sends a wish for one workout. Axe clean, nothing sideways at 375 and 320 px."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    from vibesynergy.coach_runner import chat

    monkeypatch.setattr(chat, "configured", lambda cfg: True)
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (375, 320):
            where = f"{width}px"
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            _open(page, base, "#/workouts")

            # Ask the AI coach: nothing to send says so; a wish opens the chat request.
            row = _row(page, "My synthetic run")
            row.locator("summary").first.click()
            ask = row.locator("details.wk-ask")
            ask.locator("summary").click()
            ask.get_by_role("button", name="Ask").click()
            assert "Choose a wish" in ask.locator("[data-ask-said]").inner_text(), where
            _clean(page, where + " ask")
            sent: list[dict] = []

            def stop(route, request, sent=sent):
                sent.append(request.post_data_json)
                route.fulfill(status=409, json={"error": "off"})

            page.route("**/api/chat/messages", stop)
            # What is typed is still there after a reload.
            ask.locator("textarea").fill("Made up wish")
            page.reload()
            row.wait_for()
            row.evaluate("e => { e.open = true; }")
            ask.locator("textarea").wait_for()
            assert ask.locator("textarea").input_value() == "Made up wish", where
            ask.locator("textarea").fill("")
            ask.locator("label.item-pick", has_text="Shorter").click()
            with page.expect_response("**/api/chat/messages"):
                ask.get_by_role("button", name="Ask").click()
            assert sent[0]["form"] == {
                "function": "workout",
                "answers": {"workout_id": "own:my-synthetic-run", "change": "shorter"},
            }, where
            page.evaluate("() => document.querySelector('dialog.chat-dialog[open]')?.close()")
            # The close event runs later, and forgets that the chat was open: a reload before
            # it would open the chat again, over the page.
            page.wait_for_function("() => !sessionStorage.getItem('vibesynergy-chat-open')")
            page.reload()
            page.locator("#view details.wk-row").first.wait_for()

            page.get_by_role("button", name="New workout").click()
            editor = page.locator("#view [data-new-box] form.wk-edit")
            editor.wait_for()
            editor.locator("input[name=name]").fill(f"Made from parts {width}")
            editor.locator("details.wk-from summary").click()
            editor.locator("[data-from-workout]").select_option("own:my-synthetic-run")
            editor.locator(".wk-part-pick").first.wait_for()
            assert editor.locator(".wk-part-pick").count() == 3, where
            _clean(page, where + " parts")
            editor.get_by_role("checkbox").nth(1).check()
            editor.get_by_role("button", name="Add the ticked parts").click()
            editor.locator(".wk-edit-repeat").wait_for()
            _clean(page, where + " added")
            editor.get_by_role("button", name="Save").click()
            page.locator("#view [data-flash]:not([hidden])").wait_for()
            made = _row(page, f"Made from parts {width}")
            made.locator(".wk-repeat").wait_for()
            assert not errors, errors
            context.close()
        browser.close()
