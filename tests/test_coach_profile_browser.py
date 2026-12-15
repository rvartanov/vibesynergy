"""Settings → AI coach → Your AI coach: the profile card (#468, #463) in a real browser, at
desktop and phone width: choose a profile, customise it with an explicit Save, reset, by
keyboard; axe clean, nothing wider than the screen. Synthetic data only."""

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_profiles, kb_seeds, knowledge

pytestmark = pytest.mark.integration


def _clean(page, width: int) -> None:
    # Keyboard focus may scroll the page a little; axe then counts the footer line's "Refresh
    # now" (44 px high) as covered by the sticky header. Check it where it is drawn, on top,
    # and check its own size separately.
    page.evaluate("window.scrollTo(0, 0)")
    box = page.locator("[data-page-refresh-now]").bounding_box()
    assert box and box["height"] >= 24 and box["width"] >= 24, box
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def test_profile_card_by_keyboard_on_a_phone_and_a_desktop(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    for seed in kb_seeds.load():
        if seed.topic == coach_profiles.TOPIC:
            knowledge.upsert_article(
                runtime.engine,
                slug=seed.slug,
                title=seed.title,
                body_md=seed.body_md,
                topic=seed.topic,
                author="seed:docs/kb",
            )
    prefs.save(runtime.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 375):
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/coach/settings?open=coach")
            page.locator("#coach-profile-title").wait_for()
            assert page.locator("[data-profile-customise]").is_disabled() == (width == 1280)
            _clean(page, width)

            page.locator("[data-profile-change]").focus()
            page.keyboard.press("Enter")
            page.locator('input[name="profile"][value="coach-profile-data-coach"]').check()
            page.locator("[data-profile-current] strong", has_text="Data coach").wait_for()
            _clean(page, width)

            page.locator("[data-profile-customise]").focus()
            page.keyboard.press("Enter")
            text = page.locator("#coach-profile-text")
            text.fill(f"Short and kind {width}.")
            page.locator("[data-profile-save]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-profile-current]", has_text="Your own version").wait_for()
            _clean(page, width)

            # Customise stays open after a save; reset it.
            page.locator("[data-profile-reset]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-profile-current]").wait_for()
            page.wait_for_function(
                "() => !document.querySelector('[data-profile-current]').innerText"
                ".includes('Your own version')"
            )
            assert not errors, errors
            context.close()
        browser.close()
