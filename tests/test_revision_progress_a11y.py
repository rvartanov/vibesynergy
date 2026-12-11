"""A revision in progress (#267), by keyboard only: while a revision runs, the header's status
line (a polite live region) and the plan page say "Schema wordt herzien… (stap 1 van 3: …)".
A race priority change → preview → Doorvoeren shows "Er loopt al een herziening (gestart om
hh:mm)" in the dialog with focus on its heading and the four choices; Escape cancels and
changes nothing; Wacht en voer daarna uit keeps the change for after and says so. Axe clean
with the notice open, at desktop and phone width. A throwaway portal with synthetic data;
no AI provider is called (the replan job is only queued)."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from test_coach_runner import KEY
from test_replan_task import _next_monday, _season, _today
from tests_helpers import add_race

from vibesynergy.coach_runner import replan
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_changes
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, coach_runner={"replan": True})
    opened = Runtime.open(settings)
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _make_draft(page, base: str) -> None:
    """A draft of the plan settings (Wednesday no longer a training day), as the portal's own
    "Opslaan als concept" makes it. A race edit no longer previews (#424): only a change of
    the plan settings does."""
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


def _settled_after_cancel(page) -> None:
    """Cancelling closes the dialog at once, but the page then redraws its drafts (two
    requests), says "Niets veranderd." and moves the focus to the Drafts heading (the button it
    came from is gone). A next open that starts before the redraw ends focuses a button that is
    about to be replaced, and the redraw then takes the focus from the new dialog. Wait for the
    end of it, as a person who sees the line does."""
    page.wait_for_function(
        """() => document.querySelector('[data-drafts-status]')?.textContent === 'Niets veranderd.'
          && document.activeElement?.id === 'season-drafts-title'""",
        timeout=20000,
    )


def _open_preview(page, base: str) -> None:
    page.goto(f"{base}/#/planning/builder")
    page.locator("[data-season-drafts]").wait_for(timeout=20000)
    page.locator("[data-draft-apply]").first.focus()
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.activeElement?.id === 'plan-preview-title'", timeout=20000
    )
    page.locator("[data-preview-apply]").focus()
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.activeElement?.id === 'plan-preview-running-title'", timeout=20000
    )


def test_a_running_revision_by_keyboard(rt):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(rt)
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    today = _today(rt)
    add_race(
        rt.engine,
        "Synthetic 10K",
        _next_monday(today) + timedelta(weeks=6, days=6),
        "C",
        kind="race",
        sport="run",
    )
    replan.due(rt, runner_settings.load(rt), utc_now())  # the trigger's baseline
    plan_changes.commit(
        rt,
        [{"subject": "settings", "settings": {"rest_days": [2]}}],
        author="portal",
        builder_author="athlete",
        today=today,
        reason="changed in the portal",
    )
    assert replan.running(rt) is not None  # a revision is queued: step 1
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        page.goto(f"{base}/#/planning/events")
        header = page.locator("[data-revision-header]")
        header.get_by_text("Schema wordt herzien… (stap 1 van 3").wait_for(timeout=15000)
        assert header.get_attribute("role") == "status"
        assert header.get_attribute("aria-live") == "polite"
        page.locator("p.revision-status").get_by_text("stap 1 van 3").wait_for()

        _make_draft(page, base)
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            _open_preview(page, base)
            notice = page.locator("[data-preview-running]")
            text = notice.inner_text()
            assert "Er loopt al een herziening (gestart om " in text, text
            for label in (
                "Wacht en voer daarna uit",
                "Onderbreken en nu uitvoeren",
                "Opslaan als concept",
                "Annuleren",
            ):
                assert notice.get_by_role("button", name=label).count() == 1, label
            assert page.locator("[data-preview-actions]").is_hidden()
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
            page.keyboard.press("Escape")  # Annuleren: nothing saved
            page.wait_for_function(
                "() => !document.querySelector('dialog.plan-preview-dialog')?.open",
                timeout=10000,
            )
            _settled_after_cancel(page)
            assert not replan.held(rt)  # Annuleren keeps nothing for after

        # Wacht en voer daarna uit, by keyboard: kept for after the running revision.
        _open_preview(page, base)
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.dataset.previewWhen") == "after"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => !document.querySelector('dialog.plan-preview-dialog')?.open", timeout=15000
        )
        page.get_by_text("Dit wordt de volgende herziening").first.wait_for(timeout=15000)
        assert len(replan.held(rt)) == 1
        assert not errors, errors
        context.close()
        browser.close()
