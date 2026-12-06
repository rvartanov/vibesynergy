"""Health → Complaints at 390 px (#328, part two): the registration form takes the kind of
night pain, what it limits in daily life and an earlier start with a range of scores; an
open complaint shows what today's rules make of it, and its assessment and earlier period
are two sections of one accordion, each with its own Save. Axe clean, no sideways scroll.
A throwaway portal with made-up complaints."""

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import injury_method, journal, knowledge

pytestmark = pytest.mark.integration

METHOD_MD = """# Injury method (test)

```toml
[scoped]
max_pain = 8

[regions.shoulder]
sports = ["swim", "strength"]
leave_out = ["PUSH_UP"]

[regions.shoulder.spare.swim]
words = ["kick"]
en = "kick sets with a board"
nl = "beenslagsets met een plank"
```
"""


def _clean(page) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, "the page scrolls sideways at 390px"


def test_the_complaint_form_and_sections_on_a_phone(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    today = today_in(runtime.settings.timezone)
    knowledge.upsert_article(
        runtime.engine,
        slug=injury_method.SLUG,
        author="test",
        title="Injury method",
        body_md=METHOD_MD,
        topic="injury-method",
        evidence_grade="C",
        status="active",
    )
    journal.log_injury(
        runtime.engine,
        today=today,
        body_part="shoulder",
        side="right",
        pattern={
            "pain_rest": 1,
            "pain_movement": 8,
            "frequency": "intermittent",
            "duration": "seconds",
            "pain_night": True,
            "pain_night_kind": "positional",
            "provoking": ["reaching up"],
        },
    )
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/injuries")
        page.get_by_role("heading", level=1, name="Klachten").wait_for()

        # The open complaint says what today's rules make of it.
        row = page.locator(".complaint-item").first
        row.locator("[data-complaint-row] > summary").click()
        notice = row.locator("[data-complaint-restriction]")
        notice.wait_for()
        text = notice.inner_text()
        assert "beenslagsets met een plank" in text
        assert "Laat weg: opdrukken." in text
        assert "Nachtpijn die alleen optreedt als je erop ligt" in text
        _clean(page)

        # Assessment and earlier period: one open at a time, each with its own Save.
        assessment = row.locator("[data-complaint-section=assessment]")
        period = row.locator("[data-complaint-section=period]")
        assessment.locator("summary").click()
        assert assessment.evaluate("d => d.open")
        period.locator("summary").click()
        assert period.evaluate("d => d.open") and not assessment.evaluate("d => d.open")
        assessment.locator("summary").click()
        form = assessment.locator("form")
        form.locator("[name=assessed_by]").select_option("physiotherapist")
        form.locator("[name=assessed_verdict]").select_option("train")
        form.locator("[name=assessed_advice]").fill("Made-up advice: keep going")
        _clean(page)
        form.locator("[type=submit]").click()
        saved = page.locator("[data-complaint-assessment]")
        saved.wait_for()
        assert "Een fysiotherapeut beoordeelde het op" in saved.inner_text()
        assert "Made-up advice: keep going" in saved.inner_text()

        # A new complaint that started earlier: about a month, with a range of scores.
        page.locator("[data-complaint-add-open]").click()
        add = page.locator("#complaint-add")
        add.locator("#complaint-add-part").select_option("knee")
        add.locator("[data-pattern] > summary").click()
        add.locator("[name=pain_night_kind]").select_option("wakes")
        add.locator("[name=functional]").fill("stairs")
        earlier = add.locator("[data-complaint-add-earlier]")
        earlier.locator("summary").click()
        # One open at a time inside the form too.
        assert not add.locator("[data-pattern]").evaluate("d => d.open")
        earlier.locator("[name=period_start]").fill(today.strftime("%Y-%m"))
        earlier.locator("[name=period_pain_high]").select_option("4")
        _clean(page)
        add.locator("[type=submit]").click()
        page.wait_for_function("() => document.activeElement?.name === 'pain'")
        opened = page.locator("[data-complaint-row][open]")
        assert "rond" in opened.locator("> summary").inner_text()  # "since about <month>"
        assert (
            "Eerder: pijn 4/10 sinds rond"
            in page.locator(
                ".complaint-item:has([data-complaint-row][open]) [data-complaint-span]"
            ).inner_text()
        )
        _clean(page)

        assert not errors, errors
        context.close()
        browser.close()
