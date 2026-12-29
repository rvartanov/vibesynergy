"""The preview before your own plan change (#245), by keyboard only: a draft of the plan settings
(a rest day) is listed below the plan form (Build a plan, #247); Doorvoeren there previews it
and carries it out (one revision) and focus comes back; a race priority change in its item sheet
on Races (#424 phase b) saves at once, with no preview and no plan revision. Axe clean with the
dialog open, at desktop and phone width. (The plan builder's own Save with its preview belonged
to the former settings form.) A throwaway portal with synthetic data."""

import json
import os
from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from sqlalchemy import select
from test_replan_task import _next_monday, _season, _today
from tests_helpers import add_race

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.store.schema import plan_revision

pytestmark = pytest.mark.integration


def _revisions(runtime) -> int:
    with runtime.engine.connect() as conn:
        return len(conn.execute(select(plan_revision.c.id)).all())


def test_the_preview_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    today = _today(runtime)
    race = add_race(
        runtime.engine,
        "Synthetic 10K",
        _next_monday(today) + timedelta(weeks=6, days=6),
        "C",
        kind="race",
        sport="run",
    )
    before = _revisions(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        # A draft of the plan settings (Wednesday no longer a training day, #339). The one
        # plan form (#433) has no Save and no preview of its own: its button asks the AI
        # coach. The draft is made as the portal's own call, as the preview's "Opslaan als
        # concept" makes it, and Build a plan lists it below the form.
        page.goto(f"{base}/#/dashboard")
        made = page.evaluate(
            """async () => {
              const head = {'Content-Type': 'application/json', 'X-VibeSynergy': 'portal'};
              const got = await (await fetch('/api/plan/builder', {headers: head})).json();
              const settings = got.data.settings;
              settings.training_days = settings.training_days.filter((d) => d !== 2);
              const r = await fetch('/api/plan/drafts', {method: 'POST', headers: head,
                body: JSON.stringify({edit: {subject: 'settings', settings}})});
              return r.status;
            }"""
        )
        assert made == 200, made
        dialog = page.locator("dialog.plan-preview-dialog")
        assert _revisions(runtime) == before  # a draft changes nothing

        # Build a plan lists the draft below its form; Doorvoeren previews it again and
        # applies it.
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-season-drafts]").wait_for(timeout=20000)
        page.locator("[data-plan-request] [data-fn-send]").wait_for(timeout=20000)
        page.locator("[data-fn-send]").focus()
        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-draft-apply')", steps=200
        ), "Doorvoeren of the draft is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.id === 'plan-preview-title'", timeout=20000
        )
        assert not dialog.locator("[data-preview-draft]").count()  # already a draft
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => !document.querySelector('dialog.plan-preview-dialog')?.open", timeout=20000
        )
        page.wait_for_function(
            "() => document.activeElement?.matches('[data-plan-revisions] > summary')",
            timeout=15000,
        )
        assert _revisions(runtime) == before + 1
        assert prefs.load(runtime.settings.data_dir)["plan_builder"]["training_days"] == [
            0,
            1,
            3,
            4,
            5,
            6,
        ]
        assert not page.locator("[data-season-drafts]").count()

        # A race priority saves at once (events part 2): no preview, no plan revision.
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(f"{base}/#/planning/events")
            edit = page.locator(f"[data-race-open='{race}']")
            edit.wait_for()
            edit.focus()
            page.keyboard.press("Enter")
            sheet = page.locator("dialog.item-sheet[open]")
            sheet.wait_for()
            before_priority = sheet.locator("input[name=priority]:checked").get_attribute("value")
            sheet.locator("input[name=priority]:checked").focus()
            page.keyboard.press("ArrowRight")
            after_priority = sheet.locator("input[name=priority]:checked").get_attribute("value")
            assert after_priority and after_priority != before_priority
            sheet.locator("button[type=submit]").focus()
            page.keyboard.press("Enter")
            page.wait_for_selector("dialog.item-sheet", state="detached", timeout=15000)
            assert not page.locator("dialog.plan-preview-dialog[open]").count()
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        assert _revisions(runtime) == before + 1
        assert not errors, errors
        context.close()
        browser.close()


def test_a_change_that_leaves_the_goal_out_of_reach(runtime, monkeypatch):
    """The preview names what falls short of the goal; carrying it out is greyed (#1145)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    from vibesynergy.query import plan_goal

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    monkeypatch.setattr(plan_goal, "asks", lambda *args, **kwargs: {"run": 150.0})
    before = _revisions(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.goto(f"{base}/#/dashboard")
        made = page.evaluate(
            """async () => {
              const head = {'Content-Type': 'application/json', 'X-VibeSynergy': 'portal'};
              const settings = {hours_min: 2, hours_max: 3};
              const r = await fetch('/api/plan/drafts', {method: 'POST', headers: head,
                body: JSON.stringify({edit: {subject: 'settings', settings}})});
              return r.status;
            }"""
        )
        assert made == 200, made
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-draft-apply]").click(timeout=20000)
        dialog = page.locator("dialog.plan-preview-dialog[open]")
        dialog.locator(".plan-preview-blocked").wait_for(timeout=20000)
        assert "Langste loop" in dialog.inner_text()
        assert dialog.locator("[data-preview-apply]").is_disabled()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        if os.environ.get("VS_SHOTS"):
            page.screenshot(path=f"{os.environ['VS_SHOTS']}/whole-plan.png")
        dialog.locator("[data-preview-cancel]").click()
        assert _revisions(runtime) == before
        context.close()
        browser.close()
