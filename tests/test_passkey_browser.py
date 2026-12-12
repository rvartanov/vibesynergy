"""Passkeys in a real browser (#405): Chrome's virtual authenticator (over CDP) stands in for
Face ID or a fingerprint. Add a passkey in Settings → Account, log out, log in with it while
two-step verification is on (no second step is asked), and remove it again. Phone width,
axe clean. A throwaway portal on localhost; nothing is mailed; synthetic data only.
"""

import json
import re

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth

pytestmark = [pytest.mark.integration, pytest.mark.auth]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"


def test_add_a_passkey_log_in_with_it_and_remove_it(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    secret = auth.start_totp(runtime.settings, "s1")
    backup = auth.confirm_totp(
        runtime.engine,
        runtime.settings,
        acc["id"],
        auth._totp(secret, int(auth.time.time() // auth.TOTP_STEP)),
        "s1",
    )
    with portal_server(create_portal_app(runtime)) as served:
        # A passkey needs a name, not an address: localhost is a secure context too.
        base = served.replace("127.0.0.1", "localhost")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(
                viewport={"width": 390, "height": 844}, locale="en-GB", color_scheme="dark"
            )
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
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

            # The usual way in first: password and the second step.
            page.goto(base + "/login")
            page.locator("#email").fill(EMAIL)
            page.locator("#password").fill(GOOD)
            page.keyboard.press("Enter")
            page.locator("#code").fill(backup[0])
            page.keyboard.press("Enter")
            page.wait_for_url(base + "/")

            # Settings → Account: add a passkey (the password again, once).
            page.goto(base + "/#/settings/account")
            page.locator("#passkey-name").wait_for()
            assert page.locator("#passkey-name").input_value()  # prefilled from the device
            page.locator("#passkey-name").fill("Test phone")
            page.locator("#passkey-current").fill(GOOD)
            page.get_by_role("button", name="Add a passkey").click()
            page.get_by_text("Passkey added").wait_for()
            assert "Test phone" in page.locator("[data-account-host]").inner_text()
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            # Log out: the address field offers the passkey (conditional UI), and Chrome's
            # virtual authenticator picks it at once. No second step is asked.
            page.locator("[data-logout]").click()
            page.wait_for_url(base + "/", timeout=30000)
            assert page.locator("#code").count() == 0
            assert page.evaluate("fetch('/auth/state').then((r) => r.json())")["logged_in"]

            # Without those suggestions: the button, the same way in.
            page.add_init_script(
                "PublicKeyCredential.isConditionalMediationAvailable = async () => false;"
            )
            page.goto(base + "/#/settings/account")
            page.locator("[data-logout]").click()
            page.wait_for_url(re.compile(r"/login$"))
            page.locator("[data-passkey]").wait_for()
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.locator("[data-passkey]").click()
            page.wait_for_url(base + "/")
            assert page.locator("#code").count() == 0

            # "Last used" shows; removing it asks once and leaves the password working.
            page.goto(base + "/#/settings/account")
            item = page.locator("[data-account-host] li", has_text="Test phone")
            item.wait_for()
            assert "last used" in item.inner_text()
            item.get_by_role("button", name="Remove").click()
            page.get_by_text("No passkeys yet.").wait_for()
            assert not errors, errors
            context.close()
            browser.close()
