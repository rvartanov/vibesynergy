"""The plan wizard on its own (#1189, ``js/plan_wizard.js``): mounted with made-up answers and
functions of the test, without any request. By keyboard, at phone and desktop width and at
200% zoom, clean for axe; a double click, a failed save and a reload lose nothing."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from browser_helpers import axe_at_top, axe_script, portal_server, require_browser

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import release_news

pytestmark = pytest.mark.integration

NONE = {"value": None, "from": "unknown"}
STEPS = {"longest": [0.1, 5], "week": [0.1, 15], "quality": [0, 15]}
LEVELS = {"never": 0, "sometimes": 15, "weekly": 20}
METRICS = {"run": ("threshold_pace", "lthr"), "ride": ("ftp", "lthr"), "swim": ("css",)}
BUILDER = "[data-ready], [data-plan-form]"  # the page is there, with or without plan templates
MOUNT = """async ({start, kept, fail}) => {
  const { mountWizard } = await import(
    document.querySelector('script[src$="/app.js"]').src.replace("app.js", "plan_wizard.js"));
  window.saved = []; window.kept = null; window.fail = fail;
  window.thresholds = []; window.results = [];
  let host = document.querySelector("#wizard-host");
  if (!host) {
    // A main of its own: what the app's page still loads goes to the old one, not over the wizard.
    const main = document.querySelector("main");
    const own = main.cloneNode(false);
    own.innerHTML = '<h2>Test</h2><div id="wizard-host"></div>';
    main.replaceWith(own);
    host = document.querySelector("#wizard-host");
  }
  const later = () => new Promise((done) => setTimeout(done, 150));
  window.held = null;
  mountWizard(host, {
    start, kept,
    onChange: (state) => { window.kept = state; },
    save: async (outcome) => {
      await (window.held || later());
      if (window.fail) { window.fail = false; throw new Error("no"); }
      window.saved.push(outcome);
    },
    saveThreshold: async (row) => { await later(); window.thresholds.push(row); },
    fromResult: async (result) => { window.results.push(result); return 252; },
    limitsHref: "#/injuries",
    focus: true,
  });
}"""


def _sport(sport: str, **known: Any) -> dict[str, Any]:
    return {
        "longest": NONE,
        "week": NONE,
        "quality": NONE,
        **({} if sport == "swim" else {"long_days": NONE}),
        "thresholds": {m: NONE for m in METRICS[sport]},
        "faster": LEVELS,
        "steps": STEPS,
        **known,
    }


def _start(*sports: str, **more: Any) -> dict[str, Any]:
    return {
        "day": "2027-01-06",
        "sports": {s: _sport(s) for s in sports},
        **{k: NONE for k in ("training_days", "hours_max", "strength", "limits")},
        **more,
    }


def _known() -> dict[str, Any]:
    def seen(value: float) -> dict[str, Any]:
        return {"value": value, "from": "known", "basis": "recorded"}

    def setting(value: Any) -> dict[str, Any]:
        return {"value": value, "from": "known", "basis": "setting"}

    hard = {"value": 32, "from": "estimated", "basis": "recordings", "often": "sometimes"}
    pace = {"value": 255, "from": "estimated", "basis": "race", "on": "2026-12-12"}
    start = _start("run", training_days=setting([1, 3, 6]), hours_max=setting(5))
    start["sports"]["run"] |= {"longest": seen(80), "week": seen(150), "quality": hard}
    start["sports"]["run"]["thresholds"]["threshold_pace"] = {**pace, "distance_m": 10000}
    return start


@pytest.fixture
def portal(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    release_news.news(runtime.engine)  # the first look counts this version's news as seen
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)

        def open_at(width: int, height: int = 800) -> Any:
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_init_script(axe_script())
            page = context.new_page()
            page.goto(f"{base}/#/planning/builder")
            page.locator(BUILDER).first.wait_for(timeout=20000)
            return page

        yield open_at
        browser.close()


def _mount(page, start, kept=None, fail=False) -> None:
    page.evaluate(MOUNT, {"start": start, "kept": kept, "fail": fail})


def _clean(page, name: str = "") -> None:
    violations = axe_at_top(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, "the page scrolls sideways"
    if name and (folder := os.environ.get("VIBESYNERGY_SCREENSHOTS")):
        width = page.viewport_size["width"]
        page.screenshot(path=Path(folder) / f"{name}-{width}.png", full_page=True)


def _step(page) -> str:
    return page.locator("[data-step]").get_attribute("data-step")


# 640 px wide is a screen of 1280 at 200% zoom.
@pytest.mark.parametrize("width", [375, 640, 1280])
def test_every_question_by_keyboard_for_somebody_without_data(portal, width):
    page = portal(width)
    _mount(page, _start("run"))
    seen = []
    while (step := _step(page)) != "summary":
        seen.append(step)
        # The new question is read out: its heading has the focus.
        assert page.evaluate("document.activeElement.tagName") == "H3"
        _clean(page, f"wizard-{len(seen)}-{step}")
        if step in ("week", "longest"):
            page.keyboard.press("Tab")
            if step == "week":  # "Previous" is not there on the first question
                assert page.locator("[data-back]").count() == 0
            page.keyboard.type("1")
            page.keyboard.press("Tab")
            page.keyboard.type("30")
            if step == "week":
                page.keyboard.press("Tab")
                page.keyboard.type("2")
        if step == "faster":
            page.locator("input[value='sometimes']").focus()
            page.keyboard.press("Space")
        page.keyboard.press("Enter") if step in ("week", "longest", "faster") else page.locator(
            "button[type=submit]"
        ).press("Enter")
    assert seen == ["week", "longest", "faster", "threshold", "days", "strength"]
    _clean(page, "wizard-7-summary")
    page.locator("[data-save]").press("Enter")
    page.wait_for_function("() => window.saved.length === 1")
    run = {"longest": 90, "week": 90, "sessions": 2, "quality": 15}
    assert page.evaluate("saved[0]") == {"starting_point": {"day": "2027-01-06", "run": run}}


@pytest.mark.parametrize("width", [375, 1280])
def test_who_has_every_answer_starts_at_the_summary_and_changes_a_line(portal, width):
    page = portal(width)
    _mount(page, _known())
    assert _step(page) == "summary"
    text = page.locator("[data-step]").inner_text()
    assert "uit je laatste vier weken" in text and "geschat uit je opnames" in text
    _clean(page, "wizard-known")
    page.locator("[data-change=week]").click()
    page.locator("[data-part=h]").fill("6")
    page.locator("[data-part=m]").fill("0")
    page.keyboard.press("Tab")
    assert "Jouw antwoord telt" in page.locator("[data-diff]").inner_text()
    _clean(page, "wizard-difference")
    page.locator("button[type=submit]").click()
    assert _step(page) == "summary"
    assert page.evaluate("document.activeElement.dataset.change") == "week"
    assert "Jouw antwoord telt" in page.locator("[data-step]").inner_text()
    # Cancel keeps what was there.
    page.locator("[data-change=week]").click()
    page.locator("[data-part=h]").fill("1")
    page.locator("[data-back]").click()
    assert page.evaluate("kept.given['week.run']") == 360


@pytest.mark.parametrize("width", [375, 1280])
def test_a_triathlon_asks_the_three_sports_in_one_question(portal, width):
    page = portal(width)
    _mount(page, _start("run", "ride", "swim"))
    assert page.locator("[data-time]").count() == 3
    _clean(page, "wizard-triathlon")
    page.locator("button[type=submit]").click()
    _clean(page)
    for _ in range(2):
        page.locator("button[type=submit]").click()
    _clean(page, "wizard-triathlon-threshold")
    # One sport at a time; the names of the sports fit on one screen.
    fields = page.locator("[data-threshold] input")
    assert not [f for f in fields.all() if f.is_visible()]
    folds = page.locator("[data-sport-fold]")
    folds.nth(0).locator("summary").first.press("Enter")
    fields.first.wait_for()
    fields.first.fill("9:99")
    folds.nth(1).locator("summary").first.click()
    fields.first.wait_for(state="hidden")
    # What was typed and not saved opens its sport again.
    page.locator("button[type=submit]").click()
    fields.first.wait_for()
    assert page.evaluate("document.activeElement.id") == fields.first.get_attribute("id")
    _clean(page, "wizard-triathlon-threshold-open")
    fields.first.fill("150" if "lthr" in str(fields.first.get_attribute("id")) else "5:00")
    folds.nth(0).locator("[data-keep]").first.click()
    page.wait_for_function("() => window.thresholds.length === 1")
    said = folds.nth(0).locator("[data-known]").inner_text()
    assert said != folds.nth(1).locator("[data-known]").inner_text()


def test_a_usual_week_changed_on_the_summary_takes_back_what_went_with_nothing(portal):
    page = portal(375)
    nothing = {"week.run": 0, "longest.run": 0, "faster.run": "never"}
    _mount(page, _start("run"), {"given": nothing, "at": "summary", "asking": False})
    page.locator("[data-change=week]").click()
    page.locator("[data-part=h]").fill("1")
    page.locator("button[type=submit]").click()
    assert _step(page) == "summary"
    assert page.evaluate("kept.given") == {"week.run": 60}


def test_a_wrong_answer_is_said_at_its_field_and_nothing_goes_on(portal):
    page = portal(375)
    _mount(page, _start("run"))
    page.locator("[data-part=h]").fill("99")
    page.locator("button[type=submit]").click()
    assert _step(page) == "week"
    field = page.locator("[data-part=h]")
    assert field.get_attribute("aria-invalid") == "true"
    assert page.evaluate("document.activeElement.dataset.part") == "h"
    assert "40" in page.locator("[data-error]").inner_text()
    _clean(page)
    page.locator("[data-dont]").check()
    page.locator("button[type=submit]").click()
    assert _step(page) == "longest"
    assert page.evaluate("kept.given['week.run']") is None


def test_a_double_click_answers_one_question_and_saves_once(portal):
    page = portal(1280)
    _mount(page, _start("run"))
    page.locator("button[type=submit]").dblclick()
    assert _step(page) == "longest"
    _mount(page, _known())
    # The save lasts until every click is made, also on a slow machine.
    page.evaluate("() => { window.held = new Promise((done) => { window.release = done; }); }")
    page.locator("[data-save]").dblclick()
    page.locator("[data-save]").click(force=True)
    page.evaluate("() => window.release()")
    page.wait_for_function("() => window.saved.length > 0")
    page.wait_for_timeout(400)
    assert page.evaluate("saved.length") == 1


def test_a_failed_save_is_said_and_can_be_done_again(portal):
    page = portal(375)
    _mount(page, _known(), fail=True)
    page.locator("[data-save]").click()
    page.locator("[data-error]:not(:empty)").wait_for()
    assert page.evaluate("saved.length") == 0
    page.locator("[data-save]").click()
    page.wait_for_function("() => window.saved.length === 1")


def test_what_was_kept_comes_back_after_a_reload(portal):
    page = portal(375)
    start = _start("run")
    _mount(page, start)

    def again() -> None:
        kept = page.evaluate("kept")
        page.reload()
        page.locator(BUILDER).first.wait_for(timeout=20000)
        _mount(page, start, kept)

    # Typed, and nothing pressed after it.
    page.locator("[data-part=h]").press_sequentially("3")
    page.locator("[data-part=n]").press_sequentially("4")
    again()
    assert _step(page) == "week"
    assert page.locator("[data-part=h]").input_value() == "3"
    page.locator("button[type=submit]").click()
    page.locator("[data-part=m]").press_sequentially("99")
    page.locator("[data-back]").click()
    assert page.locator("[data-part=n]").input_value() == "4"
    page.locator("button[type=submit]").click()
    assert page.locator("[data-part=m]").input_value() == "99"
    page.locator("button[type=submit]").click()
    page.locator("input[value=weekly]").check()
    again()
    assert page.locator("input[value=weekly]").is_checked()
    page.locator("button[type=submit]").click()
    page.locator("[data-result] summary").click()
    page.locator("[data-result] [data-part=s]").press_sequentially("7")
    again()
    assert page.locator("[data-result][open] [data-part=s]").input_value() == "7"
    page.locator("button[type=submit]").click()
    page.locator("[data-chips=days] [data-chip-value='2']").click()
    page.locator("#wizard-hours").press_sequentially("4,")
    again()
    chip = page.locator("[data-chips=days] [data-chip-value='2']")
    assert chip.get_attribute("aria-pressed") == "true"
    assert page.locator("#wizard-hours").input_value() == "4,"


def test_a_result_of_the_test_gives_a_threshold_for_a_ride_and_a_swim(portal):
    page = portal(375)
    start = _start("ride", "swim")
    start["sports"]["ride"]["result"] = {"minutes": 20}
    start["sports"]["swim"]["result"] = {"long_m": 400, "short_m": 200}
    _mount(page, start, {"given": {}, "at": "threshold", "asking": True})
    page.locator("[data-sport-fold=ride] > summary").click()
    ride = page.locator("[data-result=ride]")
    ride.locator("summary").click()
    ride.locator("[data-work]").click()
    assert ride.locator("[data-error]").inner_text()
    ride.locator("[data-part=watts]").fill("265")
    _clean(page, "wizard-result-ride")
    ride.locator("[data-work]").click()
    page.wait_for_function("() => document.activeElement.value === '252'")
    page.locator("[data-threshold='threshold.ride.ftp'] [data-keep]").click()
    page.wait_for_function("() => window.thresholds.length === 1")
    assert page.evaluate("thresholds[0].method") == "estimate"
    page.locator("[data-sport-fold=swim] > summary").click()
    swim = page.locator("[data-result=swim]")
    swim.locator("summary").click()
    for part, value in (("long-m", 7), ("long-s", 30), ("short-m", 3), ("short-s", 30)):
        swim.locator(f"[data-part={part}]").fill(str(value))
    _clean(page, "wizard-result-swim")
    swim.locator("[data-work]").click()
    page.wait_for_function("() => window.results.length === 2")
    assert page.evaluate("results") == [
        {"sport": "ride", "watts": 265},
        {"sport": "swim", "long_s": 450, "short_s": 210},
    ]


def test_a_threshold_is_saved_at_its_own_button_and_an_estimate_says_so(portal):
    page = portal(375)
    _mount(page, _known())
    page.locator("[data-change=threshold]").click()
    box = page.locator("[data-threshold='threshold.run.lthr']")
    box.locator("input").fill("165")
    page.locator("button[type=submit]").click()  # not saved yet: it says so
    assert _step(page) == "threshold" and box.locator("[data-error]").inner_text()
    box.locator("input").press("Enter")
    page.wait_for_function("() => window.thresholds.length === 1")
    page.locator("[data-result] summary").click()
    over = page.locator("[data-result] select")
    assert over.locator("option").all_inner_texts() == [
        *("5 km", "10 km", "15 km", "10 Engelse mijl", "Halve marathon", "Marathon")
    ]
    over.select_option("16093.44")
    page.locator("[data-result] [data-part=m]").fill("42")
    _clean(page, "wizard-result")
    page.locator("[data-work]").click()
    page.wait_for_function("() => window.results.length === 1")
    assert page.evaluate("results[0].metres") == 16093.44
    pace = page.locator("[data-threshold='threshold.run.threshold_pace']")
    page.wait_for_function("() => document.activeElement.value === '4:12'")
    pace.locator("[data-keep]").click()
    page.wait_for_function("() => window.thresholds.length === 2")
    assert [(r["metric"], r["method"]) for r in page.evaluate("thresholds")] == [
        ("lthr", "manual"),
        ("threshold_pace", "estimate"),
    ]
    page.locator("button[type=submit]").click()
    assert "een schatting, niet gemeten" in page.locator("[data-step]").inner_text()
