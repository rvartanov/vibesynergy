# ruff: noqa: F811
"""Quick add, "say it first" (#463) at phone width: one text line for the AI coach, a "Check
and save" card with the fields it filled marked, Done or Planned that follows the date, the
plain buttons that stay, and the line greyed with its reason when there is no AI coach or its
budget is used up. Axe clean, no sideways scroll, by keyboard. The model is a scripted fake and
the days are counted from today, so the tests do not depend on the weekday. Synthetic data."""

import json
import time
from datetime import timedelta

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from sqlalchemy import select
from test_chat import FakeModel, enable, rt, said  # noqa: F401

from vibesynergy.coach_runner import chat, runner
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news
from vibesynergy.store.schema import activity_unified, calendar_item

pytestmark = pytest.mark.integration
DIALOG = "dialog.quick-dialog[open]"
CARD = f"{DIALOG} [data-say-card]"


def draft(**fields):
    return said(json.dumps(fields))


def _sideways(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


@pytest.fixture
def quick(rt, monkeypatch, request):
    """The portal at 390 px with Quick add closed. ``request.param``: ``"off"`` (no AI coach),
    ``"budget"`` (the monthly limit is used up) or a function of today that gives the model's
    scripted answers."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    mode = getattr(request, "param", "off")
    today = today_in(rt.settings.timezone)
    prefs.save(rt.settings.data_dir, {"language": "en"})
    release_news.news(rt.engine)
    fake = None
    if mode != "off":
        enable(rt)
        if mode == "budget":
            monkeypatch.setattr(chat, "unavailable", lambda rt: "budget")
        else:
            fake = FakeModel(*mode(today))
            monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(rt)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        page.add_init_script(axe_script())
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.rt, page.today, page.fake = rt, today, fake
        try:
            page.goto(f"{base}/#/schedule?view=month&date={today.isoformat()}")
            page.locator(".quick-add").click()
            page.locator(f"{DIALOG} textarea").wait_for()
            yield page
            assert not errors, errors
        finally:
            browser.close()


def _say(page, words: str) -> None:
    page.locator(f"{DIALOG} textarea").fill(words)
    page.get_by_role("button", name="Send", exact=True).click()
    page.locator(CARD).wait_for()


def _activities(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(activity_unified)).mappings()]


def _items(rt, count: int | None = None) -> list[dict]:
    """The calendar's items that are not removed; with ``count`` wait until there are that
    many (an Undo removes the item with a mark, a moment after the click)."""
    for _ in range(50):
        with rt.engine.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    select(calendar_item).where(calendar_item.c.deleted_at.is_(None))
                ).mappings()
            ]
        if count is None or len(rows) == count:
            break
        time.sleep(0.1)
    return rows


def _filled(page) -> None:
    page.wait_for_function(
        "() => /filled in/.test(document.querySelector('[data-say-status]').textContent)"
    )


def test_the_dialog_opens_on_one_line_with_the_plain_ways_below(quick):
    page = quick
    dialog = page.locator(DIALOG)
    assert dialog.get_by_role("textbox", name="Say what you did or plan").count() == 1
    assert dialog.locator(".quick-choice-t").all_inner_texts() == [
        "Measurement",
        "Morning check-in",
    ]
    assert dialog.locator(".quick-types button").all_inner_texts() == [
        "Training",
        "Note",
        "Race or event",
        "Activity",
    ]
    assert not dialog.get_by_text("Tell your AI coach").count()
    layout_settled(page, 390)
    assert run_axe(page) == []
    assert _sideways(page) <= 1
    # Nothing is below the fold: the last row ends inside the viewport.
    bottom = dialog.locator(".quick-types").evaluate("el => el.getBoundingClientRect().bottom")
    assert bottom <= 844


@pytest.mark.parametrize("quick", ["off"], indirect=True)
def test_without_an_ai_coach_the_line_is_greyed_and_the_buttons_work(quick):
    page = quick
    dialog = page.locator(DIALOG)
    assert dialog.locator("textarea").is_disabled()
    assert dialog.get_by_role("button", name="Send", exact=True).is_disabled()
    link = dialog.get_by_role("link", name="Set up the AI coach in Settings")
    assert link.get_attribute("href") == "#/coach/settings"
    assert "No AI coach is set up." in dialog.inner_text()
    layout_settled(page, 390)
    assert run_axe(page) == []
    dialog.get_by_role("button", name="Activity").click()
    dialog.get_by_label("Minutes").fill("30")
    dialog.get_by_role("button", name="Save", exact=True).click()
    dialog.locator("[data-quick-undo]").wait_for()
    assert len(_activities(page.rt)) == 1


@pytest.mark.parametrize(
    "quick",
    [
        lambda today: [
            # The model says "workout" for a day that is over: the date wins.
            draft(
                kind="workout",
                title="Easy run",
                day=(today - timedelta(days=2)).isoformat(),
                time="7:30",
                sport="run",
                minutes=60,
                distance_km=10,
            )
        ]
    ],
    indirect=True,
)
def test_a_past_day_is_done_marked_and_saved_with_undo(quick):
    page, rt = quick, quick.rt
    two_days_ago = (page.today - timedelta(days=2)).isoformat()
    _say(page, "Synthetic: ran ten km two days ago")
    assert page.locator(f"{CARD} h3").inner_text() == "Check and save"
    _filled(page)
    card = page.locator(CARD)
    assert card.locator("[name=title]").input_value() == "Easy run"
    assert card.locator("[name=day]").input_value() == two_days_ago
    assert card.locator("[name=sport]").input_value() == "run"
    assert card.locator("[name=minutes]").input_value() == "60"
    assert card.locator("[name=time]").input_value() == "07:30"
    assert card.locator("[data-say-tense=done]").get_attribute("aria-pressed") == "true"
    assert card.locator("[data-say-tense=planned]").get_attribute("aria-pressed") == "false"
    marks = card.locator(".ai-mark")
    assert marks.count() >= 6
    assert {m.get_attribute("aria-label") for m in marks.all()} == {"Filled in by your AI coach"}
    assert page.fake.requests[0]["messages"][0]["content"] == "Synthetic: ran ten km two days ago"
    layout_settled(page, 390)
    assert run_axe(page) == []
    assert _sideways(page) <= 1
    assert _activities(rt) == []  # nothing is saved before Save
    card.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text("Saved: the activity is in your calendar.").wait_for()
    (row,) = _activities(rt)
    assert row["name"] == "Easy run" and row["elapsed_s"] == 3600.0
    assert row["distance_m"] == 10000.0 and row["local_date"].isoformat() == two_days_ago
    page.locator(f"{DIALOG} textarea").wait_for()
    assert page.locator(f"{DIALOG} textarea").input_value() == ""
    page.get_by_role("button", name="Undo", exact=True).click()
    page.get_by_text("Removed again.").wait_for()
    assert _activities(rt) == []


@pytest.mark.parametrize(
    "quick",
    [
        lambda today: [
            draft(
                kind="activity",
                title="Long ride",
                day=(today + timedelta(days=2)).isoformat(),
                sport="ride",
                minutes=120,
            )
        ]
    ],
    indirect=True,
)
def test_a_later_day_is_planned_and_the_chips_change_it(quick):
    page, rt = quick, quick.rt
    _say(page, "Synthetic: a long ride the day after tomorrow")
    _filled(page)
    card = page.locator(CARD)
    assert card.locator("[data-say-tense=planned]").get_attribute("aria-pressed") == "true"
    assert card.locator("[data-say-tense-mark] .ai-mark").count() == 1
    card.locator("[data-say-tense=done]").click()  # your own choice: the mark goes
    assert card.locator("[data-say-tense-mark] .ai-mark").count() == 0
    card.locator("[data-say-tense=planned]").click()
    card.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text("Saved: Long ride.").wait_for()
    (item,) = _items(rt, 1)
    assert item["name"] == "Long ride" and item["kind"] == "workout"
    assert item["date"] == page.today + timedelta(days=2) and item["sport"] == "ride"
    assert item["notes"] == "Synthetic: a long ride the day after tomorrow"
    page.get_by_role("button", name="Undo", exact=True).click()
    page.get_by_text("Removed again.").wait_for()
    assert _items(rt, 0) == []


@pytest.mark.parametrize(
    "quick",
    [
        lambda today: [
            draft(kind="race", title="Synthetic 10k", day=(today + timedelta(days=30)).isoformat())
        ]
    ],
    indirect=True,
)
def test_what_the_sentence_leaves_open_stays_empty(quick):
    page, rt = quick, quick.rt
    _say(page, "Synthetic: a 10k race next month")
    _filled(page)
    card = page.locator(CARD)
    assert card.locator("[name=sport]").input_value() == ""  # never guessed
    assert card.locator("[name=time]").input_value() == ""
    card.get_by_role("button", name="Save", exact=True).click()
    card.get_by_text("Choose a sport.").wait_for()
    assert _items(rt) == []
    card.locator("[name=sport]").select_option("run")
    card.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text("Saved: Synthetic 10k.").wait_for()
    assert [i["kind"] for i in _items(rt, 1)] == ["race"]


@pytest.mark.parametrize(
    "quick",
    [lambda today: [draft(kind="pain", body_part="calf", side="left", pain=9, since="2000-01-01")]],
    indirect=True,
)
def test_a_complaint_gets_the_same_card_as_on_today_and_never_a_score(quick):
    page = quick
    _say(page, "Synthetic: left calf hurts")
    page.wait_for_function(
        "() => document.querySelector('[data-say-card] [name=body_part]')?.value === 'calf'"
    )
    card = page.locator(CARD)
    assert card.locator("[name=pain]").input_value() == ""
    assert card.locator("[data-say-kind=pain]").get_attribute("aria-pressed") == "true"
    card.get_by_role("button", name="Save", exact=True).click()
    card.get_by_text("Choose how much it hurts", exact=False).wait_for()


@pytest.mark.parametrize("quick", [lambda today: [ModelError("down", retry=True)]], indirect=True)
def test_a_failing_ai_keeps_the_words_and_the_plain_fields_work(quick):
    page, rt = quick, quick.rt
    _say(page, "Synthetic: physio on Friday")
    page.get_by_text("could not read it").wait_for()
    assert page.locator(f"{DIALOG} textarea").input_value() == "Synthetic: physio on Friday"
    assert page.locator(f"{DIALOG} textarea").is_enabled()  # a failure does not grey the line
    card = page.locator(CARD)
    card.get_by_role("button", name="Calendar note").click()
    card.locator("[name=title]").fill("Physio")
    card.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text("Saved: Physio.").wait_for()
    (item,) = _items(rt, 1)
    assert item["kind"] == "other" and item["date"] == page.today


@pytest.mark.parametrize("quick", ["budget"], indirect=True)
def test_over_the_budget_the_line_greys_out_and_the_fields_stay(quick):
    page = quick
    _say(page, "Synthetic: a swim tomorrow")
    page.get_by_text("reached its monthly limit").first.wait_for()
    dialog = page.locator(DIALOG)
    assert dialog.locator("textarea").is_disabled()
    assert dialog.locator("textarea").input_value() == "Synthetic: a swim tomorrow"
    assert dialog.get_by_role("link", name="Set up the AI coach in Settings").count() == 1
    assert page.locator(CARD).count() == 1  # the card and its fields are still there
    layout_settled(page, 390)
    assert run_axe(page) == []


@pytest.mark.parametrize(
    "quick", [lambda today: [draft(kind="note", tags=["travel"])]], indirect=True
)
def test_by_keyboard_the_line_sends_and_the_card_gets_focus(quick):
    page = quick
    page.locator(f"{DIALOG} textarea").focus()
    page.keyboard.type("Synthetic: late flight")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.textContent.trim()") == "Send"
    page.keyboard.press("Enter")
    page.locator(CARD).wait_for()
    assert page.evaluate("document.activeElement.id") == "qa-card-title"
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="detached")
