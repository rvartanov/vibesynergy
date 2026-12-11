"""Turning on the second step in Settings → Account (#525), signed in with the password or
with a passkey. The password has to be typed again for the change; leaving it empty used to
fail with a message at the very bottom of the page, out of sight on a phone. Now the answer
stands next to the buttons and the cursor goes to the password field. An option that cannot
work (mail not set up) is greyed with its reason. 375 px wide, axe clean. Chrome's virtual
authenticator (over CDP) stands in for the device; synthetic data only."""

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy import mailer
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth

pytestmark = [pytest.mark.integration, pytest.mark.auth]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"


def _in_view(page, selector: str) -> bool:
    return page.evaluate(
        """(sel) => { const r = document.querySelector(sel).getBoundingClientRect();
        return r.top >= 0 && r.bottom <= window.innerHeight; }""",
        selector,
    )


def _enable_options(page, base: str, errors: list[str], monkeypatch, runtime) -> None:
    page.goto(base + "/#/settings/account")
    page.locator("#account-mfa-current").wait_for()

    # Mail is not set up: greyed, with the reason beside it.
    mail = page.locator("[data-mfa=mail]")
    assert mail.is_disabled()
    assert "needs mail to be set up" in page.locator("#account-mail-hint").inner_text()

    # No password typed: nothing is sent; the reason is next to the buttons, the cursor in
    # the field.
    page.locator("[data-mfa=totp]").click()
    status = page.locator("[data-mfa-status]")
    assert "Type your password above first" in status.inner_text()
    assert status.get_attribute("role") == "alert"
    assert _in_view(page, "[data-mfa-status]")
    assert page.evaluate("document.activeElement.id") == "account-mfa-current"

    # A wrong password says so in the same place.
    page.locator("#account-mfa-current").fill("niet-het-wachtwoord-123")
    page.locator("[data-mfa=totp]").click()
    page.get_by_text("Your current password is not right.").wait_for()
    assert _in_view(page, "[data-mfa-status]")

    # The password-change form with a wrong current password shows the error and throws no
    # page error (it once referenced a variable of another function).
    page.locator("#account-current").fill("niet-het-wachtwoord-123")
    page.locator("#account-new").fill("een-andere-lange-zin-2028")
    page.locator("[data-account-password] button[type=submit]").click()
    page.wait_for_function(
        "() => document.querySelector('[data-account-status]')?.textContent"
        ".includes('Your current password is not right.')"
    )
    assert page.locator("[data-account-status]").get_attribute("role") == "alert"
    assert not [e for e in errors if "ReferenceError" in e or "mfa" in e], errors
    page.locator("#account-new").fill("")
    page.locator("#account-current").fill("")

    # The right one: the authenticator app setup opens, and the old message is gone.
    page.locator("#account-mfa-current").fill(GOOD)
    page.locator("[data-mfa=totp]").click()
    page.locator("[data-totp-secret]").wait_for()
    assert page.locator("[data-mfa-status]").inner_text() == ""

    # The code by mail, once mail is set up.
    monkeypatch.setattr(mailer, "configured", lambda settings: True)
    monkeypatch.setattr(mailer, "send", lambda *args, **kwargs: None)
    page.reload()
    page.locator("#account-mfa-current").wait_for()
    page.locator("#account-mfa-current").fill(GOOD)
    page.locator("[data-mfa=mail]").click()
    page.get_by_text("From now on you get a code by mail").wait_for()
    assert auth.methods(auth.account(runtime.engine)) == ["mail"]
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("#account-mfa-current").fill(GOOD)
    page.locator("[data-mfa=mail-off]").click()
    page.get_by_text("The code by mail is off.").wait_for()
    assert auth.methods(auth.account(runtime.engine)) == []
    monkeypatch.undo()
    assert not [e for e in errors if not e.startswith("console:Failed to load resource")], errors


def test_second_step_can_be_turned_on_after_password_and_after_passkey_login(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    with portal_server(create_portal_app(runtime)) as served:
        base = served.replace("127.0.0.1", "localhost")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 375, "height": 800}, locale="en-GB")
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "console",
                lambda m: errors.append("console:" + m.text) if m.type == "error" else None,
            )
            page.on("dialog", lambda dialog: dialog.accept())
            cdp = context.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            cdp.send(
                "WebAuthn.addVirtualAuthenticator",
                {
                    "options": {
                        "protocol": "ctap2",
                        "transport": "internal",
                        "hasResidentKey": True,
                        "hasUserVerification": True,
                        "isUserVerified": True,
                        "automaticPresenceSimulation": True,
                    }
                },
            )

            # Signed in with the password.
            page.goto(base + "/login")
            page.locator("#email").fill(EMAIL)
            page.locator("#password").fill(GOOD)
            page.keyboard.press("Enter")
            page.wait_for_url(base + "/")
            _enable_options(page, base, errors, monkeypatch, runtime)

            # Add a passkey, sign out, come back in with the passkey alone.
            page.goto(base + "/#/settings/account")
            page.locator("#passkey-name").wait_for()
            page.locator("#passkey-name").fill("Test phone")
            page.locator("#passkey-current").fill(GOOD)
            page.get_by_role("button", name="Add a passkey").click()
            page.get_by_text("Passkey added").wait_for()
            page.locator("[data-logout]").click()
            page.wait_for_url(base + "/", timeout=30000)
            assert page.evaluate("fetch('/auth/state').then((r) => r.json())")["logged_in"]
            _enable_options(page, base, errors, monkeypatch, runtime)
            context.close()
            browser.close()
