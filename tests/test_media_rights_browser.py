"""Settings → Sharing → Photos and videos (#624): per token three switches, folded away when
there is no right, keyboard use, taking a right away at once, the details with the audit,
axe clean and no sideways scroll at 390 and 320 px. A throwaway portal, synthetic data."""

import json

import pytest
from browser_helpers import axe_script, forget_open_parts, portal_server, require_browser, run_axe

from vibesynergy.api import oauth
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration


def test_the_rights_card_at_phone_width(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})
    oauth.create_personal_access_token(
        runtime.engine, "Example agent", scopes=["read", "media.read", "media.delete"], days=30
    )
    oauth.create_personal_access_token(runtime.engine, "Idle token", scopes=["read"], days=30)
    token = next(
        row
        for row in oauth.list_personal_access_tokens(runtime.engine)
        if row["name"] == "Example agent"
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (390, 320):
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, found=errors: found.append(str(exc)))
            page.goto(f"{base}/#/settings/sharing")
            card = page.locator("[data-media-rights]")
            card.wait_for()
            page.wait_for_load_state("networkidle")
            row = card.locator(f"[data-media-row='pat:{token['id']}']")
            # Only the token with a right is in the list; the other one is folded away.
            assert card.locator("> ul > li").count() == 1
            assert row.get_by_label("Look: Example agent").is_checked()
            assert not row.get_by_label("Add and edit: Example agent").is_checked()
            assert row.get_by_label("Hide: Example agent").is_checked()
            row.locator("summary").click()
            if width == 390:
                row.get_by_text("Nothing yet.").wait_for()
            else:  # the right taken away at the first width is in the audit now
                row.get_by_text("right taken away: Hide").wait_for()
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1
            # Taking a right away by keyboard works at once.
            switch = row.get_by_label("Hide: Example agent")
            switch.focus()
            page.keyboard.press("Space")
            page.get_by_text("Right taken away.").first.wait_for()
            stored = next(
                r
                for r in oauth.list_personal_access_tokens(runtime.engine)
                if r["id"] == token["id"]
            )
            assert "media.delete" not in stored["scopes"]
            assert "media.read" in stored["scopes"]
            assert not errors, errors
            # Put it back for the next width (token scopes, not the portal).
            oauth.update_personal_access_token_scopes(
                runtime.engine, "Example agent", add=["media.delete"]
            )
            context.close()
        browser.close()
