# ruff: noqa: F811
"""Today's say-it box (#463) at phone width: one text box with two chips, the AI coach's draft
card with its marked fields, and the plain fields when there is no AI coach or it fails.
Axe clean, by keyboard, with and without an AI coach (a scripted fake model). Synthetic data."""

import json

import pytest
from browser_helpers import (
    axe_script,
    layout_settled,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_chat import DAY, NOW, FakeModel, enable, rt, said  # noqa: F401
from test_chat_functions import freeze

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.core.timeutil import Window
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal

pytestmark = pytest.mark.integration
BOX = "[data-say-box]"
CARD = "[data-say-card]"


def draft(**fields):
    return said(json.dumps(fields))


@pytest.fixture
def today_page(rt, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    mode = getattr(request, "param", "off")
    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(rt.settings.data_dir, {"language": "en"})
    script = {
        "off": [],
        "note": [draft(kind="note", tags=["travel", "bad_sleep"])],
        "pain": [draft(kind="pain", body_part="calf", side="left", timing="during", pain=9)],
        "fail": [ModelError("down", retry=True)],
    }[mode]
    if mode != "off":
        enable(rt)
        fake = FakeModel(*script)
        monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        page.rt = rt
        try:
            page.goto(f"{base}/#/today")
            page.locator(BOX).wait_for()
            yield page
        finally:
            browser.close()


def test_the_old_forms_are_gone_from_today(today_page):
    page = today_page
    assert page.locator(BOX).count() == 1
    assert page.get_by_role("button", name="I'm ill").is_visible()
    assert page.get_by_role("button", name="Something hurts").is_visible()
    assert page.locator("[data-compact-open], [data-form=note], [data-form=niggle]").count() == 0
    assert page.locator("[name=tag]").count() == 0
    layout_settled(page, 390)
    assert run_axe(page) == []


def test_without_an_ai_coach_the_fields_open_and_a_note_saves(today_page):
    page = today_page
    page.locator("#say-text").fill("Synthetic late dinner, slept badly")
    page.get_by_role("button", name="Add", exact=True).click()
    page.locator(CARD).wait_for()
    assert "No AI coach is set up" in page.locator(f"{BOX} [data-say-status]").inner_text()
    assert page.locator(".ai-mark").count() == 0
    assert page.locator("#say-text").input_value() == "Synthetic late dinner, slept badly"
    layout_settled(page, 390)
    assert run_axe(page) == []
    page.locator(f"{CARD} button[type=submit]").click()
    page.locator("[data-dash-checkin] .ok-text").wait_for()
    notes = journal.notes(page.rt.engine, Window(DAY, DAY))
    assert [n["text"] for n in notes] == ["Synthetic late dinner, slept badly"]
    assert notes[0]["tags"] == []
    assert page.locator("#say-text").input_value() == ""


def test_without_an_ai_coach_pain_needs_a_score_you_choose(today_page):
    page = today_page
    page.locator("#say-text").fill("Synthetic calf stiff")
    page.get_by_role("button", name="Something hurts").click()
    page.locator(f"{CARD} [name=body_part]").select_option("calf")
    assert page.locator(f"{CARD} [name=pain]").input_value() == ""
    page.locator(f"{CARD} button[type=submit]").click()
    assert "how much it hurts" in page.locator("[data-say-error]").inner_text()
    page.locator(f"{CARD} [name=pain]").select_option("3")
    page.locator(f"{CARD} button[type=submit]").click()
    page.locator("[data-dash-checkin] .ok-text").wait_for()
    (item,) = journal.injuries(page.rt.engine, DAY)
    assert item["body_part"] == "calf" and item["latest_pain"] == 3
    assert item["pain_log"][-1]["source_text"] == "Synthetic calf stiff"


@pytest.mark.parametrize("today_page", ["note"], indirect=True)
def test_ai_tags_a_note_and_undo_removes_them(today_page):
    page = today_page
    page.locator("#say-text").fill("Synthetic late flight, slept badly")
    page.get_by_role("button", name="Add", exact=True).click()
    chips = page.locator(f"{CARD} [data-tag]")
    chips.first.wait_for()
    assert chips.count() == 2
    assert page.locator(f"{CARD} .ai-mark").first.get_attribute("aria-label") == (
        "Filled in by your AI coach"
    )
    assert "filled in 2" in page.locator(f"{BOX} [data-say-status]").inner_text()
    layout_settled(page, 390)
    assert run_axe(page) == []
    chips.nth(1).click()  # one tag taken off before saving
    page.locator(f"{CARD} button[type=submit]").click()
    page.get_by_role("button", name="Undo tags").wait_for()
    assert journal.notes(page.rt.engine, Window(DAY, DAY))[0]["tags"] == ["travel"]
    page.get_by_role("button", name="Undo tags").click()
    page.get_by_text("Tags removed.").wait_for()
    assert journal.notes(page.rt.engine, Window(DAY, DAY))[0]["tags"] == []


@pytest.mark.parametrize("today_page", ["pain"], indirect=True)
def test_ai_fills_a_complaint_but_never_the_score(today_page):
    page = today_page
    page.locator("#say-text").fill("Synthetic left calf hurts during the run")
    page.get_by_role("button", name="Add", exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('[data-say-card] [name=body_part]')?.value === 'calf'"
    )
    assert page.locator(f"{CARD} [name=side]").input_value() == "left"
    assert page.locator(f"{CARD} [name=pain]").input_value() == ""
    assert page.locator(f"{CARD} .ai-mark").count() >= 3
    assert page.locator(f"{CARD} [data-say-kind=pain]").get_attribute("aria-pressed") == "true"
    assert run_axe(page) == []


@pytest.mark.parametrize("today_page", ["fail"], indirect=True)
def test_a_failing_ai_keeps_the_words_and_opens_the_fields(today_page):
    page = today_page
    page.locator("#say-text").fill("Synthetic words that must stay")
    page.get_by_role("button", name="Add", exact=True).click()
    page.get_by_text("could not read it").wait_for()
    assert page.locator("#say-text").input_value() == "Synthetic words that must stay"
    page.locator(f"{CARD} button[type=submit]").click()
    page.locator("[data-dash-checkin] .ok-text").wait_for()
    assert (
        journal.notes(page.rt.engine, Window(DAY, DAY))[0]["text"]
        == "Synthetic words that must stay"
    )


def test_by_keyboard_the_chips_open_the_card(today_page):
    page = today_page
    page.locator("#say-text").fill("Synthetic words")
    assert tab_until(page, "() => document.activeElement?.matches('[data-hurts]')", steps=200)
    page.keyboard.press("Enter")
    page.locator(f"{CARD} [name=body_part]").wait_for()
    assert page.evaluate("() => document.activeElement?.id") == "say-card-title"
    page.keyboard.press("Tab")
    assert page.evaluate("() => document.activeElement?.dataset?.sayKind") == "note"
