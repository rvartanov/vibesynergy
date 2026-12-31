# ruff: noqa: F811
"""Today → Diary (#463) at phone width (390 px): the say-it box first (the same component and
card as Today), the feed of each day (workouts, notes and check-ins), no search of its
own (it is More → Search), AI-filled tags with Undo, and the plain fields with no AI coach, or
when it fails. Axe clean, by keyboard. The fixed day makes it weekday-independent. Synthetic."""

import json
from datetime import UTC, datetime, timedelta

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
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal, release_news
from vibesynergy.store.schema import checkin

pytestmark = pytest.mark.integration
BOX = "[data-diary-say] [data-say-box]"
CARD = "[data-diary-say] [data-say-card]"
DAYS = "[data-diary-days]"
BEFORE = DAY - timedelta(days=1)


@pytest.fixture
def diary_page(rt, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    mode = getattr(request, "param", "off")
    freeze(monkeypatch)
    monkeypatch.setattr(api, "today_in", lambda zone=None: DAY)
    prefs.save(rt.settings.data_dir, {"language": "en"})
    script = {
        "off": [],
        "note": [said(json.dumps({"kind": "note", "tags": ["travel", "bad_sleep"]}))],
        "fail": [ModelError("down", retry=True)],
    }[mode]
    if mode != "off":
        enable(rt)
        fake = FakeModel(*script)
        monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    release_news.news(rt.engine)  # the first look at the news counts the version as seen
    journal.add_note(rt.engine, text="Synthetic older note.", start=BEFORE)
    raw = rt.raw.put(
        source="garmin",
        dataset="synthetic",
        item_key="diary",
        payload=b"d",
        content_type="text/plain",
    )
    with rt.engine.begin() as conn:
        write_records(
            conn,
            [
                Activity(
                    "synthetic-diary-run",
                    datetime(BEFORE.year, BEFORE.month, BEFORE.day, 7, tzinfo=UTC),
                    BEFORE,
                    "running",
                    moving_s=2400,
                    distance_m=6000,
                    name="Synthetic easy run",
                )
            ],
            source="garmin",
            raw_item_id=raw.id,
        )
        conn.execute(
            checkin.insert().values(
                subject_id=1,
                date=BEFORE,
                mood=3,
                note="Synthetic check-in",
                updated_at=datetime.now(UTC),
            )
        )
    unify.rebuild(rt.engine)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        page.clock.set_fixed_time(NOW)
        page.rt = rt
        page.base = base
        try:
            page.goto(f"{base}/#/diary")
            page.locator(BOX).wait_for()
            page.locator(DAYS).wait_for()
            yield page
        finally:
            browser.close()


def test_the_say_box_comes_first_and_the_old_form_and_search_are_gone(diary_page):
    page = diary_page
    assert page.locator(BOX).count() == 1
    assert page.locator("[data-note-open], [data-diary-note], [data-diary-search]").count() == 0
    assert page.get_by_role("link", name="More → Search").get_attribute("href") == "#/search"
    top = page.locator(BOX).bounding_box()["y"]
    assert top < 400  # on the first screen, above the days
    layout_settled(page, 390)
    assert run_axe(page) == []


def test_the_days_are_a_feed_with_the_workouts(diary_page):
    """Everything that happened on a day: workouts, notes and check-ins, no toggle."""
    page = diary_page
    days = page.locator(DAYS)
    assert "Synthetic older note." in days.inner_text()
    assert "Synthetic check-in" in days.inner_text()
    assert "Synthetic easy run" in days.inner_text()
    assert page.get_by_role("button", name="Show workouts").count() == 0
    layout_settled(page, 390)
    assert run_axe(page) == []


def test_an_old_search_address_goes_to_more_search(diary_page):
    page = diary_page
    page.goto(f"{page.base}/#/diary?q=older")
    page.wait_for_function("() => location.hash.startsWith('#/search')")
    assert "q=older" in page.evaluate("() => location.hash")


def test_without_an_ai_coach_a_note_saves_with_a_tag_and_a_date(diary_page):
    page = diary_page
    page.locator("#diary-text").fill("Synthetic note typed by hand")
    page.get_by_role("button", name="Add", exact=True).click()
    page.locator(CARD).wait_for()
    assert "No AI coach is set up" in page.locator(f"{BOX} [data-say-status]").inner_text()
    assert page.locator(".ai-mark").count() == 0
    page.locator(f"{CARD} summary", has_text="Add a tag").click()
    page.locator(f"{CARD} [data-tag-choice=travel]").click()
    assert page.locator(f"{CARD} [data-tag=travel]").get_attribute("aria-pressed") == "true"
    assert page.locator(f"{CARD} [data-tag] .ai-mark").count() == 0  # your own choice: no mark
    page.locator(f"{CARD} [name=note_date]").fill(BEFORE.isoformat())
    layout_settled(page, 390)
    assert run_axe(page) == []
    page.locator(f"{CARD} button[type=submit]").click()
    page.get_by_role("button", name="Undo tags").wait_for()
    assert "Synthetic note typed by hand" in page.locator(DAYS).inner_text()
    (note,) = [
        n
        for n in journal.notes(page.rt.engine, Window(BEFORE, DAY))
        if n["text"] == "Synthetic note typed by hand"
    ]
    assert note["tags"] == ["travel"] and str(note["start_date"]) == BEFORE.isoformat()
    assert page.locator("#diary-text").input_value() == ""


@pytest.mark.parametrize("diary_page", ["note"], indirect=True)
def test_ai_tags_a_note_and_undo_removes_them(diary_page):
    page = diary_page
    page.locator("#diary-text").fill("Synthetic late flight, slept badly")
    page.get_by_role("button", name="Add", exact=True).click()
    chips = page.locator(f"{CARD} [data-tag]")
    chips.first.wait_for()
    assert chips.count() == 2
    assert page.locator(f"{CARD} .ai-mark").first.get_attribute("aria-label") == (
        "Filled in by your AI coach"
    )
    layout_settled(page, 390)
    assert run_axe(page) == []
    page.locator(f"{CARD} button[type=submit]").click()
    page.get_by_role("button", name="Undo tags").wait_for()
    assert "Synthetic late flight, slept badly" in page.locator(DAYS).inner_text()
    (note,) = [
        n
        for n in journal.notes(page.rt.engine, Window(DAY, DAY))
        if n["text"] == "Synthetic late flight, slept badly"
    ]
    assert sorted(note["tags"]) == ["bad_sleep", "travel"]
    page.get_by_role("button", name="Undo tags").click()
    page.get_by_text("Tags removed.").wait_for()
    (note,) = [
        n
        for n in journal.notes(page.rt.engine, Window(DAY, DAY))
        if n["text"] == "Synthetic late flight, slept badly"
    ]
    assert note["tags"] == []


@pytest.mark.parametrize("diary_page", ["fail"], indirect=True)
def test_a_failing_ai_keeps_the_words_and_the_fields(diary_page):
    page = diary_page
    page.locator("#diary-text").fill("Synthetic words that must stay")
    page.get_by_role("button", name="Add", exact=True).click()
    page.get_by_text("could not read it").wait_for()
    assert page.locator("#diary-text").input_value() == "Synthetic words that must stay"
    page.locator(f"{CARD} button[type=submit]").click()
    page.locator(".flash .notice").wait_for()
    assert "Synthetic words that must stay" in page.locator(DAYS).inner_text()


def test_by_keyboard_the_box_opens_the_card(diary_page):
    page = diary_page
    page.locator("#diary-text").fill("Synthetic words")
    assert tab_until(
        page, "() => document.activeElement?.matches('[data-say-box] [type=submit]')", steps=40
    )
    page.keyboard.press("Enter")
    page.locator(f"{CARD} [data-say-kind]").first.wait_for()
    assert page.evaluate("() => document.activeElement?.id") == "diary-card-title"


KEPT = "() => sessionStorage.getItem('vs:draft:local:diary-say')"


def _card_of_yesterday(page) -> None:
    page.locator("#diary-text").fill("Synthetic late dinner")
    page.locator(f"{BOX} [type=submit]").click()
    page.locator(f"{CARD} .say-more > summary").click()
    page.locator(f"{CARD} [data-tag-choice=travel]").click()
    page.locator(f"{CARD} [name=note_date]").fill(BEFORE.isoformat())


@pytest.mark.parametrize("diary_page", ["off", "note"], indirect=True)
def test_the_card_comes_back_after_a_reload(diary_page):
    """The Diary's card has no calendar fields; the rest comes back all the same (#1177)."""
    page = diary_page
    _card_of_yesterday(page)
    page.reload()
    page.locator("[data-unsaved-yes]").click()
    page.locator(f"{CARD} [data-tag=travel][aria-pressed=true]").wait_for()
    assert page.locator(f"{CARD} [name=note_date]").input_value() == BEFORE.isoformat()
    assert page.locator("#diary-text").input_value() == "Synthetic late dinner"
    page.locator(f"{CARD} [type=submit]").click()
    page.locator(CARD).wait_for(state="detached")
    saved = journal.notes(page.rt.engine, Window(BEFORE, BEFORE))
    assert "travel" in next(n["tags"] for n in saved if n["text"] == "Synthetic late dinner")
    assert page.evaluate(KEPT) is None


def test_a_card_that_cannot_be_restored_stays_kept(diary_page):
    page = diary_page
    _card_of_yesterday(page)
    page.evaluate("""() => {
      const key = 'vs:draft:local:diary-say';
      const kept = JSON.parse(sessionStorage.getItem(key));
      kept.value['diary-card'].tags = null;  // fails halfway
      sessionStorage.setItem(key, JSON.stringify(kept));
    }""")
    before = json.loads(page.evaluate(KEPT))["value"]
    page.reload()
    page.locator("[data-unsaved-yes]").click()
    page.locator(BOX).get_by_text("This part could not load right now.").wait_for()
    assert page.locator(CARD).count() == 0  # no half-filled card
    assert json.loads(page.evaluate(KEPT))["value"] == before
    page.reload()
    page.locator("[data-unsaved-yes]").wait_for()
