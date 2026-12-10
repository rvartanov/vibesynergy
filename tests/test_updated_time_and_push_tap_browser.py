"""The header's one data time (#271) and a tapped push notification's own page (#262).

Phone first (390 px), synthetic data only. The service worker's `notificationclick` is
simulated the way the worker acts: a message to the open page, and a target left in Cache
Storage for a cold start.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from browser_helpers import portal_server, require_browser

from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import knowledge
from vibesynergy.store.schema import dataset_state

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}
SLUG = "evidence-recovery"
BODY = "# Herstel\n\nNa een harde training een rustige dag.\nSlaap telt mee."
NEW_BODY = "# Herstel\n\nNa een harde training twee rustige dagen.\nSlaap telt mee."


def _synced(runtime, **ages_h: float) -> None:
    now = utc_now()
    with runtime.engine.begin() as conn:
        for source, hours in ages_h.items():
            conn.execute(
                dataset_state.insert().values(
                    source=source, dataset="synthetic", last_success_at=now - timedelta(hours=hours)
                )
            )


def _change(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug=SLUG,
        author="user",
        title="Herstel na harde trainingen",
        body_md=BODY,
        topic="recovery",
        rules=[{"id": "REC-1", "text": "Na hard volgt rustig.", "grade": "B"}],
        sources=[{"id": "src-example-1", "citation": "Example A. Recovery days. 2020."}],
    )
    knowledge.propose_change(
        runtime.engine,
        kind="article",
        target=SLUG,
        rationale="Twee rustige dagen past beter bij de bron.",
        author="client:coach-runner",
        changes={"body_md": NEW_BODY},
        basis={"kind": "source", "source_id": "src-example-1", "detail": "review"},
    )


def _started(page) -> None:
    """The page has finished starting: its first page is drawn, after it read a waiting push
    target. The header (and its refresh button) is there long before that, so a test that
    leaves a target at that moment would have the still-starting page take it."""
    page.locator("[data-page-refresh-now]").wait_for(timeout=20000)
    page.locator("#view > *").first.wait_for(timeout=20000)


def _open(browser, base: str, path: str):
    context = browser.new_context(viewport=PHONE)
    page = context.new_page()
    page.goto(base + path, wait_until="domcontentloaded")
    _started(page)
    return page


def _fits(page) -> None:
    assert page.evaluate("() => document.documentElement.scrollWidth") <= PHONE["width"]


def test_header_says_one_data_time_and_names_a_stale_source(runtime) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _synced(runtime, garmin=8, withings=1)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = _open(browser, base, "/#/dashboard")
        line = page.locator(".page-refresh-line")
        page.locator("[data-page-refresh-time]").filter(has_text="Data from").wait_for(
            timeout=20000
        )
        text = line.inner_text()
        assert "Data from" in text and "Updated" not in text, text
        # The page's draw time is the tooltip, not a second visible time.
        assert (page.get_attribute("[data-page-refresh-time]", "title") or "").startswith(
            "Page drawn at"
        )
        stale = page.locator("[data-page-refresh-stale]")
        assert stale.is_visible() and stale.inner_text() == "Garmin 8 h old", stale.inner_text()
        assert stale.get_attribute("href") == "#/settings/data/sources"
        # One "updated" time on the page: the footer has none.
        assert "updated" not in page.locator("#foot").inner_text().lower()
        _fits(page)
        browser.close()


def test_header_has_no_warning_when_every_source_is_fresh(runtime) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _synced(runtime, garmin=1, strava=2)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = _open(browser, base, "/#/dashboard")
        page.locator("[data-page-refresh-time]").filter(has_text="Data from").wait_for(
            timeout=20000
        )
        assert not page.locator("[data-page-refresh-stale]").is_visible()
        browser.close()


def test_a_push_message_opens_the_change_it_is_about(runtime) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _change(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = _open(browser, base, "/#/dashboard")
        # The worker's message to the open (warm) page; an address on another site is ignored.
        page.evaluate(
            """(url) => navigator.serviceWorker.dispatchEvent(
                new MessageEvent("message", { data: { type: "open", url } }))""",
            "https://example.invalid/#/coach/log",
        )
        page.wait_for_timeout(300)
        assert page.evaluate("() => location.hash") == "#/dashboard"
        page.evaluate(
            """(url) => navigator.serviceWorker.dispatchEvent(
                new MessageEvent("message", { data: { type: "open", url } }))""",
            f"{base}/#/coach/methods/{SLUG}",
        )
        page.wait_for_function("() => location.hash === '#/coach/methods/evidence-recovery'")
        box = page.locator('[data-change="kb_change"]').first
        box.wait_for(timeout=20000)
        assert box.locator("[data-change-revert]").is_visible()
        assert box.locator(".change-comment-form summary").is_visible()
        _fits(page)
        browser.close()


def test_a_target_left_for_a_cold_start_is_opened_before_the_last_page(runtime) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    _change(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = _open(browser, base, "/#/dashboard")

        # One load takes the target: a second load started on top of it (a goto to the same
        # address is a full load in Chrome, and a reload right after it cuts that one off) can
        # read and delete the target and be thrown away before it sets the page.
        def leave(at_ms: str) -> None:
            page.evaluate(
                """async ([url, at]) => {
                    const cache = await caches.open("vibesynergy-pending-open");
                    const body = JSON.stringify({ url, at: Number(at) });
                    await cache.put("/__pending-open", new Response(body));
                }""",
                [f"{base}/#/coach/methods/{SLUG}", at_ms],
            )

        # A fresh target: the app starts on it, and reads it once.
        leave(str(int(utc_now().timestamp() * 1000)))
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function(
            "() => location.hash === '#/coach/methods/evidence-recovery'", timeout=20000
        )
        assert page.evaluate(
            """async () => {
                const cache = await caches.open('vibesynergy-pending-open');
                return !(await cache.match('/__pending-open'));
            }"""
        )
        # An old one (a tap long ago) is dropped, not followed.
        leave("1000")
        page.goto(base + "/#/dashboard", wait_until="domcontentloaded")  # a hash change only
        page.reload(wait_until="domcontentloaded")
        _started(page)  # it has read (and dropped) the old target by now
        assert page.evaluate("() => location.hash") == "#/dashboard"
        browser.close()


def test_the_worker_posts_a_message_and_keeps_navigate_as_fallback() -> None:
    from vibesynergy.portal.app import STATIC

    source = (STATIC / "sw.js").read_text()
    assert 'postMessage({ type: "open", url })' in source
    assert "caches.open(PENDING)" in source and ".navigate(url)" in source
    assert json.dumps("vibesynergy-pending-open") in source
