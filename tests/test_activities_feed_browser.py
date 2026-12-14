"""Training → Activities as a feed of cards: per activity its sport, name, day and sources,
the key figures large, the route on a small map (tiles and an SVG line, fetched when the card
comes into view) and the first photos with how many more. A wide screen may switch to the
table, kept on the device. Phone and wide, axe clean, nothing sideways.

Made-up activities and photos; the route and the map tiles are served by the test."""

from __future__ import annotations

import io
import json
import os

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from PIL import Image
from test_activities_phone_browser import _seed, _sideways
from test_workout_media import picture

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news, workout_media

pytestmark = pytest.mark.integration
SHOTS = os.environ.get("VS_SHOTS")
ROUTE = [[52.0 + i * 0.0004, 5.0 + (i % 20) * 0.0006] for i in range(60)]


def _tile() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (256, 256), (226, 232, 224)).save(out, "PNG")
    return out.getvalue()


def _serve(page) -> None:
    tile = _tile()
    page.route(
        "**/api/activity-route*",
        lambda route: route.fulfill(json={"data": {"route": ROUTE}, "meta": {}}),
    )
    page.route("**/tiles/**", lambda route: route.fulfill(body=tile, content_type="image/png"))


@pytest.mark.parametrize("width", [390, 1280])
def test_activities_are_cards_with_figures_map_and_photos(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime)
    release_news.news(runtime.engine)
    for i in range(5):
        workout_media.add(runtime.engine, runtime.raw.blobs, "garmin:act-1", picture(i))
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        _serve(page)
        page.goto(f"{base}/#/activities")
        first = page.locator(".act-cards .act-card").first
        first.wait_for(timeout=20000)
        assert page.locator(".act-card").count() == 8

        # The key figures, large, with their names.
        figures = first.locator(".act-figures")
        names = figures.locator("dt").all_inner_texts()
        assert names[:3] == ["Distance", "Time", "Pace"], names
        assert "km" in figures.locator("dd").first.inner_text()

        # The route on a map: tiles under an SVG line, with a credit; filled when in view.
        page.locator(".act-card .act-map:not([hidden]) .act-map-line").first.wait_for(timeout=20000)
        drawn = page.locator(".act-card .act-map:not([hidden])").first
        assert drawn.get_attribute("role") == "img" and drawn.get_attribute("aria-label")
        assert drawn.locator("img.act-map-tile").count() >= 1
        assert "OpenStreetMap" in drawn.inner_text()

        # Photos: the first three, and how many more, as one link to the activity.
        photos = first.locator("a.act-photos")
        assert photos.get_attribute("aria-label") == "5 photos"
        assert photos.locator("img").count() == 3
        assert photos.locator(".act-photo-more").inner_text() == "+2"
        page.wait_for_function(
            "() => [...document.querySelectorAll('.act-photos img')]"
            ".every((i) => i.complete && i.naturalWidth > 0)"
        )

        layout_settled(page, width)
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert _sideways(page) <= 1
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/activities-feed-{width}.png")

        # A wide screen may switch to the table; the choice is kept.
        if width > 600:
            page.get_by_role("button", name="Table").click()
            page.locator("table.activities tbody tr").first.wait_for(timeout=10000)
            page.reload()
            page.locator("table.activities tbody tr").first.wait_for(timeout=20000)
            page.get_by_role("button", name="Cards").click()
            page.locator(".act-cards .act-card").first.wait_for(timeout=10000)
        else:
            assert page.locator("[data-act-layout]").count() == 0
        assert not errors, errors
        browser.close()
