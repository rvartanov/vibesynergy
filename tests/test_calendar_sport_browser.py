"""The sport of a calendar item (#424 sport addendum) in the item sheet: the Sport row is a
real radio group with a "suggested" tag and "More…"; a kind without a sport hides it and
drops it on save; changing the sport with a workout linked asks first, with Undo; a run race
has the KB's distance chips; a multisport race has a format, a standard distance and legs
that can be reordered; the calendar shows the sport icon. Axe clean, no sideways scroll at
375 and 320 px. A throwaway portal with synthetic data."""

import os
from datetime import timedelta

import pytest
from browser_helpers import portal_server, require_browser
from test_calendar_item_sheet_browser import SHEET, _add, _clean, _open, _rows, _saved
from test_replan_task import _season, _today

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

SHOTS = os.environ.get("VS_SHOTS")  # a folder outside the repo, to keep screenshots


def _shot(page, name: str) -> None:
    """The screen, and the whole sheet when one is open (kept outside the repo)."""
    if not SHOTS:
        return
    page.screenshot(path=f"{SHOTS}/{name}.png")
    if page.locator(SHEET).count():
        page.evaluate(
            "s => { const d = document.querySelector(s); d.dataset.h = d.style.height;"
            " d.style.height = 'auto'; d.style.maxHeight = 'none'; }",
            SHEET,
        )
        page.locator(SHEET).screenshot(path=f"{SHOTS}/{name}-sheet.png")
        page.evaluate(
            "s => { const d = document.querySelector(s); d.style.height = d.dataset.h;"
            " d.style.maxHeight = ''; }",
            SHEET,
        )


def _sheet_for(page, base, day):
    page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
    page.locator("[data-item-fab]").click()
    sheet = page.locator(SHEET)
    sheet.wait_for()
    return sheet


def test_sport_row_kind_switch_and_icon(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    day = _today(runtime) + timedelta(days=2)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        sheet = _sheet_for(page, base, day)
        group = sheet.get_by_role("radiogroup", name="Sport")
        radios = group.get_by_role("radio")
        assert radios.count() >= 6
        run = group.get_by_role("radio", name="Hardlopen")
        assert run.get_attribute("aria-checked") == "true"
        assert "voorgesteld" in run.inner_text()
        for i in range(radios.count()):
            box = radios.nth(i).bounding_box()
            assert box and box["height"] >= 44 and box["width"] >= 44
        # Arrow keys move the choice inside the group.
        run.focus()
        page.keyboard.press("ArrowRight")
        trail = group.get_by_role("radio", name="Trail")
        assert trail.get_attribute("aria-checked") == "true"
        assert page.evaluate("document.activeElement.dataset.radio") == "trail"
        assert "voorgesteld" not in trail.inner_text()
        # "More…" opens the full list; a sport from it becomes the seventh chip.
        sheet.get_by_role("button", name="Meer…").click()
        sheet.locator("[data-sport-pick=rowing]").click()
        assert group.get_by_role("radio", name="Roeien").get_attribute("aria-checked") == "true"
        _clean(page)
        _shot(page, "phone-training-sport")
        # A kind without a sport hides the block and says so; back again, it is still there.
        sheet.locator("input[name=name]").fill("Roeien met de club")
        sheet.locator("select[name=kind]").select_option("unavailable")
        assert sheet.locator("[data-sport-block]").is_hidden()
        assert "verborgen" in sheet.locator("[data-kind-said]").inner_text()
        sheet.locator("select[name=kind]").select_option("group_training")
        assert group.get_by_role("radio", name="Roeien").get_attribute("aria-checked") == "true"
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Roeien met de club")
        (made,) = [r for r in _rows(runtime).values() if r["name"] == "Roeien met de club"]
        assert made["sport"] == "rowing" and made["kind"] == "group_training"
        # The calendar shows the sport icon before the title, with its name for a reader.
        # The week view (#424 phase c): the day's row holds the item with its sport icon.
        row = page.locator(f".wv-day[data-day='{day.isoformat()}']")
        icon = row.locator(".wv-item [data-sport-icon=rowing]")
        icon.first.wait_for(state="attached")
        assert "Roeien" in (icon.first.locator(".visually-hidden").text_content() or "")
        row.scroll_into_view_if_needed()
        _shot(page, "phone-week-icons")
        # A note saved from a sport kind drops the sport.
        sheet = _sheet_for(page, base, day)
        assert sheet.get_by_role("radio", name="Roeien").get_attribute("aria-checked") == "true"
        sheet.locator("input[name=name]").fill("Fysio")
        sheet.locator("select[name=kind]").select_option("other")
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Fysio")
        (note,) = [r for r in _rows(runtime).values() if r["name"] == "Fysio"]
        assert note["sport"] is None
        page.set_viewport_size({"width": 320, "height": 700})
        sheet = _sheet_for(page, base, day)
        _clean(page, 320)
        assert not errors, errors
        browser.close()


def test_sport_change_with_a_workout_asks_first(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    day = _today(runtime) + timedelta(days=3)
    ident = _add(
        runtime,
        kind="workout",
        name="Duurloop",
        date=day.isoformat(),
        start_time="07:00",
        session={"sport": "run", "duration_min": 60},
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/schedule?view=week&date={day.isoformat()}")
        # The week grid opens today only; the day may share its week, so open it first.
        details = page.locator(f"[data-day='{day.isoformat()}'] details")
        details.wait_for()
        if details.get_attribute("open") is None:
            details.locator("summary").click()
        page.locator(f"[data-item-open='{ident}']").first.click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        group = sheet.get_by_role("radiogroup", name="Sport")
        group.get_by_role("radio", name="Fietsen").click()
        ask = sheet.locator("[data-sport-ask]")
        assert ask.is_visible()
        # Nothing changes before the answer; the first choice is the safe one.
        assert group.get_by_role("radio", name="Hardlopen").get_attribute("aria-checked") == "true"
        assert "Niets wijzigen" in ask.get_by_role("button").first.inner_text()
        _clean(page)
        _shot(page, "phone-sport-change-sheet")
        ask.get_by_role("button", name="Niets wijzigen, houd Hardlopen").click()
        assert ask.is_hidden()
        assert group.get_by_role("radio", name="Hardlopen").get_attribute("aria-checked") == "true"
        # Unlink: the sport changes, with Undo; Undo puts both back.
        group.get_by_role("radio", name="Fietsen").click()
        ask.get_by_role("button", name="Ontkoppel de workout en kies Fietsen").click()
        assert group.get_by_role("radio", name="Fietsen").get_attribute("aria-checked") == "true"
        sheet.locator("[data-sport-undo]").click()
        assert group.get_by_role("radio", name="Hardlopen").get_attribute("aria-checked") == "true"
        assert "Hardlopen" in sheet.locator("[data-workout-shown]").inner_text()
        group.get_by_role("radio", name="Fietsen").click()
        ask.get_by_role("button", name="Ontkoppel de workout en kies Fietsen").click()
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Duurloop")
        row = _rows(runtime)[ident]
        assert row["sport"] == "ride" and row["session"] is None
        assert not errors, errors
        browser.close()


def test_run_and_multisport_races(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    later = (_today(runtime) + timedelta(days=30)).isoformat()
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser, page, errors = _open(playwright, chrome, base)
        page.goto(f"{base}/#/planning/events")
        page.get_by_role("button", name="+ Wedstrijd").click()
        sheet = page.locator(SHEET)
        sheet.wait_for()
        # A run race: the KB's chips; no strength for a race.
        assert not sheet.get_by_role("radio", name="Kracht").count()
        sheet.locator("input[name=name]").fill("Voorbeeld Halve")
        sheet.locator("input[name=date]").fill(later)
        sheet.get_by_role("radio", name="21,1 km").click()
        _clean(page)
        _shot(page, "phone-run-race")
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Voorbeeld Halve")
        (half,) = [r for r in _rows(runtime).values() if r["name"] == "Voorbeeld Halve"]
        assert (half["sport"], round(half["distance_m"])) == ("run", 21098)

        # A triathlon: format, Olympic, its legs; then a custom distance per leg.
        page.get_by_role("button", name="+ Wedstrijd").click()
        sheet.wait_for()
        sheet.locator("input[name=name]").fill("Voorbeeld Triathlon")
        sheet.locator("input[name=date]").fill(later)
        sheet.get_by_role("radio", name="Multisport").click()
        sheet.get_by_role("radio", name="Triatlon").click()
        olympic = sheet.get_by_role("radio", name="Olympisch")
        assert olympic.get_attribute("aria-checked") == "true"
        assert sheet.locator(".item-leg").count() == 5

        def distances() -> list[str]:
            return [f.input_value() for f in sheet.locator("[data-leg-distance]").all()]

        # Another standard distance fills in its own legs, there and back.
        assert distances() == ["1500", "40", "10"]
        sheet.locator('[data-group="race_standard"] [data-radio="middle"]').click()
        assert distances() == ["1900", "90", "21,0975"]
        sheet.locator('[data-group="race_standard"] [data-radio="sprint"]').click()
        assert distances() == ["750", "20", "5"]
        olympic.click()
        assert distances() == ["1500", "40", "10"]
        sheet.locator("input[name=goal_time]").fill("2:30:00")
        _clean(page)
        _shot(page, "phone-multisport-race")
        sheet.get_by_role("radio", name="Eigen afstand").click()
        legs = sheet.locator("[data-leg-distance]")
        for i, value in enumerate(["1000", "30", "8"]):
            legs.nth(i).fill(value)
            legs.nth(i).dispatch_event("change")
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Voorbeeld Triathlon")
        (tri,) = [r for r in _rows(runtime).values() if r["name"] == "Voorbeeld Triathlon"]
        assert (tri["sport"], tri["format"]) == ("multisport", "triathlon")
        assert [leg["distance_m"] for leg in tri["legs"]] == [1000, None, 30000, None, 8000]
        assert tri["distance_m"] == 39000

        # Other: own legs, moved with the buttons and with Alt+↓.
        page.get_by_role("button", name="+ Wedstrijd").click()
        sheet.wait_for()
        sheet.locator("input[name=name]").fill("Voorbeeld Teamwedstrijd")
        sheet.locator("input[name=date]").fill(later)
        sheet.get_by_role("radio", name="Multisport").click()
        sheet.get_by_role("radio", name="Anders").first.click()
        assert "geen standaardafstand" in sheet.inner_text()
        sheet.get_by_role("button", name="+ Onderdeel toevoegen").click()
        sheet.locator("[data-leg-new=rowing]").click()
        names = lambda: [n.strip() for n in sheet.locator(".item-leg-name").all_inner_texts()]  # noqa: E731
        assert names() == ["1. Lopen", "2. Fietsen", "3. Roeien"]
        sheet.get_by_role("button", name="Roeien omhoog").click()
        assert names() == ["1. Lopen", "2. Roeien", "3. Fietsen"]
        sheet.locator("[data-leg='0']").focus()
        page.keyboard.press("Alt+ArrowDown")
        assert names() == ["1. Roeien", "2. Lopen", "3. Fietsen"]
        sheet.get_by_role("button", name="Fietsen verwijderen").click()
        assert names() == ["1. Roeien", "2. Lopen"]
        assert not sheet.get_by_role("button", name="Lopen verwijderen").count()  # two at least
        sheet.locator("[data-kind-said] [data-leg-undo]").click()
        assert names() == ["1. Roeien", "2. Lopen", "3. Fietsen"]
        _clean(page)
        sheet.get_by_role("button", name="Opslaan", exact=True).click()
        _saved(page, "Opgeslagen: Voorbeeld Teamwedstrijd")
        (team,) = [r for r in _rows(runtime).values() if r["name"] == "Voorbeeld Teamwedstrijd"]
        assert team["format"] == "other"
        assert [leg["sport"] for leg in team["legs"]] == ["rowing", "run", "ride"]

        # The same race on a wide screen: the side panel has the same fields.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.locator(".race-card", has_text="Voorbeeld Triathlon").click()
        sheet.wait_for()
        assert sheet.get_by_role("radio", name="Eigen afstand").get_attribute("aria-checked") == (
            "true"
        )
        _clean(page, 1280)
        _shot(page, "desktop-multisport-race")
        assert not errors, errors
        browser.close()
