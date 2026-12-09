"""The plan revisions at the bottom of Build a plan and the calendar's "gepland, kan nog
wijzigen" (#229 phase 4, #247): below the form closed rows with a one-line summary, one open
at a time (revisions, download; plan against done is Training → Plan against done, #424); a
revision opened from its link (also the former Season address) with the per-week diff,
commented on and undone by keyboard only, axe clean, no sideways scroll on a phone. A
throwaway portal with synthetic data."""

import json
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe, tab_until
from test_replan_task import _next_monday, _season, _today
from tests_helpers import add_race

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_revision

pytestmark = pytest.mark.integration


def test_the_season_view_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    today = _today(runtime)
    add_race(runtime.engine, "Synthetic 10K", _next_monday(today) + timedelta(weeks=6, days=6), "B")
    monday = _next_monday(today) + timedelta(weeks=3)
    revision = plan_revision.apply(
        runtime.engine,
        reason="Wedstrijd toegevoegd: Synthetic 10K (B)",
        author="client:coach-runner",
        cause={"kind": "race"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": monday, "note": "Synthetische week.", "hours": {"run": 4.5}}],
    )["revision"]
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 390):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            # The link the revision gives itself, and the former Season address, open it.
            assert plan_revision.revision_link(revision) == (
                f"#/planning/builder?revision={revision}"
            )
            page.goto(f"{base}/#/planning/season?revision={revision}")
            page.wait_for_function(
                f"() => location.hash === '#/planning/builder?revision={revision}'"
            )
            article = page.locator(f"#season-revision-{revision}")
            article.wait_for(timeout=20000)
            rows = page.locator("[data-builder-more] details[name='builder-more']")
            # The revisions, plan against done (when there is a plan to compare), download.
            assert rows.count() >= 2
            assert page.locator("[data-plan-revisions]").get_attribute("open") is not None
            assert (
                page.locator("[data-builder-more] details[name='builder-more'][open]").count() == 1
            )
            for row in rows.all():
                assert row.locator(":scope > summary > .sub").inner_text().strip(), (
                    "a row without summary"
                )
            assert "Synthetische" not in article.inner_text()  # the diff, not the note
            assert "Na:" in article.inner_text()
            # The revision the link names has the focus.
            page.wait_for_function(
                f"() => document.activeElement?.id === 'season-revision-{revision}'"
            )
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
            assert not errors, errors
            context.close()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.goto(f"{base}/#/planning/builder?revision={revision}")
        page.locator(f"#season-revision-{revision}").wait_for(timeout=20000)
        # The page is complete once the revision the link names has the focus: that focus
        # comes after the plan form is drawn, so tabbing before it would be undone.
        page.wait_for_function(f"() => document.activeElement?.id === 'season-revision-{revision}'")
        assert tab_until(
            page,
            "() => document.activeElement?.closest('.change-comment-form')"
            " && document.activeElement.tagName === 'SUMMARY'",
            steps=200,
        ), "Commentaar geven is not reached by Tab"
        page.keyboard.press("Enter")
        page.keyboard.press("Tab")
        page.keyboard.type("Synthetisch commentaar.")
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        page.locator(".change-comments").get_by_text("Synthetisch commentaar.").wait_for()
        page.wait_for_function("() => document.activeElement?.hasAttribute('data-change-status')")
        restore = page.locator(f"#season-revision-{revision}").get_by_role(
            "button", name="Herstellen"
        )
        restore.focus()
        page.keyboard.press("Enter")
        page.locator(f"#season-revision-{revision}").get_by_text(
            "Ongedaan gemaakt"
        ).first.wait_for()
        assert not run_axe(page)
        # Without a revision in the address all rows are closed; opening one closes another.
        page.goto(f"{base}/#/planning/builder")
        download = page.locator("[data-plan-download]")
        download.wait_for(timeout=20000)
        page.locator("[data-plan-revisions]").wait_for(timeout=20000)
        # (The rows come in before the form now; let the page settle first.)
        page.wait_for_function(
            "() => !document.querySelector("
            "\"[data-builder-more] details[name='builder-more'][open]\")"
        )
        assert not download.get_by_role("link", name="Excel").is_visible()
        download.locator(":scope > summary").focus()
        page.keyboard.press("Enter")
        download.get_by_role("link", name="Excel").wait_for()
        revisions = page.locator("[data-plan-revisions]")
        revisions.locator(":scope > summary").focus()
        page.keyboard.press("Enter")
        page.wait_for_function("() => !document.querySelector('[data-plan-download]').open")
        assert revisions.get_attribute("open") is not None
        # Plan against done is no longer below the form: it is Training → Plan against done.
        assert not page.locator("[data-plan-trend-row], .planning-trend").count()
        assert not run_axe(page)
        page.goto(f"{base}/#/zones/plan")
        page.locator("[data-plan-done], #view .empty-state").first.wait_for()
        if page.locator("[data-plan-done]").count():
            page.locator("[data-plan-done] .planning-trend :is(canvas, svg)").first.wait_for()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        # The calendar a few weeks on: the sessions there are planned, but can still change.
        later = (_next_monday(today) + timedelta(weeks=4, days=1)).isoformat()
        # The month grid keeps the legend and the day panel (the week view has no such chip).
        page.goto(f"{base}/#/schedule?view=month&date={later}")
        page.locator(".sched-legend").get_by_text("gepland, kan nog wijzigen").wait_for()
        page.locator(".sched-panel .chip").get_by_text("gepland, kan nog wijzigen").first.wait_for()
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        context.close()
        browser.close()
