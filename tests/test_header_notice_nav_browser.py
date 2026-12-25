"""A long notice in the header never squeezes the menu (#615): at 1280 and 1024 px the notice
sits on its own row below the bar, the five homes do not overlap each other or the buttons,
and axe is clean. The notice text is made up."""

from __future__ import annotations

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.config import load_settings
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

LONG = (
    "Advice for today updated at 13:48, after your workout: the made-up session was easier "
    "than planned, so tomorrow keeps its easy run and the long made-up note goes on and on "
    "to make the notice as wide as it can get on a desktop screen."
)
ALERTS = {
    "data": {
        "open": [
            {
                "key": "made-up:advice",
                "kind": "advice",
                "state": "green",
                "level": "warn",
                "text": LONG,
                "link": "#/dashboard",
            },
            {
                "key": "made-up:notice",
                "kind": "notice",
                "level": "warn",
                "text": LONG,
                "link": "#/settings",
            },
        ],
        "recent": [],
    }
}

BOXES = """() => {
  const box = (el) => { const r = el.getBoundingClientRect();
    return {left: r.left, right: r.right, top: r.top, bottom: r.bottom}; };
  const items = [...document.querySelectorAll(
    'header.top .brand, header.top nav.homes .home-link, header.top .inbox-link, '
    + 'header.top .gear, header.top .more-toggle')]
    .filter((el) => el.getClientRects().length)
    .map((el) => ({name: (el.getAttribute('aria-label') || el.textContent).trim(), ...box(el)}));
  const header = box(document.querySelector('header.top'));
  const notices = [...document.querySelectorAll('.header-warn-notices')].map(box);
  return {items, header, notices};
}"""


def _overlaps(a: dict, b: dict) -> bool:
    return (
        a["left"] < b["right"] - 0.5
        and b["left"] < a["right"] - 0.5
        and (a["top"] < b["bottom"] - 0.5 and b["top"] < a["bottom"] - 0.5)
    )


@pytest.mark.parametrize("width", [1280, 1024, 900, 640])
def test_long_notice_sits_below_the_bar(tmp_path, monkeypatch, width) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    config = tmp_path / "config.toml"
    config.write_text('[user]\ntimezone = "Europe/Amsterdam"\n')
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    rt = Runtime.open(load_settings())
    rt.migrate()
    try:
        with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            page.route(
                "**/alerts",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(ALERTS)
                ),
            )
            page.goto(base + "/#/dashboard", wait_until="domcontentloaded")
            page.locator("[data-advice-notice]").wait_for(timeout=20000)
            page.wait_for_function(
                "() => document.querySelectorAll('header.top nav.homes .home-link').length >= 5"
            )
            boxes = page.evaluate(BOXES)
            items = boxes["items"]
            assert len(items) >= 9, items
            for i, a in enumerate(items):
                for b in items[i + 1 :]:
                    assert not _overlaps(a, b), (width, a["name"], b["name"])
            homes = [x for x in items if x["name"] in ("Today", "Plan", "Training")]
            assert len(homes) == 3
            # Every menu item sits on one row, above the notices.
            first_notice = min(n["top"] for n in boxes["notices"])
            assert all(x["bottom"] <= first_notice + 0.5 for x in items), (width, first_notice)
            # Each home keeps its label whole: the box is as wide as its text.
            fits = page.evaluate(
                "() => [...document.querySelectorAll('header.top nav.homes .home-link')]"
                ".every((a) => a.scrollWidth <= a.clientWidth + 1)"
            )
            assert fits, width
            assert page.evaluate(
                "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            )
            violations = run_axe(page)
            assert violations == [], [(v["id"], v["help"]) for v in violations]
            browser.close()
    finally:
        rt.close()
