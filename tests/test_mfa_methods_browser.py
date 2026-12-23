"""Second step, several methods (#548), at 375 px with axe: an authenticator setup that
survives a reload, both methods on at once, and the sign-in that asks for the app first with
"send a code by mail instead". Synthetic data only."""

import json
import re

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy import mailer
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth

pytestmark = [pytest.mark.integration, pytest.mark.auth]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"


def _axe(page) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_setup_resumes_both_methods_and_sign_in_choice(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    sent: list[str] = []
    monkeypatch.setattr(mailer, "configured", lambda settings: True)
    monkeypatch.setattr(
        mailer,
        "send",
        lambda settings, to, subject, body, html=None: sent.append(body),
    )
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
            page.goto(base + "/login")
            page.locator("#email").fill(EMAIL)
            page.locator("#password").fill(GOOD)
            page.keyboard.press("Enter")
            page.wait_for_url(base + "/")

            # Start the authenticator setup, "switch app" (reload): the setup is still there,
            # with the same key and the code field focused.
            page.goto(base + "/#/settings/account")
            page.locator("#account-mfa-current").fill(GOOD)
            page.locator("[data-mfa=totp]").click()
            secret = page.locator("[data-totp-secret]").inner_text().replace(" ", "")
            page.reload()
            page.locator("[data-totp-secret]").wait_for()
            assert page.locator("[data-totp-secret]").inner_text().replace(" ", "") == secret
            assert page.evaluate("document.activeElement.id") == "totp-code"
            _axe(page)

            # Finish it with a code from that key, then add the code by mail next to it.
            page.locator("#totp-code").fill(auth._totp(secret, int(auth.time.time() // 30)))
            page.locator("[data-totp-confirm] button[type=submit]").click()
            page.locator(".backup-codes").wait_for()
            page.locator("[data-refresh]").click()
            page.locator("[data-mfa=totp-off]").wait_for()
            page.locator("#account-mfa-current").fill(GOOD)
            page.locator("[data-mfa=mail]").click()
            page.locator("[data-mfa=mail-off]").wait_for()
            assert auth.methods(auth.account(runtime.engine)) == ["totp", "mail"]
            assert page.locator("[data-mfa=totp-off]").is_visible()
            _axe(page)

            # A cancelled setup is gone after a reload.
            page.locator("#account-mfa-current").fill(GOOD)
            page.locator("[data-mfa=totp-off]").click()
            page.locator("[data-mfa=totp]").wait_for()
            page.locator("#account-mfa-current").fill(GOOD)
            page.locator("[data-mfa=totp]").click()
            page.locator("[data-mfa=totp-cancel]").click()
            # The reload would otherwise cut the request off.
            page.locator("[data-totp-secret]").wait_for(state="detached")
            page.reload()
            page.locator("[data-mfa=totp]").wait_for()
            assert page.locator("[data-totp-secret]").count() == 0
            # Turn the app back on for the sign-in check.
            auth.disable_totp(runtime.engine, runtime.settings, acc["id"])
            code_secret = auth.start_totp(runtime.settings, "x")
            auth.confirm_totp(
                runtime.engine,
                runtime.settings,
                acc["id"],
                auth._totp(code_secret, int(auth.time.time() // 30)),
                "x",
            )
            assert auth.methods(auth.account(runtime.engine)) == ["totp", "mail"]

            # Sign-in: the app first, and "send a code by mail instead".
            page.locator("[data-logout]").click()
            page.wait_for_url(re.compile(r"/login"))
            page.locator("#email").fill(EMAIL)
            page.locator("#password").fill(GOOD)
            page.keyboard.press("Enter")
            page.locator("[data-mfa-mail]").wait_for()
            assert "authenticator app" in page.locator("main, body").first.inner_text()
            assert not any("code:" in m for m in sent)
            _axe(page)
            page.locator("[data-mfa-mail]").click()
            page.get_by_text("We mailed you a code").wait_for()
            mailed = [m for m in sent if "code: " in m][-1].split("code: ", 1)[1][:6]
            page.locator("#code").fill(mailed)
            page.keyboard.press("Enter")
            page.wait_for_url(base + "/")
            assert not errors, errors
            context.close()
            browser.close()
