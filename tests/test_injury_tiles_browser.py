# ruff: noqa: F811
"""Today's complaint tiles next to the check-in (#911) at phone width: one per open complaint,
rated with one tap into the injury log, gone once resolved. Axe clean, Dutch and English.
Synthetic data."""

import pytest
from browser_helpers import (
    axe_at_top,
    axe_script,
    describe_violations,
    portal_server,
    require_browser,
)
from test_chat import DAY, NOW, rt  # noqa: F401
from test_chat_functions import freeze

from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal

pytestmark = pytest.mark.integration
TILE = "[data-injury-tile]"
BLOCKS = "els => els.map((el) => el.dataset.block)"


@pytest.fixture
def phone(rt, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(rt.settings.data_dir, {"language": "en"})
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        page.url_today = f"{base}/#/today"
        try:
            yield page
        finally:
            browser.close()


def _open(page) -> None:
    page.goto("about:blank")
    page.goto(page.url_today)
    page.locator("[data-say-box]").wait_for(state="attached")  # hidden in a closed tile


def _saved(tile) -> None:
    tile.locator("[data-injury-status]", has_text="Saved.").wait_for()


def test_each_open_complaint_is_rated_next_to_the_check_in(rt, phone) -> None:
    from datetime import timedelta

    before = DAY - timedelta(days=1)
    knee = journal.log_injury(
        rt.engine, today=before, body_part="knee", side="left", pain=3, advice="Run easy."
    )["id"]
    journal.log_injury(rt.engine, today=before, kind="illness", title="Cold")
    calf = journal.log_injury(
        rt.engine, today=before, body_part="calf", side="right", notes_text="Stiff"
    )["id"]

    _open(phone)
    blocks = phone.eval_on_selector_all("[data-block]", BLOCKS)
    assert blocks[:3] == ["advice", "checkin", "complaints"]
    assert phone.locator(TILE).count() == 3
    tile = phone.locator(f'[data-injury-tile="{knee}"]')
    assert "Left knee" in tile.inner_text()
    assert "3/10" in tile.inner_text() and "Run easy." in tile.inner_text()
    assert tile.locator('[aria-pressed="true"]').count() == 0

    # Words typed in the say-it box stay while a tile saves.
    phone.fill("[data-say-box] textarea", "Slept badly")
    tile.locator('[data-today="worse"]').click()
    _saved(tile)
    assert tile.locator('[data-today="worse"]').get_attribute("aria-pressed") == "true"
    assert phone.evaluate("() => document.activeElement.dataset.today") == "worse"
    assert phone.input_value("[data-say-box] textarea") == "Slept badly"
    items = {i["id"]: i for i in journal.injuries(rt.engine, DAY)}
    entry = items[knee]["pain_log"][-1]
    assert (entry["date"], entry["pain"], entry["course"]) == (str(DAY), 3, "worse")

    # Never scored: the first answer is the score, nothing is made up.
    first = phone.locator(f'[data-injury-tile="{calf}"]')
    first.locator("[data-pain-today] select").select_option("2")
    assert {i["id"]: i for i in journal.injuries(rt.engine, DAY)}[calf]["latest_pain"] is None
    first.locator("[data-pain-today] button").click()
    _saved(first)
    assert first.locator("[data-today]").count() == 3
    assert {i["id"]: i for i in journal.injuries(rt.engine, DAY)}[calf]["latest_pain"] == 2

    # The score changes on the tile; what else the day's entry says stays (#959).
    change = tile.locator("[data-pain-open]")
    assert not tile.locator("[data-pain-today]").is_visible()
    change.click()
    assert change.get_attribute("aria-expanded") == "true"
    assert tile.locator("[data-pain-today] select").input_value() == "3"
    violations = axe_at_top(phone)
    assert not violations, describe_violations(violations)
    assert phone.evaluate("() => document.documentElement.scrollWidth") <= 390
    tile.locator("[data-pain-today] select").select_option("5")
    tile.locator("[data-pain-today] button").click()
    tile.locator(".complaint-score", has_text="5/10").wait_for()
    _saved(tile)
    assert phone.evaluate("() => 'painOpen' in document.activeElement.dataset")
    entry = {i["id"]: i for i in journal.injuries(rt.engine, DAY)}[knee]["pain_log"][-1]
    assert (entry["pain"], entry["course"]) == (5, "worse")

    # Closed on the tile, with Undo in the same place.
    first.locator("[data-resolve]").click()
    first.locator("[data-reopen]").wait_for()
    assert "Right calf: resolved" in first.inner_text()
    assert phone.evaluate("() => 'reopen' in document.activeElement.dataset")
    assert calf not in {i["id"] for i in journal.injuries(rt.engine, DAY)}
    violations = axe_at_top(phone)
    assert not violations, describe_violations(violations)
    # Logging something else draws the tiles again: Undo and a score being chosen stay.
    tile.locator("[data-pain-open]").click()
    tile.locator("[data-pain-today] select").select_option("8")
    phone.locator("[data-ill-open]").click()
    phone.locator("[data-ill-choice]").nth(1).click()
    phone.wait_for_function(f"() => document.querySelectorAll('{TILE}').length === 4")
    assert tile.locator("[data-pain-today] select").input_value() == "8"
    tile.locator("[data-pain-open]").click()
    first.locator("[data-reopen]").click()
    first.locator("[data-resolve]").wait_for()
    assert calf in {i["id"] for i in journal.injuries(rt.engine, DAY)}

    # An answer that lands after the athlete went on typing leaves the focus there, and a
    # check-in tap meanwhile does not lose it.
    phone.evaluate(
        """() => {
          const real = window.fetch;
          window.fetch = async (url, ...rest) => {
            const slow = String(url).includes("diary/injury");
            if (slow) await new Promise((go) => { window.letGo = go; });
            return real(url, ...rest);
          };
        }"""
    )
    tile.locator('[data-today="same"]').click()
    phone.wait_for_function("() => window.letGo")
    phone.locator('[data-dash-checkin] [data-field="mood"][data-value="3"]').click()
    phone.locator('[data-field="mood"][data-value="3"][aria-pressed="true"]').wait_for()
    phone.focus("[data-say-box] textarea")
    # The check-in redraws when its answer is saved; the text box keeps the focus.
    phone.locator("[data-dash-checkin] .ok-text").wait_for()
    assert phone.evaluate("() => document.activeElement.tagName") == "TEXTAREA"
    phone.evaluate("() => window.letGo()")
    phone.locator(
        f'[data-injury-tile="{knee}"] [data-today="same"][aria-pressed="true"]'
    ).wait_for()
    assert phone.evaluate("() => document.activeElement.tagName") == "TEXTAREA"

    # A score chosen and saved while another answer is still on its way is saved after it.
    phone.evaluate("() => { window.letGo = null; }")
    tile.locator('[data-today="worse"]').click()
    phone.wait_for_function("() => window.letGo")
    tile.locator("[data-pain-open]").click()
    tile.locator("[data-pain-today] select").select_option("7")
    phone.evaluate("() => { const go = window.letGo; window.letGo = null; go(); }")
    tile.locator('[data-today="worse"][aria-pressed="true"]').wait_for()
    assert tile.locator("[data-pain-today] select").input_value() == "7"
    assert phone.evaluate("() => document.activeElement.name") == "pain"
    tile.locator('[data-today="same"]').click()
    phone.wait_for_function("() => window.letGo")
    tile.locator("[data-pain-today] button").click()
    phone.evaluate("() => { const go = window.letGo; window.letGo = null; go(); }")
    phone.wait_for_function("() => window.letGo")
    phone.evaluate("() => { const go = window.letGo; window.letGo = null; go(); }")
    tile.locator(".complaint-score", has_text="7/10").wait_for()
    assert not tile.locator("[data-pain-today]").is_visible()
    entry = {i["id"]: i for i in journal.injuries(rt.engine, DAY)}[knee]["pain_log"][-1]
    assert (entry["pain"], entry["course"]) == (7, "stable")
    phone.reload()
    phone.locator("[data-say-box]").wait_for(state="attached")

    # Hidden in the arrange panel, the tiles stay away and the check-in no longer waits.
    phone.click("[data-arrange-toggle]")
    assert phone.locator('[data-move="1"][data-id="complaints"]').is_disabled()
    phone.locator('input[data-show="complaints"]').uncheck()
    phone.locator(TILE).first.wait_for(state="detached")
    phone.locator('[data-dash-checkin] [data-field="mood"][data-value="4"]').click()
    phone.locator('[data-field="mood"][data-value="4"][aria-pressed="true"]').wait_for()
    assert phone.locator(TILE).count() == 0
    answers = dict.fromkeys(("sleep_quality", "soreness", "mood", "stress", "motivation"), 3)
    journal.set_checkin(rt.engine, DAY, **answers)
    _open(phone)
    assert phone.eval_on_selector_all("[data-block]", BLOCKS)[-1] == "checkin"
    prefs.save(rt.settings.data_dir, {"dashboard_hidden": None})

    # The check-in is done but the cold is not rated yet: both stay up. Rated: both move down.
    _open(phone)
    assert phone.eval_on_selector_all("[data-block]", BLOCKS)[1:3] == ["checkin", "complaints"]
    cold = phone.locator(TILE, has_text="Cold")
    cold.locator('[data-today="better"]').click()
    _saved(cold)
    _open(phone)
    assert phone.eval_on_selector_all("[data-block]", BLOCKS)[-2:] == ["checkin", "complaints"]

    # Resolved: its tile is gone; without any open complaint the block is too.
    for item in journal.injuries(rt.engine, DAY):
        journal.log_injury(rt.engine, today=DAY, injury_id=item["id"], status="resolved")
    _open(phone)
    assert phone.locator(TILE).count() == 0
    assert "complaints" not in phone.eval_on_selector_all("[data-block]", BLOCKS)


def test_an_illness_logged_on_today_gets_its_tile_at_once(rt, phone) -> None:
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    _open(phone)
    assert phone.locator(TILE).count() == 0
    phone.locator("[data-ill-open]").click()
    phone.locator("[data-ill-choice]").first.click()
    phone.locator(TILE).wait_for()
    # The page was drawn again for its first tile; the check-in in it loads after that.
    phone.locator("[data-dash-checkin] .ql-dot").first.wait_for()
    phone.locator("[data-say-box]").wait_for()
    assert phone.eval_on_selector_all("[data-block]", BLOCKS)[1:3] == ["checkin", "complaints"]
    assert "vandaag?" in phone.locator(TILE).inner_text()
    violations = axe_at_top(phone)
    assert not violations, describe_violations(violations)
    # Arranging the page keeps the new tile, and lists it.
    phone.click("[data-arrange-toggle]")
    phone.click('[data-move="-1"][data-id="recovery"]')
    phone.locator("[data-arrange-status]:not(:empty)").wait_for()
    assert phone.locator(TILE).count() == 1
    assert phone.locator('input[data-show="complaints"]').is_checked()
