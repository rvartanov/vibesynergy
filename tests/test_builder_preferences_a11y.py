"""The one plan form in groups, with its day preferences (#270, #335, #334, #339, #433), by
keyboard.

The form is nine closed rows with a one-line summary (the first open): Doel, Sporten, Dagen en
tijd, Methode, Testweken en startpunt, Ritme en afbouw, Voorkeuren,
Wat je kunt gebruiken, Andere wedstrijden. They are one accordion (#334): opening one closes
the others, a group opened by hand scrolls into view, and a closed one keeps its summary.
Voorkeuren holds
only the long-session days of the plan's sport (#335, #339); choices stored from before are
named once ("Niet meer gebruikt"). Weekday choices are toggle chips (Ma … Zo and Geen
voorkeur) with aria-pressed; a preference row and its group summarise the choice ("Lange
duurloop: za of zo"). Axe clean at desktop and phone width. (The contradiction warning for
a preferred day that is a rest day, and Save with its preview, belonged to the former
settings form.) A throwaway portal with synthetic data."""

import json

import pytest
from browser_helpers import (
    axe_script,
    portal_server,
    require_browser,
    run_axe,
    tab_until,
)
from test_replan_task import _season

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

TITLES = [
    "Doel",
    "Sporten",
    "Dagen en tijd",
    "Methode",
    "Testweken en startpunt",
    "Ritme en afbouw",
    "Voorkeuren",
    "Wat je kunt gebruiken",
    "Andere wedstrijden",
]
GROUPS = "[data-plan-request] details.fn-group"


def _on_summary(page, selector: str, steps: int = 200) -> None:
    """Tab to the summary row of ``selector`` (a details element) and open it with Enter."""
    assert tab_until(
        page,
        "sel => document.activeElement?.tagName === 'SUMMARY'"
        " && document.activeElement.parentElement.matches(sel)",
        selector,
        steps=steps,
    ), f"{selector} is not reached by Tab"
    page.keyboard.press("Enter")
    page.wait_for_function("sel => document.querySelector(sel).open", arg=selector)


def _press_chip(page, group: str, value: str, steps: int = 20) -> None:
    """Tab to a chip of ``group`` and press it with the space bar."""
    found = (
        "([g, v]) => document.activeElement?.closest(`[data-chips='${g}']`) !== null"
        " && (v === 'none' ? document.activeElement.hasAttribute('data-chip-none')"
        " : document.activeElement.dataset.chipValue === v)"
    )
    assert tab_until(page, found, [group, value], steps=steps), f"{group} {value} not reached"
    page.keyboard.press("Space")


def _pressed(page, group: str) -> list[str]:
    return page.evaluate(
        "g => [...document.querySelectorAll(`[data-chips='${g}'] [aria-pressed='true']`)]"
        ".map(b => b.dataset.chipValue ?? 'none')",
        group,
    )


def _open_groups(page) -> list[str]:
    return page.evaluate(
        "() => [...document.querySelectorAll('[data-plan-request] details.fn-group[open]')]"
        ".map(d => d.dataset.fnGroup || d.dataset.planDetail)"
    )


def test_groups_and_preference_chips_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    data_dir = runtime.settings.data_dir
    builder = prefs.load(data_dir)["plan_builder"]
    # Choices stored before #335 (made up): kept, ignored, named once.
    builder["preferences"] = {"easy_days": [4], "key_time": ["morning"]}
    prefs.save(data_dir, {"plan_builder": builder, "language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-plan-details]").wait_for(timeout=20000)

        # Eight groups, each a row with its summary; only the first is open.
        groups = page.locator(GROUPS)
        own = groups.locator(":scope > summary > span:first-child")
        titles = [x.strip() for x in own.all_inner_texts()]
        assert titles == TITLES, titles
        assert _open_groups(page) == ["goal"]
        for line in groups.locator(":scope > summary [data-summary]").all_inner_texts():
            assert line.strip(), "a group without a summary"
        assert page.locator("[data-detail-summary='prefs']").inner_text() == "Geen voorkeuren"

        # Voorkeuren by keyboard: opening it closes Doel (one group at a time).
        _on_summary(page, "[data-plan-detail='prefs']")
        assert _open_groups(page) == ["prefs"]
        # A running plan: only the long run; no time of day, key, easy, brick or test rows.
        keys = [r.get_attribute("data-pref-row") for r in page.locator("[data-pref-row]").all()]
        assert keys == ["long_run_days"], keys
        assert not page.locator("[data-chips$='_time']").count()
        # The choices of before are named once, with what happens to them.
        unused = page.locator("[data-pref-unused]").inner_text()
        assert "Niet meer gebruikt" in unused, unused
        assert "Dagen die rustig blijven" in unused and "Dagdeel" in unused, unused

        # Long run: Saturday or Sunday; "Geen voorkeur" clears them, then pick them again.
        _on_summary(page, "[data-pref-row='long_run_days']", steps=20)
        _press_chip(page, "pref-long_run_days", "5")
        assert page.evaluate("document.activeElement.getAttribute('aria-pressed')") == "true"
        _press_chip(page, "pref-long_run_days", "6")
        assert _pressed(page, "pref-long_run_days") == ["5", "6"]
        summary = page.locator("[data-pref-summary='long_run_days']")
        assert summary.inner_text() == "za of zo"
        _press_chip(page, "pref-long_run_days", "none")
        assert _pressed(page, "pref-long_run_days") == ["none"]
        assert summary.inner_text() == "geen voorkeur"
        page.locator("[data-pref-row='long_run_days'] summary").focus()
        _press_chip(page, "pref-long_run_days", "5")
        _press_chip(page, "pref-long_run_days", "6")

        # Another group: Voorkeuren closes and keeps its live summary.
        _on_summary(page, "[data-plan-detail='rhythm']", steps=60)
        assert _open_groups(page) == ["rhythm"]
        line = page.locator("[data-detail-summary='prefs']").inner_text()
        assert "Lange duurloop: za of zo" in line, line

        # On a phone: opening Voorkeuren below the open group closes that one, and
        # Voorkeuren comes into view at the top instead of off screen.
        page.set_viewport_size({"width": 390, "height": 800})
        page.locator("[data-plan-detail='prefs'] > summary").click()
        page.wait_for_function("() => document.querySelector(\"[data-plan-detail='prefs']\").open")
        assert _open_groups(page) == ["prefs"]
        page.wait_for_function(
            "() => { const b = document.querySelector(\"[data-plan-detail='prefs'] > summary\")"
            ".getBoundingClientRect(); return b.top >= 0 && b.bottom <= window.innerHeight; }",
            timeout=5000,
        )
        # The preference rows are their own group: closing and opening one leaves the
        # group open.
        row = page.locator("[data-pref-row='long_run_days']")
        if row.evaluate("d => d.open"):
            row.locator(":scope > summary").focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => !document.querySelector('[data-pref-row]').open")
        _on_summary(page, "[data-pref-row='long_run_days']", steps=40)
        assert _open_groups(page) == ["prefs"]

        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 800})
            page.evaluate("window.scrollTo(0, 0)")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        assert not errors, errors
        context.close()
        browser.close()
