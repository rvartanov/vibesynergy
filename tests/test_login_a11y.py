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
                page.wait_for_url(base + "/#/settings/account")  # the page asked for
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


def _sign_in(page) -> None:
    page.locator("#email").fill(EMAIL)
    page.locator("#email").press("Tab")
    page.keyboard.type(GOOD)
    page.keyboard.press("Enter")


def test_a_login_that_ran_out_comes_back_to_the_page_with_what_was_typed(runtime):
    """Every page and every failed save shows "Log in again"; the link comes back to the same
    page and the typed text is there (#1177). In an open dialog the notice is in the dialog."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    notice = ".login-notice a"
    field = "[data-limit-add] textarea"
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800}, locale="en-GB")
        context.add_init_script(axe_script())
        page = context.new_page()
        page.goto(base + "/#/injuries")
        _sign_in(page)
        page.wait_for_url(base + "/#/injuries")
        page.locator("[data-limit-add]").wait_for(state="attached")
        page.locator("[data-limits-row] > summary").click()
        page.locator(field).first.fill("no jumping for now")
        context.clear_cookies()  # the login ran out
        page.locator("[data-limit-add] [type=submit]").click()
        page.locator(notice).wait_for()
        assert page.locator(notice).inner_text() == "Log in again"
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.locator(notice).click()
        page.wait_for_url(re.compile(r"/login\?next="))
        _sign_in(page)
        page.wait_for_url(base + "/#/injuries")
        page.locator("[data-unsaved-yes]").click()
        assert page.locator(field).first.input_value() == "no jumping for now"

        # Another page, and a form in a dialog.
        context.clear_cookies()
        page.goto(base + "/#/recovery")
        page.locator(notice).wait_for()
        assert page.locator(notice).get_attribute("href") == "/login?next=%2F%23%2Frecovery"
        page.locator(".quick-add").click()
        page.locator("dialog[open] .quick-menu").wait_for()
        page.get_by_role("button", name="Activity", exact=True).click()
        page.locator("dialog[open] [name=minutes]").fill("30")
        page.locator("dialog[open] [type=submit]").click()
        page.locator("dialog[open] .login-notice a").click()
        page.wait_for_url(re.compile(r"/login\?next="))
        _sign_in(page)
        page.wait_for_url(base + "/#/recovery")
        page.locator("dialog[open] [name=minutes]").wait_for()
        page.wait_for_function(
            "document.querySelector('dialog[open] [name=minutes]').value === '30'"
        )
        page.locator("dialog[open] [type=submit]").click()
        page.locator("dialog[open] [data-quick-undo]").wait_for()

        # A form that its section loads later: the date, the days and the plan picked.
        page.locator("dialog[open] [data-quick-close]").click()
        page.goto(base + "/#/planning/builder")
        page.locator("[data-ready] > summary").click()
        page.locator("input[name='ready-plan']").first.wait_for()
        with page.expect_response("**/plan/ready?*"):
            page.locator("[data-ready-form] input[name='days'][value='2']").check()
        page.locator("input[name='ready-plan'][value='run-10k']:not([disabled])").check()
        context.clear_cookies()
        page.locator("[data-ready-form] [type=submit]").click()
        page.locator(notice).click()
        page.wait_for_url(re.compile(r"/login\?next="))
        _sign_in(page)
        page.wait_for_url(base + "/#/planning/builder")
        page.locator("[data-ready] > summary").wait_for()
        if page.locator("[data-ready][open]").count() == 0:
            page.locator("[data-ready] > summary").click()
        page.locator("input[name='ready-plan'][value='run-10k']:checked").wait_for()
        assert page.locator("[data-ready-form] input[name='days'][value='2']").is_checked()

        # A password that is shown is not kept; the other fields are.
        page.goto(base + "/#/recovery")
        kept = page.evaluate("""async () => {
          const { keepTyped } = await import('/static/js/login_again.js');
          const { markDirty } = await import('/static/js/dirty_forms.js');
          const root = document.createElement('div');
          root.innerHTML = `<form data-dirty-key="x"><input name="user" value="made-up-name">
            <input name="password" type="text" data-secret value="made-up-secret"></form>`;
          markDirty('x');
          keepTyped(root);
          return JSON.stringify(sessionStorage);
        }""")
        assert "made-up-name" in kept and "made-up-secret" not in kept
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
