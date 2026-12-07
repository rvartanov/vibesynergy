"""The preview before your own plan change (#245), by keyboard only: a rest day in the plan
builder opens the preview with focus on its heading; Opslaan als concept keeps a draft that
the season view lists; Doorvoeren there carries it out (one revision) and focus comes back;
a race priority change shows the preview and Annuleren (Escape) changes nothing. Axe clean
with the dialog open, at desktop and phone width. A throwaway portal with synthetic data."""

import json
from datetime import timedelta

import pytest
from browser_helpers import (
    axe_script,
    open_section,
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

        # The builder: Wednesday no longer a training day (#339), then Save → preview →
        # Opslaan als concept.
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()
        open_section(page, "hours")  # Uren en trainingsdagen: the days are chips (#270, #339)
        assert tab_until(
            page,
            "() => document.activeElement?.dataset?.chipValue === '2'"
            " && document.activeElement.closest('[data-chips=\"training_days\"]') !== null",
            steps=120,
        ), "the Wednesday training day is not reached by Tab"
        page.keyboard.press("Space")
        assert page.evaluate("document.activeElement.getAttribute('aria-pressed')") == "false"
        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-builder-save')", steps=60
        ), "Save is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.id === 'plan-preview-title'", timeout=20000
        )
        dialog = page.locator("dialog.plan-preview-dialog")
        text = dialog.inner_text()
        assert "verplaatst" in text, text
        assert "De AI-coach kan dit daarna nog verfijnen." in text
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-preview-draft')", steps=10
        )
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.hasAttribute('data-builder-save')", timeout=15000
        )
        assert not dialog.evaluate("d => d.open")
        page.get_by_text("Opgeslagen als concept").wait_for()
        page.locator("[data-builder-drafts]").get_by_text(
            "Instellingen van de planbouwer"
        ).wait_for()
        assert _revisions(runtime) == before  # a draft changes nothing

        # The season view lists the draft; Doorvoeren previews it again and applies it.
        page.goto(f"{base}/#/planning/season")
        page.locator("[data-season-drafts]").wait_for()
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
            "() => document.activeElement?.id === 'season-revisions-title'", timeout=15000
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

        # A race priority: the preview names the race; Escape cancels and changes nothing.
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(f"{base}/#/planning/season")
            edit = page.locator(f"[data-race-edit='{race}']")
            edit.wait_for()
            edit.focus()
            page.keyboard.press("Enter")
            page.locator("#race-priority").focus()
            page.keyboard.press("ArrowUp")  # C → B
            page.locator("form[data-race-form] button[type=submit]").focus()
            page.keyboard.press("Enter")
            page.wait_for_function(
                "() => document.activeElement?.id === 'plan-preview-title'", timeout=20000
            )
            assert "Synthetic 10K" in dialog.inner_text()
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
            page.keyboard.press("Escape")
            page.wait_for_function(
                "() => document.activeElement?.matches('form[data-race-form] button[type=submit]')",
                timeout=10000,
            )
        assert _revisions(runtime) == before + 1
        assert not errors, errors
        context.close()
        browser.close()
