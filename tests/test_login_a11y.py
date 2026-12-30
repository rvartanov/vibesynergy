"""The login page and Settings → Account by keyboard only, axe clean, phone and desktop.

A throwaway portal with the login gate on; nothing is mailed.
"""

import json
import re

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe, tab_until
from tests_helpers import portal_login_off

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth

pytestmark = [pytest.mark.integration, pytest.mark.auth]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"


def test_login_and_account_by_keyboard_and_axe(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for language, theme, width in [("nl", "dark", 390), ("en", "light", 1280)]:
                context = browser.new_context(
                    viewport={"width": width, "height": 900},
                    locale="nl-NL" if language == "nl" else "en-GB",
                    color_scheme=theme,
                )
                context.add_init_script(axe)
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
                # Any page sends you to the login first.
                page.goto(base + "/#/settings/account")
                page.wait_for_url(re.compile(r"/login\?next="))
                page.locator("#email").wait_for()
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                # Keyboard only: email, password, Enter.
                page.locator("#email").focus()
                page.keyboard.type(EMAIL)
                page.keyboard.press("Tab")
                page.keyboard.type(GOOD)
                page.keyboard.press("Enter")
                page.wait_for_url(base + "/")
                # The account section: password, second step, devices, log out.
                page.goto(base + "/#/settings/account")
                page.locator("#account-title").wait_for()
                assert EMAIL in page.locator("[data-account-host]").inner_text()
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert tab_until(
                    page, "() => document.activeElement?.dataset?.logout !== undefined", steps=200
                )
                page.keyboard.press("Enter")
                page.wait_for_url(re.compile(r"/login$"))
                assert not errors, errors
                context.close()
            browser.close()


def test_without_an_account_settings_says_so_and_empty_forms_say_what_is_missing(
    runtime, monkeypatch
):
    portal_login_off(monkeypatch)
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800}, locale="en-GB")
        context.add_init_script(axe_script())
        page = context.new_page()
        page.goto(f"{base}/#/settings/account")
        page.get_by_text("You use VibeSynergy here without an account.").wait_for()

        page.goto(f"{base}/#/settings/sharing")
        page.get_by_role("button", name="Save passphrase").click()
        line = page.locator("[data-passphrase-status]")
        line.get_by_text("Use at least 12 characters.").wait_for()
        field = page.locator("[data-passphrase] [name=new]")
        assert field.get_attribute("aria-invalid") == "true"
        assert field.evaluate("(el) => el === document.activeElement")

        form = page.locator("[data-pat]")
        status = page.locator("[data-pat-status]")
        form.get_by_role("button", name="Create token").click()
        status.get_by_text("Give the token a name.").wait_for()
        form.locator("[name=name]").fill("Example app")
        form.get_by_role("button", name="Create token").click()
        status.get_by_text("Set the coach passphrase first.").wait_for()
        assert form.locator("[name=name]").get_attribute("aria-invalid") is None
        assert run_axe(page) == []
        browser.close()
