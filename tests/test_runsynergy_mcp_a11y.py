"""The RunSynergy card and its messages in a real browser (#166): linked with roles per group,
Unlink by keyboard, a message under Waiting for you, axe clean and nothing wider than a
phone. A fake RunSynergy and made-up groups only."""

import json
import time
from datetime import timedelta

from browser_helpers import axe_script, portal_server, require_browser, run_axe
from runsynergy_mcp_fake import BASE, FakeRunSynergy, week_item

from vibesynergy.core import config_edit
from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.sources.runsynergy import mcp_link


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def _linked(runtime, fake: FakeRunSynergy) -> None:
    """A link as the OAuth flow leaves it, with tokens the fake knows."""
    store = mcp_link.store_for(runtime.settings.secrets_dir)
    server = mcp_link.discover(BASE, fake.sync_client())
    fake.access["access-made-up"] = 1
    fake.refresh["refresh-made-up"] = 1
    store.set(mcp_link.CLIENT, {"client_id": "client-1", "redirect_uri": "x", "issuer": BASE})
    store.set(mcp_link.SERVER, server)
    store.set(
        mcp_link.TOKENS,
        {
            "access_token": "access-made-up",
            "refresh_token": "refresh-made-up",
            "expires_at": time.time() + 3600,
        },
    )
    config_edit.apply_changes(
        runtime.settings.config_path, {"sources": {"runsynergy": {"enabled": True}}}
    )


def test_runsynergy_card_and_messages_by_keyboard(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    fake = FakeRunSynergy()
    fake.install(monkeypatch)
    _linked(runtime, fake)
    runtime.sync.sync("runsynergy")
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 375):
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/inbox")
            message = page.locator("[data-runsynergy-message]").first
            message.wait_for()
            assert "Run group" in message.inner_text()
            _clean(page, width)
            page.goto(f"{base}/#/settings/sources")
            roles = page.locator("[data-runsynergy-roles]")
            roles.wait_for(state="attached")
            assert "Run group: loper" in roles.inner_text()
            assert "Track group: coach" in roles.inner_text()
            roles.scroll_into_view_if_needed()
            _clean(page, width)
            assert not errors, errors
            context.close()
        # Unlink by keyboard, after the confirmation.
        context = browser.new_context(viewport={"width": 375, "height": 800})
        page = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto(f"{base}/#/settings/sources")
        unlink = page.locator("[data-unlink-runsynergy]")
        unlink.wait_for(state="attached")
        unlink.focus()
        page.keyboard.press("Enter")
        page.locator("[data-connect-runsynergy]").wait_for(state="attached")
        assert not mcp_link.linked(mcp_link.store_for(runtime.settings.secrets_dir))
        assert fake.revoked == {1}
        context.close()
        browser.close()


def test_role_choice_by_keyboard_brings_the_runner_trainings_in_as_events(runtime, monkeypatch):
    """#425: tick "Ik ben atleet" with the keyboard; the trainings he joins appear as calendar
    items marked "Uit RunSynergy" whose sheet keeps them read only (#424 phase b), axe clean
    on a phone."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    from vibesynergy.query import runsynergy

    fake = FakeRunSynergy()
    fake.install(monkeypatch)
    # The sync keeps trainings from today on: put the training on tomorrow, whatever weekday
    # the test runs on, in the portal's own timezone.
    soon = today_in(runtime.settings.timezone) + timedelta(days=1)
    fake.weeks = {
        (soon - timedelta(days=soon.weekday())).isoformat(): [week_item(41, soon.isoformat())]
    }
    _linked(runtime, fake)
    runtime.sync.sync("runsynergy")
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/settings/sources")
        choice = page.locator("[data-runsynergy-role-choice]")
        choice.wait_for(state="attached")
        athlete = choice.get_by_label("Ik ben atleet")
        assert not athlete.is_checked()
        athlete.focus()
        page.keyboard.press("Space")
        page.locator("[data-connect-status]").get_by_text("Opgeslagen").first.wait_for()
        assert runsynergy.roles(runtime.engine) == {"athlete"}
        choice.scroll_into_view_if_needed()
        _clean(page, 375)
        # Since #424 phase b the trainings are calendar items: marked in the calendar, and
        # their sheet keeps RunSynergy's part read only.
        from sqlalchemy import select

        from vibesynergy.store.schema import calendar_item

        with runtime.engine.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    select(calendar_item).where(calendar_item.c.deleted_at.is_(None))
                ).mappings()
                if (r["links"] or {}).get("runsynergy")
            ]
        assert rows
        first = min(rows, key=lambda r: r["date"])
        page.goto(f"{base}/#/schedule?view=week&list=1&date={first['date'].isoformat()}")
        # The week view (#424 phase c): the origin is a named icon on the item.
        item = page.locator(f"#view .wv-items [data-item-open^='{first['id']}']").first
        item.wait_for()
        mark = item.locator(".cal-ic[data-icon='runsynergy']")
        assert mark.get_attribute("aria-label") == "Uit RunSynergy"
        item.focus()
        page.keyboard.press("Enter")
        sheet = page.locator("dialog.item-sheet[open]")
        sheet.wait_for()
        assert sheet.locator(".from-runsynergy").inner_text() == "Uit RunSynergy"
        assert not sheet.locator("input[name=name]").count()
        assert sheet.locator("textarea[name=notes]").is_enabled()
        _clean(page, 375)
        assert not errors, errors
        context.close()
        browser.close()
