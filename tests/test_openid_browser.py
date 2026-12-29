"""Your own sign-in service in a real browser (#1139): connect it in Settings → Account with a
yes, log in with the button, disconnect. Phone width, axe clean. A throwaway portal and a
made-up service on this computer; synthetic data only."""

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from openid_helpers import CLIENT, SECRET, fake_service

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import auth, openid_sign_in

pytestmark = [pytest.mark.integration, pytest.mark.auth]

EMAIL = "athlete@example.com"
GOOD = "lange-zin-met-fietsen-2027"


def test_connect_log_in_and_disconnect(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    acc = auth.create_account(runtime.engine, EMAIL)
    auth.set_password(runtime.engine, acc["id"], GOOD)
    with fake_service() as service, portal_server(create_portal_app(runtime)) as served:
        base = served.replace("127.0.0.1", "localhost")
        runtime.settings.server["canonical_url"] = base
        openid_sign_in.configure(
            runtime.engine, runtime.settings, service.issuer, CLIENT, SECRET, "Example"
        )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(
                viewport={"width": 390, "height": 844}, locale="en-GB", color_scheme="dark"
            )
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def clean() -> None:
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            # Not connected yet: the button says so, and the usual way in works.
            page.goto(base + "/login")
            page.get_by_role("button", name="Log in with Example").click()
            page.get_by_text("not connected to this service yet").wait_for()
            assert "service=" not in page.url
            clean()
            page.locator("#email").fill(EMAIL)
            page.locator("#password").fill(GOOD)
            page.keyboard.press("Enter")
            page.wait_for_url(base + "/")

            # Connect: the password, the service, and a yes to the name it gave.
            page.goto(base + "/#/settings/account")
            page.locator("#service-current").fill(GOOD)
            page.get_by_role("button", name="Connect", exact=True).click()
            page.get_by_text("Example says you are Person A").wait_for()
            clean()
            page.get_by_role("button", name="Connect", exact=True).click()
            page.get_by_text("Connected. Next time").wait_for()
            clean()

            page.locator("[data-logout]").click()
            page.get_by_role("button", name="Log in with Example").click()
            page.wait_for_url(base + "/")

            # Disconnect from a session that came through the service: back to the login page.
            page.goto(base + "/#/settings/account")
            page.get_by_text("Connected as Person A").wait_for()
            page.locator("#service-current").fill(GOOD)
            page.get_by_role("button", name="Disconnect", exact=True).click()
            page.wait_for_url(base + "/login")

            # The service is gone: only its button fails.
            service.error = "access_denied"
            page.get_by_role("button", name="Log in with Example").click()
            page.get_by_text("does not let you use VibeSynergy").wait_for()
            assert errors == []
            browser.close()
