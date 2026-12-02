"""Settings → Publishing and sync → Calendar subscription (#132): make the link, see it in a
labelled field, make a new one and stop it, by keyboard only; axe clean, no sideways scroll
on a phone. A throwaway portal with a synthetic public address."""

import json
from dataclasses import replace

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe, tab_until

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration


def test_the_calendar_link_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    settings = replace(runtime.settings, server={"public_url": "https://public.example.test"})
    rt = Runtime.open(settings)
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    try:
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for width in (1280, 390):
                context = browser.new_context(viewport={"width": width, "height": 900})
                context.add_init_script(axe_script())
                page = context.new_page()
                page.on("dialog", lambda dialog: dialog.accept())
                errors: list[str] = []
                page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
                page.goto(f"{base}/#/settings/sync")
                card = page.locator("[data-ical-feed]")
                card.get_by_role("button").first.wait_for()
                if width == 1280:
                    assert tab_until(
                        page, "() => document.activeElement?.hasAttribute('data-ical-make')"
                    ), "Maak een agendalink is not reached by Tab"
                    page.keyboard.press("Enter")
                    field = page.get_by_label("Je agendalink")
                    field.wait_for()
                    first = field.input_value()
                    assert first.startswith("https://public.example.test/vibesynergy/calendar/")
                    assert first.endswith(".ics")
                    page.wait_for_function(
                        "() => document.activeElement?.hasAttribute('data-ical-status')"
                    )
                    page.locator("[data-ical-renew]").focus()
                    page.keyboard.press("Enter")
                    page.wait_for_function(
                        "(old) => document.querySelector('#ical-feed-url')?.value !== old",
                        arg=first,
                    )
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert wide <= 1, f"the page scrolls sideways at {width}px"
                if width == 390:
                    page.locator("[data-ical-stop]").focus()
                    page.keyboard.press("Enter")
                    card.get_by_role("button", name="Maak een agendalink").wait_for()
                assert not errors, errors
                context.close()
            browser.close()
    finally:
        rt.close()
