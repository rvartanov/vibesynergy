"""The start page's first load stays small (#208): preferences are asked for once, the
English catalogue holds only the few labels that differ from their key, and the map library
and its stylesheet load only on an activity that has a route."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import portal_server, require_browser

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import today_in
from vibesynergy.derive import unify
from vibesynergy.model import Activity, Stream
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

LANGUAGE = "() => document.documentElement.lang"
MAP_DRAWN = """() => ({
  map: !!document.querySelector(".map.maplibregl-map canvas"),
  css: [...document.styleSheets].some((s) => (s.href || "").endsWith("maplibre-gl.css")),
})"""


def _seed(rt: Runtime) -> None:
    """One synthetic run with a short made-up route."""
    today = today_in(rt.settings.timezone)
    start = datetime(today.year, today.month, today.day, 7, tzinfo=UTC)
    run = Activity(
        "route1",
        start,
        today,
        "running",
        moving_s=600,
        elapsed_s=600,
        distance_m=2000,
        name="Synthetic loop",
        fit_id="synthetic-route-1",
    )
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="route",
        payload=b"s",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, [run], source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    samples = 60
    rt.parquet.write_stream(
        Stream(
            "synthetic-route-1",
            {
                "t": [start + timedelta(seconds=i * 10) for i in range(samples)],
                "lat": [10.0 + i * 0.0002 for i in range(samples)],
                "lon": [20.0 + i * 0.0001 for i in range(samples)],
                "hr": [130 + (i % 10) for i in range(samples)],
            },
        )
    )


def _poll(page, script: str, done, what: str, seconds: float = 20):
    # The portal's CSP allows no eval: poll with a function from here.
    deadline = time.time() + seconds
    value = None
    while time.time() < deadline:
        value = page.evaluate(script)
        if done(value):
            return value
        time.sleep(0.1)
    pytest.fail(f"timed out waiting for {what}: {value!r}")


def test_first_load_asks_once_and_loads_the_map_only_with_a_route(tmp_path, monkeypatch) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    config = tmp_path / "config.toml"
    config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    rt = Runtime.open(load_settings())
    rt.migrate()
    try:
        _seed(rt)
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for language in ("en", "nl"):
                context = browser.new_context(viewport={"width": 1280, "height": 900})
                context.add_init_script(
                    f"localStorage.setItem('vibesynergy-language', '{language}')"
                )
                context.route("**/tiles/**", lambda route: route.abort())  # no tile server
                page = context.new_page()
                seen: list[str] = []
                catalogue: dict[str, int] = {}

                def note(response, seen=seen, catalogue=catalogue) -> None:
                    url = response.url.split("?")[0]
                    seen.append(url)
                    if "/i18n/" in url:
                        catalogue[url.rsplit("/", 1)[1]] = len(response.body())

                page.on("response", note)
                page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
                page.locator("#view h1").first.wait_for(timeout=20000)
                page.wait_for_load_state("networkidle")
                assert _poll(page, LANGUAGE, lambda v, want=language: v == want, "lang") == language

                # app.js, nav.js and the start page share one answer.
                assert sum(url.endswith("/api/prefs") for url in seen) == 1, seen
                assert not [url for url in seen if "maplibre" in url], seen
                assert list(catalogue) == [f"{language}.json"], catalogue
                if language == "en":
                    assert catalogue["en.json"] < 2000, catalogue  # not 260 KB of key: key
                else:
                    assert catalogue["nl.json"] > 100_000, catalogue

                page.goto(base + "/#/activity/garmin:route1", wait_until="domcontentloaded")
                drawn = _poll(page, MAP_DRAWN, lambda v: v["map"] and v["css"], "the map")
                assert drawn == {"map": True, "css": True}
                assert [url for url in seen if url.endswith("maplibre-gl.mjs")], seen
                # Once, before the portal's own stylesheets (as it was in index.html).
                order = page.evaluate(
                    "() => [...document.querySelectorAll('link[rel=stylesheet]')]"
                    ".map((l) => l.href.split('/').pop())"
                )
                assert order.count("maplibre-gl.css") == 1 and order[0] == "maplibre-gl.css"
                context.close()
            browser.close()
    finally:
        rt.close()


def test_a_page_asks_the_same_thing_once_while_it_is_loading(runtime) -> None:
    """Parts of a page that need the same answer at the same time share one request
    (js/api.js); Settings → Sources asked for the history four times."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for route in ("dashboard", "settings/sources", "settings/system", "settings/coach"):
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            running: set[str] = set()
            twice: list[str] = []

            def start(request, running=running, twice=twice) -> None:
                if request.method == "GET" and "/api/" in request.url:
                    if request.url in running:
                        twice.append(request.url)
                    running.add(request.url)

            page.on("request", start)
            page.on(
                "requestfinished", lambda request, running=running: running.discard(request.url)
            )
            page.goto(f"{base}/#/{route}")
            page.locator("#view h1").first.wait_for(timeout=20000)
            page.wait_for_load_state("networkidle")
            assert not twice, (route, twice)
            page.close()
        browser.close()


def test_a_page_drawn_again_does_not_wait_for_a_read_that_hangs(runtime) -> None:
    """Leaving a page whose read hangs, and coming straight back, asks again."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(service_workers="block").new_page()
        asked: list[str] = []

        def answer(route) -> None:
            asked.append(route.request.url)
            if len(asked) > 1:  # the first one is never answered
                route.continue_()

        page.route("**/api/recovery*", answer)
        with page.expect_request("**/api/recovery*"):
            page.goto(f"{base}/#/recovery")
        page.evaluate("location.hash = '#/nonexistent'")
        page.wait_for_function("() => document.querySelector('#view h1')")
        page.evaluate("location.hash = '#/recovery'")
        page.locator("#view[data-page=recovery] [data-period-picker]").first.wait_for()
        assert len(asked) == 2
        browser.close()


def test_check_for_updates_says_when_there_was_no_answer(runtime, monkeypatch) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    from vibesynergy.query import about

    never = {"at": 0.0, "value": None, "failed_at": None, "running": None}
    monkeypatch.setattr(about, "_UPDATES", never)
    monkeypatch.setattr(about, "_ask", lambda: None)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 375, "height": 800})
        page.goto(f"{base}/#/settings/system?section=about")
        page.locator("[data-update-check]").click()
        page.get_by_text("GitHub did not answer. Try again later.").wait_for()
        assert page.evaluate("document.activeElement.matches('[data-update-check]')")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()


def test_the_app_stays_when_the_server_cannot_be_reached(runtime) -> None:
    """#1177: no reload into the offline page, clear words, and it goes on by itself."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        page = context.new_page()
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if "manual/weight" in r.url else None)
        page.goto(f"{base}/#/dashboard")
        page.locator("#view[data-rendered-route='#/dashboard']").wait_for()
        page.wait_for_function("() => Boolean(navigator.serviceWorker.controller)")

        # A page that was not loaded before.
        context.set_offline(True)
        page.evaluate("location.hash = '#/gear'")
        page.locator("[data-no-connection]").wait_for()
        assert page.locator("header.top .quick-add").count() == 1
        assert page.evaluate("document.documentElement.scrollWidth") <= 375
        context.set_offline(False)
        page.locator("#view[data-rendered-route='#/gear']").wait_for()

        # Saving: what was typed stays, and nothing is sent or sent again.
        page.locator(".quick-add").click()
        dialog = page.locator("dialog.quick-dialog[open]")
        dialog.get_by_role("button", name="Measurement").click()
        dialog.locator("[name=kg]").fill("71")
        context.set_offline(True)
        save = dialog.get_by_role("button", name="Save", exact=True)
        save.click()
        error = dialog.locator("[data-quick-error]")
        error.get_by_text("nothing was saved").wait_for()
        assert dialog.locator("[name=kg]").input_value() == "71" and not sent
        context.set_offline(False)
        page.route("**/manual/weight*", lambda route: route.abort())
        save.click()
        error.get_by_text("not confirmed as saved").wait_for()
        page.unroute("**/manual/weight*")
        page.wait_for_timeout(500)
        assert dialog.locator("[name=kg]").input_value() == "71" and len(sent) == 1

        # Opened without a connection: the offline page opens the same address again.
        context.set_offline(True)
        page.reload(wait_until="domcontentloaded")
        link = page.locator("[data-again]")
        link.wait_for()
        assert page.evaluate("document.querySelector('[data-again]').href").endswith("/#/gear")
        context.set_offline(False)
        page.locator("#view[data-rendered-route='#/gear']").wait_for(timeout=40000)
        browser.close()
