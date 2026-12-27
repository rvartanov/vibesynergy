# ruff: noqa: F811
"""Settings → AI coach as one page (#463) at phone width: the sentence box, four closed rows
with a one-line summary, the AI diff with its marks and Undo, the plain controls without an
AI coach, the explicit Save of Limits and provider, and the old addresses. Axe clean, no
sideways scroll. The model is a scripted fake; every word and amount is synthetic."""

import json
import os

import pytest
from browser_helpers import axe_script, layout_settled, portal_server, require_browser, run_axe
from test_chat import FakeModel, enable, rt, said  # noqa: F401

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_profiles, kb_seeds, knowledge

pytestmark = pytest.mark.integration
ROWS = ("coach", "tasks", "limits", "speech", "advanced")


def answer(**fields):
    return said(json.dumps(fields))


@pytest.fixture
def settings_page(rt, monkeypatch, request):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    mode = getattr(request, "param", "off")
    for seed in kb_seeds.load():
        if seed.topic == coach_profiles.TOPIC:
            knowledge.upsert_article(
                rt.engine,
                slug=seed.slug,
                title=seed.title,
                body_md=seed.body_md,
                topic=seed.topic,
                author="seed:docs/kb",
            )
    prefs.save(rt.settings.data_dir, {"language": "en"})
    script = {
        "off": [],
        "ok": [answer(detail="detailed", language="en", tasks_off=["block"])],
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
        page.rt = rt
        page.base = base
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.errors = errors
        try:
            page.goto(f"{base}/#/coach/settings")
            page.locator("[data-setup]").wait_for()
            page.locator('details[data-row="advanced"] [data-body="advanced-runner"] h3').wait_for(
                state="attached"
            )
            yield page
        finally:
            browser.close()


def clean(page):
    """axe's violations with the page at the top: after a row opens the page scrolls, and the
    sticky header then covers part of Settings' tab row, which axe counts as too close."""
    page.evaluate("window.scrollTo(0, 0)")
    return run_axe(page)


def row(page, name):
    return page.locator(f'details[data-row="{name}"]')


def head(page, name):
    return row(page, name).locator(":scope > summary")


def test_the_page_is_a_sentence_box_and_five_closed_rows(settings_page):
    page = settings_page
    assert page.get_by_role("heading", level=1).inner_text() == "AI coach"
    assert [
        page.locator("details[data-row]").nth(i).get_attribute("data-row") for i in range(len(ROWS))
    ] == list(ROWS)
    for name in ROWS:
        assert row(page, name).get_attribute("open") is None
        assert head(page, name).locator("[data-summary]").inner_text().strip() != ""
    assert "No profile" in head(page, "coach").inner_text()
    layout_settled(page, 390)
    assert clean(page) == []
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1
    # One row open at a time, each axe clean at phone width.
    for name in ROWS:
        head(page, name).click()
        assert row(page, name).get_attribute("open") is not None
        assert page.locator("details[data-row][open]").count() == 1
        layout_settled(page, 390)
        found = clean(page)
        assert not found, (
            name,
            json.dumps([n for v in found for n in v["nodes"]], indent=1)[:3000],
        )
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1, name
    assert not page.errors, page.errors


def test_without_an_ai_coach_the_box_is_greyed_with_its_reason_and_the_fields_work(settings_page):
    page = settings_page
    assert page.locator("#setup-text").is_disabled()
    assert page.get_by_role("button", name="Suggest changes").is_disabled()
    why = page.locator("#setup-why")
    assert "No AI coach is set up" in why.inner_text()
    assert page.locator("#setup-text").get_attribute("aria-describedby") == "setup-why"
    why.get_by_role("link", name="Open Limits and provider").click()
    assert row(page, "limits").get_attribute("open") is not None
    # Plain controls: choose a detail level, saved at once.
    head(page, "coach").click()
    page.locator("#coach-detail").select_option("detailed")
    page.get_by_text("Saved.").first.wait_for()
    assert coach_profiles.policy_values(page.rt.engine)["detail"] == "detailed"
    head(page, "coach").filter(has_text="Detailed").wait_for()


@pytest.mark.parametrize("settings_page", ["ok"], indirect=True)
def test_a_sentence_gives_a_diff_that_applies_with_marks_and_undo(settings_page):
    page = settings_page
    page.locator("#setup-text").fill("Synthetic: more detail, in English, no block reviews")
    page.get_by_role("button", name="Suggest changes").click()
    page.locator("#setup-diff-title", has_text="Suggested changes").wait_for()
    lines = page.locator("[data-setup-diff] .setup-lines li").all_inner_texts()
    assert any("Explanation detail" in x and "Concise → Detailed" in x for x in lines), lines
    assert any("Block review" in x and "On → Off" in x for x in lines), lines
    # Nothing changed yet; no provider, key, limit or contact line is ever offered.
    assert coach_profiles.policy_values(page.rt.engine)["detail"] == "concise"
    assert not any(w in " ".join(lines) for w in ("limit", "key", "provider", "Contact"))
    layout_settled(page, 390)
    assert clean(page) == []
    page.get_by_role("button", name="Apply").click()
    page.locator("#setup-diff-title", has_text="Changed by your AI coach").wait_for()
    marks = page.locator("[data-setup-diff] .ai-mark")
    assert marks.count() == 3
    assert marks.first.get_attribute("aria-label") == "Filled in by your AI coach"
    assert coach_profiles.policy_values(page.rt.engine)["detail"] == "detailed"
    assert runner_settings.load(page.rt).schedule["block"]["on"] is False
    head(page, "coach").filter(has_text="Detailed").wait_for()  # the closed row says it too
    layout_settled(page, 390)
    assert clean(page) == []
    # Each line has its own Undo.
    page.get_by_role("button", name="Undo: Explanation detail").click()
    page.locator("[data-diff-status]", has_text="Undone: Explanation detail").wait_for()
    assert coach_profiles.policy_values(page.rt.engine)["detail"] == "concise"
    assert runner_settings.load(page.rt).schedule["block"]["on"] is False
    page.get_by_role("button", name="Undo: Block review").click()
    page.locator("[data-diff-status]", has_text="Undone: Block review").wait_for()
    assert runner_settings.load(page.rt).schedule["block"]["on"] is True
    assert not page.errors, page.errors


@pytest.mark.parametrize("settings_page", ["fail"], indirect=True)
def test_a_failed_call_falls_back_to_the_controls(settings_page):
    page = settings_page
    page.locator("#setup-text").fill("Synthetic sentence")
    page.get_by_role("button", name="Suggest changes").click()
    page.locator("[data-setup-status]", has_text="Use the controls below").wait_for()
    assert page.locator("[data-setup-diff]").inner_text().strip() == ""
    assert page.locator("#setup-text").input_value() == "Synthetic sentence"
    head(page, "coach").click()
    assert page.locator("#coach-language").is_enabled()


def test_limits_and_provider_save_with_the_save_button(settings_page):
    page = settings_page
    head(page, "limits").click()
    page.locator("[data-api-limit] > summary").click()
    cap = page.locator("#coach-runner-cap")
    cap.fill("41")
    cap.press("Tab")
    page.wait_for_timeout(800)
    assert runner_settings.load(page.rt).monthly_cap_usd != 41  # typing alone saves nothing
    page.locator("[data-limits-save]").click()
    page.locator("[data-runner-status]", has_text="Saved.").first.wait_for()
    assert runner_settings.load(page.rt).monthly_cap_usd == 41


def test_the_monthly_limit_switches_off_and_its_amount_saves_beside_it(settings_page):
    page = settings_page
    head(page, "limits").click()
    page.locator("[data-api-limit] > summary").click()
    page.locator("#coach-runner-cap").fill("150")
    page.locator("[data-cap-save]").click()
    page.locator("[data-runner-status]", has_text="Saved.").first.wait_for()
    assert runner_settings.load(page.rt).monthly_cap_usd == 150
    switch = page.get_by_role("switch", name="Monthly limit in dollars")
    switch.uncheck()  # saves at once
    page.locator("#coach-runner-cap:disabled").wait_for()
    saved = runner_settings.load(page.rt)
    assert saved.monthly_cap_on is False and saved.monthly_cap_usd == 150
    assert switch.is_visible()  # the fold stays open
    page.locator("[data-limits-save]").click()  # the rest still saves with the limit off
    page.locator("[data-runner-status]", has_text="Saved.").first.wait_for()
    assert runner_settings.load(page.rt).monthly_cap_on is False
    if folder := os.environ.get("PART_SHOT"):
        page.set_viewport_size({"width": 390, "height": 844})
        switch.scroll_into_view_if_needed()
        page.screenshot(path=f"{folder}/limit-off.png")
    assert not page.errors, page.errors


def test_no_part_of_the_settings_shows_an_amount(settings_page):
    """A subscription has no price per run (#1068)."""
    page = settings_page
    for part in ("tasks", "limits", "advanced"):
        head(page, part).click()
        assert "$" not in page.locator("#view").inner_text(), part


def test_the_reply_task_is_a_card_of_its_own(settings_page):
    page = settings_page
    head(page, "tasks").click()
    page.locator('details[data-group-card="chat"] > summary').click()
    text = row(page, "tasks").inner_text()
    assert "Answer to your reply" in text
    assert "Not built yet" not in text


def test_old_addresses_open_the_page_on_their_row(settings_page):
    page = settings_page
    for old, name in (
        ("#/coach/tasks", "tasks"),
        ("#/coach/prompts", "advanced"),
        ("#/settings/coach", "coach"),
    ):
        page.goto(f"{page.base}/{old}")
        page.locator("[data-setup]").wait_for()
        assert page.evaluate("location.hash") == f"#/coach/settings?open={name}"
        assert row(page, name).get_attribute("open") is not None
    page.goto(f"{page.base}/#/coach")
    tabs = page.get_by_role("navigation", name="Coach").locator("a").all_inner_texts()
    assert tabs == ["Messages", "Conversations", "Memory", "Log"]


def open_morning(page):
    if row(page, "tasks").get_attribute("open") is None:
        head(page, "tasks").click()
    card = page.locator('details[data-task-card="morning"]')
    card.wait_for(state="attached")
    group = page.locator('details[data-group-card="daily"]')
    if group.get_attribute("open") is None:
        group.locator("> summary").click()
    if card.get_attribute("open") is None:
        card.locator("> summary").click()
    return card


def test_who_handles_a_task_is_greyed_until_an_agent_is_connected_then_saves_with_undo(
    settings_page,
):
    from test_task_handler import connect

    page = settings_page
    card = open_morning(page)
    pick = card.get_by_label("Who handles it")
    assert pick.input_value() == "builtin"
    assert pick.locator("option[value=mcp]").is_disabled()
    assert pick.locator("option[value=both]").is_disabled()
    reason = card.locator("[data-handler-reason]")
    assert "Connect your own AI agent over MCP first, with permission" in reason.inner_text()
    assert reason.get_by_role("link", name="How to connect").get_attribute("href") == (
        "#/settings/sharing"
    )
    assert "reason" in pick.get_attribute("aria-describedby")
    layout_settled(page, 390)
    assert clean(page) == []
    # An MCP connection was made: the choices open and save at once.
    connect(page.rt)
    page.reload()
    page.locator("[data-setup]").wait_for()
    card = open_morning(page)
    pick = card.get_by_label("Who handles it")
    assert not pick.locator("option[value=mcp]").is_disabled()
    assert card.locator("[data-handler-reason]").count() == 0
    pick.select_option("mcp")
    page.get_by_text("Saved.").first.wait_for()
    assert runner_settings.load(page.rt).tasks["morning"]["handler"] == "mcp"
    assert "Your own AI agent" in card.locator("> summary").inner_text()
    layout_settled(page, 390)
    assert clean(page) == []
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 1
    page.get_by_role("button", name="Undo").first.click()
    for _ in range(50):
        if "handler" not in runner_settings.load(page.rt).tasks["morning"]:
            break
        page.wait_for_timeout(100)
    assert "handler" not in runner_settings.load(page.rt).tasks["morning"]
    assert pick.input_value() == "builtin"
    assert not page.errors, page.errors


def test_advanced_shows_the_weekly_check_in_plain_sentences(settings_page):
    from vibesynergy.query import harness_audit

    page = settings_page
    found = {
        "week": "2026-W45",
        "from": "2026-11-02",
        "to": "2026-11-08",
        "tasks": [],
        "findings": [
            {"rule": "task_failed", "task": "morning", "n": 2, "total": 7, "evidence": "ZZZ"},
            {"rule": "cost_up", "task": "weekly", "cost": 0.031, "before": 0.012},
            {"rule": "proposal_waiting", "n": 3, "days": 3},
        ],
    }
    with page.rt.engine.begin() as conn:
        harness_audit.keep(conn, "test", found)
    page.reload()
    head(page, "advanced").click()
    check = page.locator("[data-harness-audit]")
    check.wait_for()
    assert check.locator("li").count() == 2  # the older cost finding is not shown (#1068)
    assert "Morning advice: did not finish 2 of 7 times." in check.inner_text()
    assert "ZZZ" not in check.inner_text()
    layout_settled(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert clean(page) == []
    assert page.errors == []
