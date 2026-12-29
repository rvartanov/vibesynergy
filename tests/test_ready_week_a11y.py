"""Walking and running on Today at phone width: after a week the card asks how to go on; a week
again moves the plan with undo, going on puts the card away. Axe clean, nothing sideways. A
throwaway portal with synthetic data."""

from __future__ import annotations

import json
import os
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from sqlalchemy import func, select

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import ready_plans, ready_steps, release_news
from vibesynergy.store.schema import plan_session

pytestmark = pytest.mark.integration

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots


def test_after_a_week_you_choose_how_to_go_on(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    real_today = today_in(runtime.settings.timezone)
    ready_plans.apply(
        runtime.engine,
        runtime.settings.data_dir,
        real_today,
        "run-start",
        ready_plans.Choice(days=(1, 3, 5), long_day=5),
        author="portal",
        reason="t",
    )
    # The portal stands on the Sunday after the second week, whatever day the test runs.
    sunday = real_today + timedelta(days=(7 - real_today.weekday()) % 7 or 7) + timedelta(days=13)
    question, choose = ready_steps.question, ready_steps.choose
    monkeypatch.setattr(
        ready_steps, "question", lambda engine, today, done=None: question(engine, sunday, done)
    )
    monkeypatch.setattr(
        ready_steps,
        "choose",
        lambda engine, folder, today, **kw: choose(engine, folder, sunday, **kw),
    )
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    release_news.news(runtime.engine)  # seen: no card with changes above the page

    def planned() -> int:
        with runtime.engine.connect() as conn:
            rows = select(func.count()).where(plan_session.c.status == "planned")
            return conn.execute(rows.select_from(plan_session)).scalar_one()

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 320, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def clean(name: str) -> None:
            if SHOTS:
                page.screenshot(path=f"{SHOTS}/walk-{name}.png")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, "the page scrolls sideways"

        page.goto(f"{base}/#/dashboard")
        card = page.locator(".ready-week-ask")
        card.wait_for(timeout=30000)
        assert "Week 2 van 14 zit erop" in card.inner_text()
        assert card.locator("button").all_inner_texts() == [
            "Verder met week 3",
            "Week 2 nog een keer",
            "Terug naar week 1",
        ]
        clean("ask")

        assert planned() == 42
        card.locator("[data-ready-step=again]").click()
        page.locator("[data-ready-step-undo]").wait_for()
        assert "Volgende week doe je week 2" in card.inner_text()
        assert planned() == 45
        clean("again")
        page.locator("[data-ready-step-undo]").click()
        page.locator("[data-ready-step=on]").wait_for()
        assert planned() == 42

        page.locator("[data-ready-step=on]").click()
        page.get_by_text("Volgende week doe je week 3.").wait_for()
        page.reload()
        page.locator("#view h1").first.wait_for()
        page.locator("[data-next-workout] .next-workout").wait_for()
        assert not card.count()
        assert not errors, errors
        context.close()
        browser.close()
