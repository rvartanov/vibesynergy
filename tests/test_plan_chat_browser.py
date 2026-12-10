"""Make my plan in the chat at phone width (#382 step 3b, #417). The plan builder page has one
form: a few prefilled choices in closed groups (with a summary) and the athlete's own words.
Its button opens the chat with the function active; the AI coach (a scripted fake) opens a
concept on the message, writes it, checks it and shows it; the card has Doorvoeren and
Concept. Doorvoeren makes the first plan and shows Undo; Undo takes it back. In the chat the
menu "What do you want to do?" opens the same form above the message field. Without an AI
coach the block says so and links to the setting. Nothing sideways at 375 px; axe finds
nothing.

A throwaway portal with synthetic data in Chrome's phone emulation; nothing leaves the test.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import timedelta

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from test_chat_functions import DAY, freeze
from tests_helpers import add_race

from vibesynergy.coach_runner import functions, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import plan_concepts, plan_model
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

PHONE = {"width": 375, "height": 812}
KEY = "sk-ant-api03-SYNTHETIC-plan-chat-browser-key"
WISH = "Op vrijdag kan ik niet zwemmen"
SIDEWAYS = """() => {
  const de = document.documentElement;
  const frames = [...document.querySelectorAll('dialog.chat-dialog[open] .chat-frame')];
  const over = frames.map(f => f.scrollWidth - f.clientWidth);
  return Math.max(de.scrollWidth - de.clientWidth, ...over);
}"""


def usage():
    return {"input_tokens": 900, "output_tokens": 60}


class Fake:
    """Builds a concept on the athlete's message, checks it and shows it."""

    def __init__(self, rt):
        self.rt = rt
        self.requests: list[dict] = []

    def _concept(self) -> int:
        return plan_concepts.listing(self.rt.engine, None)[0]["id"]

    def create(self, request):
        self.requests.append(request)
        step = len(self.requests)
        monday = DAY + timedelta(days=7 - DAY.weekday())
        if step == 1:
            ref = re.findall(r"chat:(\d+)", json.dumps(request["messages"]))[-1]
            call = (
                "vibesynergy_plan_concept_open",
                {
                    "start": monday.isoformat(),
                    "end": (monday + timedelta(days=13)).isoformat(),
                    "request_ref": f"chat:{ref}",
                    "start_from": "empty",
                    "title": "Twee rustige weken",
                },
            )
        elif step == 2:
            call = (
                "vibesynergy_plan_concept_write",
                {
                    "concept_id": self._concept(),
                    "weeks": [{"monday": monday.isoformat(), "phase": "base", "kind": "load"}],
                    "sessions": [
                        {
                            "date": (monday + timedelta(days=1)).isoformat(),
                            "name": "Easy run 40'",
                            "sport": "Run",
                            "description": "Easy, relaxed.\n\nMain set\n- 40m Z2 HR",
                        }
                    ],
                },
            )
        elif step == 3:
            call = ("vibesynergy_plan_concept_check", {"concept_id": self._concept()})
        elif step == 4:
            call = ("chat_function_result", {"concept_id": self._concept()})
        else:
            return {
                "content": [{"type": "text", "text": "Twee rustige weken. Kies hieronder."}],
                "stop_reason": "end_turn",
                "usage": usage(),
            }
        return {
            "content": [
                {"type": "tool_use", "id": f"tu_{step}", "name": call[0], "input": call[1]}
            ],
            "stop_reason": "tool_use",
            "usage": usage(),
        }


@pytest.fixture
def rt(runtime):
    settings = replace(runtime.settings, server={"public_url": "https://server.example.ts.net"})
    rt = Runtime.open(settings)
    yield rt
    rt.close()


def _page(playwright, chrome):
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    # Reduced motion: axe reads a chip's colours after its transition, not halfway.
    context = browser.new_context(
        viewport=PHONE, is_mobile=True, has_touch=True, reduced_motion="reduce"
    )
    context.add_init_script(axe_script())
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return browser, page, errors


def test_without_an_ai_coach_the_same_form_links_to_the_setting(rt) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        link = page.locator("[data-plan-request] [data-fn-coachless] a")
        link.wait_for(timeout=20000)
        assert link.get_attribute("href") == "#/coach/settings"
        # The same one form (#433): its one button makes a concept plan without the chat.
        assert page.locator("[data-plan-request] [data-fn-send]").count() == 1
        assert page.locator("[data-plan-settings-link]").count() == 0
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        assert not errors, errors
        browser.close()


def test_make_my_plan_from_the_builder_page_to_doorvoeren_and_undo(rt, monkeypatch) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    prefs.save(rt.settings.data_dir, {"language": "nl"})
    freeze(monkeypatch)
    add_race(rt.engine, "Example city run", DAY + timedelta(weeks=9), "A")
    # His own builder choice fills the form; nothing else is prefilled.
    race = functions.PLAN.form(rt, DAY)["options"]["goal"][0]["value"]
    prefs.save(rt.settings.data_dir, {"plan_builder": {"goal": {"race": race}}})
    fake = Fake(rt)
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/planning/builder")
        send = page.locator("[data-plan-request] [data-fn-send]")
        send.wait_for(timeout=20000)
        block = page.locator("[data-plan-request]")
        # One form (#417): the choices in closed groups, the first open, each with a summary;
        # the free text below them; one button. It fits within the phone.
        goal = block.locator('details[data-fn-group="goal"]')
        assert goal.get_attribute("open") is not None
        assert block.locator("details[data-fn-group][open]").count() == 1
        assert "Example city run" in goal.locator("[data-fn-group-summary]").inner_text()
        below = page.evaluate(
            """() => {
              const groups = document.querySelector('[data-plan-request] [data-fn-groups]');
              const text = document.querySelector('[data-plan-request] [data-fn-text]');
              const after = groups.compareDocumentPosition(text);
              return Boolean(after & Node.DOCUMENT_POSITION_FOLLOWING);
            }"""
        )
        assert below
        assert page.evaluate(SIDEWAYS) <= 0
        # His race brings its period; the sports follow from it and are not asked.
        period_race = block.locator('[data-fn-field="period"] [data-chip-value="race"]')
        assert period_race.get_attribute("aria-pressed") == "true"
        assert block.locator('[data-fn-field="sports"]').get_attribute("hidden") is not None
        # No race, his own change: "up to the race" is greyed with its reason on the option,
        # and his period moves to the nearest that fits, said in one line by the field.
        block.locator('[data-fn-field="goal"] [data-chip-value="none"]').click()
        page.wait_for_function(
            """() => document.querySelector('[data-plan-request] [data-fn-field="period"]'
              + ' [data-chip-value="race"]').getAttribute('aria-disabled') === 'true'""",
            timeout=10000,
        )
        assert "Kan alleen met een wedstrijd" in period_race.text_content()
        assert period_race.get_attribute("aria-pressed") == "false"
        block.locator('[data-fn-change="period"]').filter(has_text="Periode").wait_for(
            timeout=10000
        )
        assert block.locator("[data-fn-notice]").count() == 0
        assert block.locator('[data-fn-field="sports"]').get_attribute("hidden") is None
        # A plan setting in the same form: sent with the button, saved when he applies.
        block.locator('details[data-plan-detail="rhythm"] > summary').click()
        block.locator('[name="taper_weeks"]').fill("3")
        assert "afbouw 3 weken" in block.locator('[data-detail-summary="rhythm"]').inner_text()
        assert run_axe(page) == []
        block.locator("[data-fn-text]").fill(WISH)
        # What he chose and typed is kept for after a reload (#340) until the plan is made.
        kept = "sessionStorage.getItem('vibesynergy-unsaved:plan-form')"
        assert WISH in page.evaluate(f"JSON.parse({kept}).value.answers.request")
        send.click()
        assert page.evaluate(kept) is None

        # The chat opens with the function active and the answer comes with its card.
        page.locator("dialog.chat-dialog[open]").wait_for(timeout=10000)
        card = page.locator("dialog.chat-dialog .fn-card")
        card.wait_for(timeout=30000)
        assert page.locator(".chat-mine .chat-text").first.inner_text() == WISH
        assert "Twee rustige weken" in card.inner_text()
        assert "eerste schema" in card.inner_text()
        # The card leads with a verdict, never with a count of points to weigh (#465).
        assert (
            card.locator(".fn-card-verdict")
            .inner_text()
            .startswith(("Klaar om door te voeren", "Even naar kijken"))
        )
        assert "punten om te wegen" not in card.inner_text()
        assert plan_model.current_plan_id(rt.engine) is None  # nothing applied yet
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []

        # Doorvoeren: the first plan is made, and Undo shows in the chat.
        card.get_by_role("button", name="Doorvoeren").click()
        undo = page.locator("dialog.chat-dialog [data-fn-undo]")
        undo.wait_for(timeout=10000)
        assert plan_model.current_plan_id(rt.engine) == plan_concepts.FIRST_PLAN_ID
        assert prefs.load(rt.settings.data_dir)["plan_builder"]["taper_weeks"] == 3
        undo.click()
        page.locator("dialog.chat-dialog .fn-card .chip").wait_for(timeout=10000)
        assert (
            "schema is weer zoals het was"
            in page.locator("dialog.chat-dialog .fn-card-status").inner_text()
        )

        # The chat's own menu opens the same form above the message field, and closes it.
        page.locator("dialog.chat-dialog [data-chat-menu] > summary").click()
        page.locator("dialog.chat-dialog [data-chat-fn='plan']").click()
        panel = page.locator("dialog.chat-dialog [data-chat-fn-panel]")
        # The same form: its groups, closed but the first, and the message field below.
        panel.locator("details[data-fn-group]").first.wait_for(timeout=10000)
        assert panel.locator("details[data-fn-group][open]").count() == 1
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        panel.locator("[data-chat-fn-close]").click()
        assert panel.is_hidden()
        assert page.evaluate("() => document.activeElement.id") == "chat-input"
        assert not errors, errors
        browser.close()


class AsksFake:
    """Asks two real choices as questions instead of building a plan."""

    def __init__(self):
        self.requests: list[dict] = []

    def create(self, request):
        self.requests.append(request)
        if len(self.requests) == 1:
            questions = [
                {"question": "Taper before the race?", "options": ["7 days", "10 days"]},
                {"question": "Which days?", "options": ["Tue", "Thu", "Sat"], "many": True},
            ]
            return {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu_q",
                        "name": "chat_function_start",
                        "input": {"function": "plan", "questions": questions},
                    }
                ],
                "stop_reason": "tool_use",
                "usage": usage(),
            }
        return {
            "content": [{"type": "text", "text": "Twee keuzes voor je."}],
            "stop_reason": "end_turn",
            "usage": usage(),
        }


def test_real_choices_come_as_questions_with_options_and_are_answered_in_the_chat(
    rt, monkeypatch
) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True})
    freeze(monkeypatch)
    fake = AsksFake()
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser, page, errors = _page(playwright, chrome)
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        page.locator("header .chat-open").click()
        page.locator("dialog.chat-dialog[open]").wait_for(timeout=10000)
        page.locator("#chat-input").fill("Maak een schema voor mij")
        page.locator("dialog.chat-dialog [data-chat-send]").click()
        box = page.locator("dialog.chat-dialog .chat-questions")
        box.wait_for(timeout=30000)
        assert box.locator("fieldset").count() == 2
        assert page.evaluate(SIDEWAYS) <= 0
        assert run_axe(page) == []
        box.get_by_role("button", name="10 days").click()
        box.get_by_role("button", name="Tue").click()
        box.get_by_role("button", name="Sat").click()
        box.locator("[data-chat-questions-send]").click()
        page.wait_for_function(
            "() => document.querySelectorAll('.chat-mine .chat-text').length === 2", timeout=20000
        )
        sent = page.locator(".chat-mine .chat-text").last.inner_text()
        assert "Taper before the race? 10 days" in sent and "Which days? Tue, Sat" in sent
        assert not errors, errors
        browser.close()
