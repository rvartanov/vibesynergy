"""Settings → System → Addresses on a phone (#231): fits 375 px, warns about an address only
reachable inside the own network, saves after "Save anyway".

Skipped without Chrome or Playwright. Uses a throwaway config and data directory and its own
ports. The address is a private IP literal, so the check needs no DNS.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from browser_helpers import free_port, portal_server, require_browser, serve

pytestmark = pytest.mark.integration

PRIVATE = "https://10.0.0.5"


def test_addresses_form_on_a_phone(tmp_path: Path) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    from vibesynergy.core.config import load_settings

    vibesynergy = str(Path(sys.executable).parent / "vibesynergy")
    portal_port = free_port()
    config = tmp_path / "config.toml"
    config.write_text(
        '[user]\ntimezone = "Europe/Amsterdam"\n'
        f"[portal]\nport = {portal_port}\nauth = false\n[sources.demo]\nenabled = true\n"
    )
    env = {
        **os.environ,
        "VIBESYNERGY_CONFIG": str(config),
        "VIBESYNERGY_DATA_DIR": str(tmp_path / "data"),
    }
    subprocess.run([vibesynergy, "init"], env=env, check=True, capture_output=True, text=True)
    with serve(env, portal_port=portal_port) as served, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 375, "height": 800})
        page.goto(f"{served.portal}/#/settings/system")
        form = page.locator("[data-addresses]")
        form.wait_for()
        form.scroll_into_view_if_needed()
        box = form.bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= 375
        assert page.evaluate("document.documentElement.scrollWidth") <= 375
        form.locator("[name=canonical_url]").fill(PRIVATE)
        form.locator("[name=share_links]").select_option("own")
        save = form.locator("[data-address-save]")
        save.click()
        warning = form.locator("[data-address-warning]")
        warning.wait_for(state="visible")
        assert "inside your own network" in warning.inner_text()
        assert save.inner_text() == "Save anyway"
        assert "share_links" not in config.read_text()  # nothing saved yet
        save.click()
        page.wait_for_function(
            "() => document.querySelector('[data-share-base]')?.textContent.includes('10.0.0.5')"
        )
        server = load_settings(config).server
        assert server["canonical_url"] == PRIVATE and server["share_links"] == "own"
        browser.close()


def test_a_shared_coach_page_only_offers_what_works(runtime) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    from vibesynergy.core.timeutil import today_in
    from vibesynergy.portal import share
    from vibesynergy.portal.app import create_portal_app
    from vibesynergy.query import coach_workouts, kb_seeds

    kb_seeds.sync(runtime.engine, create_only=True)
    said = coach_workouts.coach_write(
        runtime.engine,
        entry_type="note",
        summary="A made-up message.",
        for_date=today_in(runtime.settings.timezone),
        author="client:coach",
        idempotency_key="shared-note",
    )
    code, _ = share.create(runtime.engine, "person-a", ["coach"], can_write=True)
    refused: list[str] = []
    with (
        portal_server(create_portal_app(runtime)) as base,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 375, "height": 800})
        page.on("response", lambda r: refused.append(r.url) if r.status >= 400 else None)
        page.goto(f"{base}/vibesynergy/share/{code}/#/coach")
        page.get_by_text("A made-up message.").first.wait_for()
        owner = "main textarea, main form, [data-retract], [data-change-revert], [data-profile]"
        assert page.locator(owner).count() == 0
        page.goto(f"{base}/vibesynergy/share/{code}/#/coach/report/{said['id']}")
        page.locator("[data-coach-tab] .coach-entry").get_by_text("A made-up message.").wait_for()
        assert page.locator(owner).count() == 0
        # A visitor reads who wrote it as a name, and nothing speaks to them as the owner.
        report = page.locator("main").text_content() or ""
        assert "client:coach" not in report and "Written by: AI coach" in report
        assert "your AI coach" not in report and "All messages from the AI coach" in report
        page.goto(f"{base}/vibesynergy/share/{code}/#/coach/prompts")
        page.locator("article.kb-method details summary").first.click()
        page.locator("article.kb-rule").first.wait_for()
        assert page.locator(owner).count() == 0
        page.goto(f"{base}/vibesynergy/share/{code}/#/coach/log")
        first = page.locator(".coach-log-entry summary").first
        first.wait_for()
        assert "Memory" not in page.locator("#log-filter").inner_text()
        first.click()
        page.locator("[data-diff] h4").first.wait_for()
        assert page.locator("[data-revert], #coach-archive").count() == 0
        assert not [url for url in refused if re.search("coach-log|archive|report|knowledge", url)]
        browser.close()


def test_a_link_for_one_page_opens_on_its_own_content(runtime) -> None:
    """Calendar, diary and planning alone (#1177): no empty start page, no tab that can't load."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    from vibesynergy.portal import share
    from vibesynergy.portal.app import create_portal_app

    refused: list[str] = []
    with (
        portal_server(create_portal_app(runtime)) as base,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)

        def opened(pages: list[str], route: str = ""):
            code, _ = share.create(runtime.engine, "person-a", pages)
            page = browser.new_page(viewport={"width": 375, "height": 800})
            page.on("response", lambda r: refused.append(r.url) if r.status == 403 else None)
            page.goto(f"{base}/vibesynergy/share/{code}/{route}")
            page.locator("#view[data-rendered-route]").wait_for()
            assert page.evaluate("document.documentElement.scrollWidth") <= 375
            assert "Every block is hidden" not in page.locator("main").inner_text()
            return page

        page = opened(["calendar"])
        page.locator("[data-shared-events] h2").wait_for()
        page = opened(["diary"])
        page.get_by_role("heading", name="Diary", exact=True).wait_for()
        assert page.locator('a[href="#/dashboard"]').count() == 0
        page = opened(["diary"], "#/dashboard")
        page.wait_for_function("() => location.hash === '#/diary'")
        refused.clear()  # only the plan's page is about calls it may not make
        page = opened(["planning"], "#/planning/builder")
        page.wait_for_function("() => location.hash === '#/planning/events'")
        page.locator("[data-plan-download]").wait_for()
        assert page.locator('a[href="#/planning/builder"]').count() == 0
        assert not refused
        browser.close()
