"""Complaints, Workouts and an activity's texts after the chat (js/after_chat.js): closing the
chat while the AI coach still writes, and what it saves after that shows by itself, once. A
field you are typing in is not drawn over, and what it holds stays. Made-up data; the chat is
an empty dialog, so there is no model."""

import json
from datetime import UTC, datetime, time

import pytest
from browser_helpers import portal_server, require_browser
from test_evidence import put

from vibesynergy.core.timeutil import today_in
from vibesynergy.model import Activity
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import journal, knowledge, own_workouts, workout_texts

pytestmark = pytest.mark.integration

# A chat that is closed again while the coach still writes: its Stop button is there.
LEAVE_THE_CHAT = """() => {
  const dialog = document.createElement("dialog");
  dialog.className = "chat-dialog";
  dialog.innerHTML = "<button data-chat-stop>Stop</button>";
  document.body.append(dialog);
  dialog.showModal();
  return new Promise((done) => {
    dialog.addEventListener("close", () => setTimeout(done, 600));
    dialog.close();
  });
}"""
DONE = "() => { document.querySelector('[data-chat-stop]').hidden = true; }"


def _workout(engine, cue: str) -> None:
    knowledge.upsert_article(
        engine,
        slug="my-synthetic-run",
        author="user",
        title="My synthetic run",
        body_md=own_workouts.body_for(
            sport="run", purpose="Synthetic purpose.", text=f"{cue}\n\nMain set\n- 10m Z2 HR"
        ),
        topic=own_workouts.TOPIC,
        layer="private",
    )


@pytest.fixture
def page_of(runtime):
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "en"})

    def meta(route) -> None:
        reply = route.fetch().json()
        reply["data"]["coach_chat"] = True
        route.fulfill(content_type="application/json", body=json.dumps(reply))

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 375, "height": 800})
        page.route("**/api/meta*", meta)

        def show(route: str):
            page.goto(f"{base}/{route}")
            return page

        yield show
        browser.close()


def test_a_complaint_logged_after_the_chat_closed_shows(runtime, page_of):
    today = today_in(runtime.settings.timezone)

    def log(**more) -> str:
        return journal.log_injury(runtime.engine, today=today, when=today, **more)["id"]

    calf = log(body_part="calf", side="left", pain=4, note_text="First note.")
    page = page_of("#/injuries")
    row = page.locator(f"[data-now] [data-id='{calf}']")
    row.locator("[data-complaint-row] > summary").click()
    entry = page.locator(f"[data-log] [data-entry^='{calf}|']")
    entry.locator("[data-entry-comment-open]").click()
    comment = entry.locator("[data-entry-comment] [name=text]")
    comment.fill("Half a sen")
    page.evaluate(LEAVE_THE_CHAT)
    comment.focus()
    log(body_part="shoulder", side="right", pain=2)
    page.evaluate(DONE)
    page.wait_for_timeout(700)
    assert page.locator("[data-now] [data-id]").count() == 1  # not while you type
    assert comment.evaluate("(el) => el === document.activeElement")
    comment.evaluate("(el) => el.blur()")
    page.locator("[data-now] [data-id]").nth(1).wait_for()
    assert row.locator("[data-complaint-row]").get_attribute("open") is not None
    assert comment.input_value() == "Half a sen" and comment.is_visible()


def test_a_workout_changed_after_the_chat_closed_shows(runtime, page_of):
    _workout(runtime.engine, "First cue.")
    page = page_of("#/workouts")
    row = page.locator("details.wk-row", has=page.locator("summary:has-text('My synthetic run')"))
    row.locator("> summary").click()
    row.get_by_text("First cue.").first.wait_for()
    # Asked from a field: the closing chat gives the focus back to it, and that is not typing.
    row.locator(".wk-ask > summary").click()
    wish = row.locator(".wk-ask-form [name=request]")
    wish.focus()
    _workout(runtime.engine, "Cue in between.")
    page.evaluate(LEAVE_THE_CHAT)
    row.get_by_text("Cue in between.").first.wait_for()
    if not wish.is_visible():
        row.locator(".wk-ask > summary").click()
    wish.fill("A bit shor")
    _workout(runtime.engine, "Second cue.")  # the list itself stays the same
    page.evaluate(DONE)
    page.wait_for_timeout(700)
    assert row.get_by_text("Second cue.").count() == 0  # not while you type
    assert wish.evaluate("(el) => el === document.activeElement")
    wish.evaluate("(el) => el.blur()")
    row.get_by_text("Second cue.").first.wait_for()
    assert row.get_attribute("open") is not None
    assert wish.input_value() == "A bit shor"


def test_texts_written_after_the_chat_closed_show(runtime, page_of):
    day = today_in(runtime.settings.timezone)  # the chat writes for recent activities only
    start = datetime.combine(day, time(8), UTC)
    activity = Activity("example", start, day, "running", name="Synthetic run", elapsed_s=1800)
    put(runtime, "garmin", activity)
    group = "garmin:example"
    page = page_of(f"#/activity/{group}")
    public = page.locator("[data-wt-field=public] [name=public]")
    name = page.locator("[data-wt-field=name] [name=name]")
    public.wait_for()
    page.evaluate(LEAVE_THE_CHAT)
    name.fill("My own na")
    workout_texts.set_texts(runtime.engine, group, public="By the coach", author="client:coach")
    page.evaluate(DONE)
    page.wait_for_timeout(700)
    assert name.input_value() == "My own na"
    assert name.evaluate("(el) => el === document.activeElement")
    name.evaluate("(el) => el.blur()")
    page.wait_for_function(
        "() => document.querySelector('[data-wt-field=public] [name=public]').value"
        " === 'By the coach'"
    )
    assert name.input_value() == "My own na"
