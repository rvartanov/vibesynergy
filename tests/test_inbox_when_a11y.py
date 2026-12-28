"""Waiting for you shows when each item arrived and which ones are new (#511): newest first,
the moment through the shared formatter, a quiet icon with the name "Nieuw" on what came after
everything was marked as read, and none on what came before. Axe clean at phone width. A
throwaway portal with synthetic data."""

import json
import os
from datetime import UTC, datetime, timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.coach_runner import plan_review, runner
from vibesynergy.core.timeutil import user_today, utc_now
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import inbox, plan_model, plan_proposals

pytestmark = pytest.mark.integration

OLD = datetime(2026, 11, 2, 8, 15, tzinfo=UTC)
NEW = datetime(2026, 11, 4, 18, 30, tzinfo=UTC)
SEEN = "2026-11-03T00:00:00+00:00"


def _threshold(metric: str, at: datetime) -> dict:
    return {
        "kind": "threshold_proposal",
        "id": at.day,
        "sport": "ride",
        "metric": metric,
        "value": 250.0,
        "unit": "W",
        "at": at.isoformat(),
        "link": "#/zones",
    }


AGREED = {
    "kind": "plan_chat_change",
    "id": 7,
    "by": "chat",
    "author_name": "Chat app",
    "confirmation": "Yes, do that",
    "change": {"tool": "vibesynergy_plan_session_move", "name": "Core", "to": "2026-11-06"},
    "why": "A made-up reason",
    "status": "applied",
    "undo_available": True,
    "at": NEW.isoformat(),
}


def test_arrival_time_and_unread_icon_at_phone_width(runtime, monkeypatch):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    waiting = [_threshold("older", OLD), _threshold("newer", NEW)]
    monkeypatch.setattr(inbox, "_thresholds", lambda engine: [dict(w) for w in waiting])
    monkeypatch.setattr(inbox, "_chat_changes", lambda engine, today: [dict(AGREED)])
    prefs.save(runtime.settings.data_dir, {"language": "nl", "inbox_seen_at": SEEN})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/inbox")
        page.locator("[data-resolved-alerts]").wait_for(timeout=20000)
        rows = page.locator("#inbox-decisions ~ .inbox-list li")
        assert rows.count() == 2
        # Newest first, with the day, the date and the 24-hour time (Amsterdam: UTC+1).
        assert "newer" in rows.nth(0).inner_text()
        assert rows.nth(0).locator("time").inner_text() == "wo 04-11-2026 19:30"
        assert rows.nth(1).locator("time").inner_text() == "ma 02-11-2026 09:15"
        # Only what arrived after the last visit is new, with an accessible name.
        assert rows.nth(0).get_by_role("img", name="Nieuw").count() == 1
        assert rows.nth(1).get_by_role("img", name="Nieuw").count() == 0
        # What he agreed to in a chat is no notice, but folded with its undo.
        assert page.locator("#inbox-notices ~ .inbox-list [data-chat-change]").count() == 0
        page.locator("[data-agreed] summary").click()
        agreed = page.locator("[data-agreed] [data-chat-change]")
        assert agreed.get_by_role("button").count() == 1
        assert agreed.get_by_role("img", name="Nieuw").count() == 0
        if os.environ.get("VS_SHOTS"):
            page.screenshot(path=f"{os.environ['VS_SHOTS']}/inbox.png", full_page=True)
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        overflow = page.evaluate("document.documentElement.scrollWidth > innerWidth")
        assert not overflow, "the page overflows sideways at phone width"
        # Opening the page reads nothing: that is what "Mark all as read" is for.
        page.reload()
        page.locator("[data-resolved-alerts]").wait_for(timeout=20000)
        assert page.locator("#inbox-decisions ~ .inbox-list .inbox-new").count() == 1
        assert not errors, errors
        context.close()
        browser.close()


def test_plan_review_findings_are_no_notices_but_read_back_on_the_task(runtime):
    """What the independent plan review found (#61) is work for the AI coach: no notice, and on
    its task card as the model's words, never as markup."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    today = user_today()
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=27),
        reason="new season",
        author="athlete",
    )
    session = plan_model.set_session(
        runtime.engine,
        session_id=None,
        day=today,
        name="Easy ride 60'",
        sport="Ride",
        description="Main set\n- 60m 65-75%",
        reason="plan",
        author="athlete",
    )["session_id"]
    basis = plan_review.basis(runtime)
    finding = {
        "level": "problem",
        "session_id": session,
        "monday": None,
        "rule": None,
        "found": "The text is about a race that is gone.",
        "fix": "<img src=x onerror=alert(1)>",
    }
    run, _ = runner._claim(runtime, "plan_review", today.isoformat(), today, "event")
    harness = {**basis, "findings": [finding]}
    runner._save(runtime, run["id"], status="done", harness=harness, finished_at=utc_now())
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        page.goto(f"{base}/#/inbox")
        page.locator("#inbox-notices").wait_for()
        assert "a race that is gone" not in page.locator("main").inner_text()
        page.goto(f"{base}/#/coach/tasks")
        found = page.locator("[data-review-found]")
        found.wait_for(state="attached")
        page.evaluate(
            """() => { let el = document.querySelector('[data-review-found]');
              while (el) { if (el.tagName === 'DETAILS') el.open = true;
                el = el.parentElement; } }"""
        )
        text = found.inner_text()
        assert "Easy ride 60'" in text and "a race that is gone" in text and "<img src=x" in text
        assert found.locator("img, button").count() == 0
        assert not run_axe(page)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()


def test_a_proposal_after_a_complaint_says_what_changes_and_the_athlete_decides(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    today = user_today()
    monday = today - timedelta(days=today.weekday()) + timedelta(days=7)
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=monday - timedelta(days=7),
        end=monday + timedelta(days=55),
        reason="new season",
        author="athlete",
    )

    def session(day: int, name: str) -> str:
        made = plan_model.set_session(
            runtime.engine,
            session_id=None,
            day=monday + timedelta(days=day),
            name=name,
            sport="Run",
            description="- 40m Z2 HR",
            reason="plan",
            author="athlete",
        )
        return str(made["session_id"])

    first, second = session(1, "Heuvels"), session(3, "Tempoloop")

    def propose() -> None:
        plan_proposals.propose_adjustment(
            runtime,
            reason="Je kuit is nog gevoelig. Laat je het zo, dan blijft de week zwaar.",
            cause={"kind": "injury", "text": "Klacht: linkerkuit"},
            sessions=[
                {"session_id": first, "remove": True},
                {
                    "session_id": second,
                    "date": (monday + timedelta(days=4)).isoformat(),
                    "name": "Tempoloop",
                    "sport": "Run",
                    "description": "- 40m Z2 HR",
                },
            ],
            weeks=None,
            targets=None,
            author="client:coach-runner",
        )

    propose()
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 375, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/inbox")
        row = page.locator("[data-plan-proposal]")
        row.wait_for(timeout=20000)
        text = row.inner_text()
        assert "Je schema aanpassen: Klacht: linkerkuit" in text
        assert "Heuvels" in text and "Tempoloop" in text
        assert row.locator("ul li").count() == 2
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        overflow = page.evaluate("document.documentElement.scrollWidth > innerWidth")
        assert not overflow, "the page overflows sideways at phone width"
        if shot := os.environ.get("VS_SHOT"):
            page.screenshot(path=f"{shot}-proposal.png")
        # Left as it is: nothing in the plan changed.
        row.get_by_role("button", name="Niet doen").click()
        row.wait_for(state="detached", timeout=20000)
        planned = plan_model.view(runtime.engine, monday, monday + timedelta(days=6))["sessions"]
        assert {s["session_id"] for s in planned} == {first, second}
        # Approved: both changes in one go.
        propose()
        page.reload()
        row.locator("[data-proposal-approve]").click()
        row.wait_for(state="detached", timeout=20000)
        planned = plan_model.view(runtime.engine, monday, monday + timedelta(days=6))["sessions"]
        assert [s["session_id"] for s in planned if s["status"] == "planned"] == [second]
        assert not errors, errors
        browser.close()
