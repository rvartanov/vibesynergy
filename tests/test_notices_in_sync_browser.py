"""The notices at the top, the number at the bell and the list under it agree: a notice that
goes away stays on the bell, following one takes it off, and "Mark all as read" clears it.
The notices are made up."""

from __future__ import annotations

import json
import os

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import inbox

pytestmark = pytest.mark.integration


def test_top_bell_and_list_agree(runtime, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    now = utc_now().isoformat()
    advice = {
        "key": "advice:made-up",
        "kind": "advice",
        "level": "info",
        "version": "3",
        "text": "Made-up advice",
        "at": now,
        "link": "#/coach",
    }
    problem = {
        "key": "made-up:warn",
        "kind": "notice",
        "level": "warn",
        "text": "Made-up warning",
        "since": now,
        "link": "#/settings",
    }
    missing = {
        "kind": "horizon_missing",
        "title": "Core",
        "date": "2026-11-05",
        "link": "#/schedule?view=week",
    }
    monkeypatch.setattr(inbox, "_notices", lambda rt, today: [dict(missing)])
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.clock.install()
        page.route(
            "**/api/alerts",
            lambda route: route.fulfill(json={"data": {"open": [problem], "recent": [advice]}}),
        )
        page.goto(f"{base}/#/dashboard")
        top = page.locator(".header-warn-notices > *")
        bell = page.locator("[data-inbox-count]")
        expect(top).to_have_count(2, timeout=20000)
        expect(bell).to_have_text("3")
        # Closed or gone by itself: not read, so the bell keeps it.
        top.first.get_by_role("button").click()
        expect(top).to_have_count(1)
        page.mouse.move(5, 700)
        page.evaluate("document.activeElement?.blur()")
        page.clock.run_for(20_000)
        expect(top).to_have_count(0)
        expect(bell).to_have_text("3")

        page.goto(f"{base}/#/inbox")
        rows = page.locator("#inbox-notices ~ .inbox-list li")
        expect(rows).to_have_count(3)
        new = page.locator("#inbox-notices ~ .inbox-list .inbox-new")
        expect(new).to_have_count(3)
        assert not run_axe(page), json.dumps(run_axe(page), indent=2)
        if folder := os.environ.get("PART_SHOT"):
            page.screenshot(path=f"{folder}/notices.png")
        # Following one reads that one.
        rows.filter(has_text="Made-up warning").get_by_role("link").click()
        page.wait_for_url("**/#/settings**")
        expect(bell).to_have_text("2")
        page.goto(f"{base}/#/inbox")
        expect(new).to_have_count(2)
        page.get_by_role("button", name="Mark all as read").click()
        expect(new).to_have_count(0)
        expect(rows).to_have_count(3)
        expect(bell).to_be_hidden()
        expect(page.get_by_role("button", name="Mark all as read")).to_have_count(0)
        # Another device, with nothing closed there: read is read.
        page.evaluate("localStorage.removeItem('vibesynergy-dismissed-alerts')")
        page.reload()
        expect(rows).to_have_count(3)
        expect(top).to_have_count(0)
        # A new version of the advice is news again, at the top and at the bell.
        advice.update(version="4", at=page.evaluate("new Date(Date.now() + 1000).toISOString()"))
        page.evaluate("window.dispatchEvent(new Event('vibesynergy-alerts'))")
        expect(top).to_have_count(1)
        expect(bell).to_have_text("1")
        context.close()
        browser.close()
