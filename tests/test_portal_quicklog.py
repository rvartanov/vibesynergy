"""Owner Diary: the quick log is on the first screen, and empty saves stay quiet."""

from __future__ import annotations

import os

import pytest
from browser_helpers import portal_server, require_browser

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news

pytestmark = pytest.mark.integration


@pytest.fixture
def portal(runtime):
    chrome = require_browser(axe=False)
    # The everyday start page: the "What changed" card of a release (#140) shows once,
    # above everything, and is already seen here.
    release_news.news(runtime.engine)
    with portal_server(create_portal_app(runtime)) as base:
        yield base, chrome


@pytest.fixture
def browser(portal):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(executable_path=portal[1], headless=True)
        yield launched
        launched.close()


def _page(browser, **viewport):
    context = browser.new_context(viewport=viewport)
    page = context.new_page()
    page_errors: list[str] = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    return page, page_errors


def test_portal_quicklog(portal, browser):
    base = portal[0]
    page, errors = _page(browser, width=390, height=844)
    # #/today lands on the start page; the check-in card holds the quick log.
    page.goto(base + "/#/today")
    quick = page.locator("[data-dash-checkin]")
    quick.wait_for()
    assert quick.count() == 1
    assert page.locator(".diary-checkin").count() == 0
    box = quick.bounding_box()
    assert box is not None and box["y"] < 900
    # A face with each number, from bad to good; much soreness or stress is the bad side. The
    # number stays the button's name.
    faces = {
        field: "".join(quick.locator(f'.ql-dot[data-field="{field}"] .ql-face').all_inner_texts())
        for field in ("sleep_quality", "soreness", "mood", "stress", "motivation")
    }
    assert faces["sleep_quality"] == faces["mood"] == faces["motivation"] == "😫🙁😐🙂😄"
    assert faces["soreness"] == faces["stress"] == "😄🙂😐🙁😫"
    sleep = quick.get_by_role("group", name="Sleep")
    assert sleep.get_by_role("button", name="4", exact=True).count() == 1
    if folder := os.environ.get("PART_SHOT"):
        page.set_viewport_size({"width": 320, "height": 700})
        quick.screenshot(path=f"{folder}/checkin.png")
        page.emulate_media(color_scheme="dark")
        quick.screenshot(path=f"{folder}/checkin-dark.png")
        page.set_viewport_size({"width": 390, "height": 844})
    for field in ("sleep_quality", "soreness", "mood", "stress", "motivation"):
        dot = page.locator(f'.ql-dot[data-field="{field}"][data-value="3"]')
        with page.expect_response(
            lambda response: (
                response.request.method == "POST"
                and "diary/checkin" in response.url
                and response.ok
            )
        ):
            dot.click()
        if field != "motivation":
            page.locator(
                f'.ql-dot[data-field="{field}"][data-value="3"][aria-pressed="true"]'
            ).wait_for()
    # All five answered: the start page folds the check-in to one line. The page then draws
    # itself again with that line in a closed tile, so it is there but need not be in sight.
    page.locator(".checkin-done").wait_for(state="attached")
    saved = page.request.get(base + "/api/diary?period=last_7d")
    assert saved.ok
    checkins = saved.json()["data"]["checkins"]
    row = checkins[-1]
    assert row["sleep_quality"] == row["soreness"] == row["mood"] == 3
    assert row["stress"] == row["motivation"] == 3
    assert not errors


def test_empty_checkin_and_stale_flash(portal, browser):
    base = portal[0]
    page, errors = _page(browser, width=1280, height=900)
    posts: list[str] = []
    page.on(
        "request",
        lambda request: (
            posts.append(request.url)
            if request.method == "POST" and "diary/checkin" in request.url
            else None
        ),
    )
    # The check-in has one place, the quick log on the start page; Health → Diary (#/diary,
    # also the old #/diary/entry, #247) says a note first (#463: the say-it box, no form
    # behind Add a note; pain moved to Health → Complaints).
    page.goto(base + "/#/dashboard")
    page.locator("[data-dash-checkin] .ql-dot").first.wait_for()
    page.goto(base + "/#/diary/entry")
    page.locator("#view [data-diary-say] [data-say-box]").wait_for()
    assert page.locator(".diary-checkin, [data-note-open]").count() == 0
    page.locator("#view [data-say-box] [type=submit]").click()
    page.locator("#view [data-say-status]", has_text="few words").wait_for()
    assert not posts
    assert not errors


def test_the_focus_stays_on_the_answer(portal, browser):
    """Every answer redraws the card: the keyboard stays on the answer just given, goes
    to the advice once all are given, and moves along with Edit check-in and Done editing."""

    def focused(what: str) -> None:
        page.wait_for_function("(what) => document.activeElement?.matches(what)", arg=what)

    page, errors = _page(browser, width=390, height=844)
    page.goto(portal[0] + "/#/dashboard")
    page.locator("[data-dash-checkin] .ql-dot").first.wait_for()
    for field in ("sleep_quality", "soreness", "mood", "stress", "motivation"):
        dot = f'.ql-dot[data-field="{field}"][data-value="4"]'
        page.locator(dot).focus()
        page.keyboard.press("Enter")
        if field != "motivation":
            page.locator(f'{dot}[aria-pressed="true"]').wait_for()
            focused(dot)
    page.locator(".checkin-done").wait_for(state="attached")
    focused("[data-tile=advice] > summary")
    page.locator("details:has([data-edit-checkin]) > summary").click()
    page.locator("[data-edit-checkin]").focus()
    page.keyboard.press("Enter")
    focused(".ql-dot")
    page.locator("[data-checkin-done]").focus()
    page.keyboard.press("Enter")
    focused("[data-edit-checkin]")
    assert not errors


def test_a_note_being_typed_is_left_alone(portal, browser):
    """The quick log of a shared view has a note form. An answer that is saved while you type
    does not take the note away, nor put your keys on an answer button."""
    page, errors = _page(browser, width=390, height=844)
    posts: list[str] = []
    page.on(
        "request",
        lambda request: (
            posts.append(request.post_data or "")
            if request.url.endswith("/diary/checkin")
            else None
        ),
    )
    page.goto(portal[0] + "/#/activities")
    page.locator("#view h1").first.wait_for()
    page.evaluate(
        """async () => {
          const api = performance.getEntriesByType('resource').map((r) => r.name)
            .find((name) => /js\\/api\\.js/.test(name));
          const { mountQuickLog } = await import(api.replace('api.js', 'quicklog.js'));
          const { meta } = await import(api);
          const box = document.createElement('div');
          box.id = 'ql';
          document.body.prepend(box);
          await mountQuickLog(box, await meta(), () => false, { variant: 'page' });
          const { fetch } = window;
          window.fetch = async (url, options) => {
            if (String(url).startsWith('api/diary?')) await new Promise((r) => setTimeout(r, 600));
            return fetch(url, options);
          };
        }"""
    )
    note = page.locator("#ql [data-form=note] textarea")
    with page.expect_response("**/api/diary?*"):
        page.locator('#ql .ql-dot[data-field="mood"][data-value="4"]').click()
        page.locator("#ql [data-open=note]").click()
        page.keyboard.type("Legs felt heavy ")
    page.wait_for_timeout(200)  # the answer that came back would be drawn by now
    page.keyboard.type("1 2 3")
    assert note.input_value() == "Legs felt heavy 1 2 3"
    assert len(posts) == 1, posts
    # What is typed on while it is saved stays.
    page.evaluate(
        """() => {
          const { fetch } = window;
          window.fetch = async (url, options) => {
            const slow = String(url).startsWith('api/diary/note');
            if (slow) await new Promise((r) => setTimeout(r, 500));
            return fetch(url, options);
          };
        }"""
    )
    page.locator("#ql [data-form=note] [type=submit]").click()
    note.focus()
    note.press("End")
    page.keyboard.type(" and more")
    page.locator("#ql .ok-text", has_text="Note saved.").wait_for()
    assert note.is_visible() and note.input_value() == "Legs felt heavy 1 2 3 and more"
    page.evaluate("() => document.querySelector('#ql [data-said]')?.remove()")
    # Saved, the note is out of the way, and the keyboard is back on its button.
    page.locator("#ql [data-form=note] [type=submit]").focus()
    page.keyboard.press("Enter")
    page.locator("#ql .ok-text", has_text="Note saved.").wait_for()
    assert not note.is_visible() and note.input_value() == ""
    page.wait_for_function("() => document.activeElement?.matches('#ql [data-open=note]')")
    assert len(posts) == 1 and not errors
