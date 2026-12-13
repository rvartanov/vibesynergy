"""#373 at 390 px: the activity list now always shows the weekday, and its rows still fit."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from browser_helpers import free_port, require_browser, serve

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import today_in
from vibesynergy.core.user_datetime import format_user_short_day
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration


def _seed(rt: Runtime):
    today = today_in(rt.settings.timezone)
    start = datetime(today.year, today.month, today.day, 7, tzinfo=UTC)
    records = [
        Activity(
            f"run-{n}",
            start - timedelta(days=n),
            today - timedelta(days=n),
            "running",
            name="A rather long name for an easy run on the river path",
            moving_s=3900,
            distance_m=12400,
        )
        for n in range(3)
    ]
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="dates",
        payload=b"synthetic",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=raw.id)
    unify.rebuild(rt.engine)
    return today


def test_activity_rows_show_the_weekday_and_fit_at_390(tmp_path, monkeypatch) -> None:
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    portal_port = free_port()
    config = tmp_path / "config.toml"
    data = tmp_path / "data"
    config.write_text(
        '[user]\ntimezone = "Europe/Amsterdam"\n'
        f"[portal]\nport = {portal_port}\nauth = false\n"
        "[sources.demo]\nenabled = true\n"
    )
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(data))
    rt = Runtime.open(load_settings())
    rt.migrate()
    today = _seed(rt)
    rt.close()

    env = {**os.environ, "VIBESYNERGY_CONFIG": str(config), "VIBESYNERGY_DATA_DIR": str(data)}
    with (
        serve(
            env,
            portal_port=portal_port,
            command=["uv", "run", "vibesynergy"],
            cwd=Path(__file__).resolve().parent.parent,
        ) as served,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(served.portal + "/#/activities", wait_until="domcontentloaded")
        cell = page.locator(".act-card-meta span").first  # a card on a phone (#463)
        cell.wait_for(timeout=25000)
        deadline = time.time() + 10
        while time.time() < deadline and not cell.inner_text().strip():
            time.sleep(0.1)
        text = cell.inner_text()
        assert format_user_short_day(today, "en") in text, text
        wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert wide <= 0, f"the page overflows sideways by {wide}px"
        # The day stays on one line: weekday and date are not split over two lines.
        lines = page.evaluate(
            """() => {
                  const td = document.querySelector('.act-card-meta span');
                  const range = document.createRange();
                  range.setStart(td.firstChild, 0);
                  range.setEnd(td.firstChild, td.firstChild.length);
                  return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size;
                }"""
        )
        assert lines == 1, lines
        browser.close()
