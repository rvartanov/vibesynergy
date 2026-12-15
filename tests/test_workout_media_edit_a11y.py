"""Editing a photo's caption and visibility on the workout page (#624, media PR 2): keyboard
only, explicit Save, Undo, axe clean, NL and EN, at phone width (390 px). A throwaway portal on
synthetic data; nothing leaves the test. Fixed dates: the result does not depend on the
weekday the test runs."""

from __future__ import annotations

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe, tab_until
from test_evidence import START, put
from test_workout_media import picture

from vibesynergy.model import Activity
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import workout_media

pytestmark = pytest.mark.integration

COPY = {
    "nl": {"saved": "Opgeslagen.", "undone": "Wijziging ongedaan gemaakt.", "edit": "Bewerken"},
    "en": {"saved": "Saved.", "undone": "Change undone.", "edit": "Edit"},
}


def _item(runtime, group):
    return workout_media.photos(runtime.engine, group)["photos"][0]


def test_edit_caption_and_visibility_by_keyboard_at_phone_width(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    put(
        runtime,
        "strava",
        Activity(
            "e1",
            START,
            START.date(),
            "running",
            name="Run e1",
            distance_m=8000.0,
            moving_s=2400,
            elapsed_s=2400,
        ),
    )
    group = "strava:e1"
    axe = axe_script()
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for n, (language, theme) in enumerate([("nl", "light"), ("en", "dark")]):
            workout_media.add(runtime.engine, runtime.raw.blobs, group, picture(30 + n))
            copy = COPY[language]
            context = browser.new_context(
                viewport={"width": 390, "height": 900},
                locale="nl-NL" if language == "nl" else "en-GB",
                color_scheme=theme,
            )
            context.add_init_script(axe)
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/activity/{group}")
            card = page.locator("[data-workout-media]")
            card.locator("[data-wm-edit]").first.wait_for()
            item = _item(runtime, group)
            assert item["visibility"] == "private"
            # Open the form with the keyboard: focus goes to the caption.
            card.locator("[data-wm-edit]").first.focus()
            page.keyboard.press("Enter")
            assert page.evaluate("document.activeElement?.hasAttribute('data-wm-caption')")
            assert card.locator("[data-wm-edit]").first.get_attribute("aria-expanded") == "true"
            # Typing saves nothing: there is an explicit Save only.
            page.keyboard.type("Summit view")
            card.locator("[data-wm-visibility]").select_option("share")
            assert _item(runtime, group)["caption"] is None
            assert _item(runtime, group)["visibility"] == "private"
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            card.locator(".wm-edit button[type=submit]").focus()
            page.keyboard.press("Enter")
            card.locator("[data-wm-status]").get_by_text(copy["saved"]).wait_for()
            saved = _item(runtime, group)
            assert (saved["caption"], saved["visibility"]) == ("Summit view", "share")
            assert page.evaluate("document.activeElement?.hasAttribute('data-wm-edit')")
            # The caption is the photo's alternative text now.
            assert card.locator(".wm-grid img").first.get_attribute("alt") == "Summit view"
            # Undo is in the status, reachable by keyboard, and brings both back.
            assert tab_until(
                page, "() => document.activeElement?.hasAttribute('data-wm-undo')", steps=60
            )
            page.keyboard.press("Enter")
            card.locator("[data-wm-status]").get_by_text(copy["undone"]).wait_for()
            undone = _item(runtime, group)
            assert (undone["caption"], undone["visibility"]) == (None, "private")
            actions = [h["action"] for h in workout_media.photos(runtime.engine, group)["history"]]
            assert actions[:2] == ["undone", "edited"]
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors
            context.close()
            for photo in workout_media.photos(runtime.engine, group)["photos"]:
                workout_media.remove(runtime.engine, group, photo["id"])
        browser.close()
