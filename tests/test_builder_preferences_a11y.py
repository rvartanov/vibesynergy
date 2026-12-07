"""The plan builder in sections, with its day preferences (#270, #335, #334, #339), by keyboard.

The builder is six closed rows with a one-line summary (the first open): Doel en sport,
Methode, Uren en trainingsdagen, Vaste momenten, Voorkeuren, Wedstrijden.
They are one accordion (#334): opening one closes the others, a section opened by hand
scrolls into view, and a closed one keeps its live summary. Voorkeuren holds only the swim
days and the long-session days (#335, #339); choices stored from before
are named once ("Niet meer gebruikt") and the next save leaves them out. Weekday choices are
toggle chips (Ma … Zo and Geen voorkeur) with aria-pressed; a preference row and its section
summarise the choice ("Lange duurloop: za of zo"); Save stays in reach. The preview names
where the preferences landed. Axe clean at desktop and phone width. A throwaway portal with
synthetic data."""

import json

import pytest
from browser_helpers import (
    axe_script,
    open_section,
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
    "Doel en sport",
    "Methode",
    "Uren en trainingsdagen",
    "Vaste momenten",
    "Voorkeuren",
    "Wedstrijden",
]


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


def _open_sections(page) -> list[str]:
    return page.evaluate(
        "() => [...document.querySelectorAll('details.builder-section[open]')]"
        ".map(d => d.dataset.section)"
    )


def test_sections_and_preference_chips_by_keyboard(runtime):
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
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()

        # Six sections, each a row with its summary; only the first is open.
        sections = page.locator("details.builder-section")
        titles = [t.strip() for t in sections.locator(".builder-section-title").all_inner_texts()]
        assert titles == TITLES, titles
        assert _open_sections(page) == ["goal"]
        assert sections.first.get_attribute("name") == "builder-sections"
        for line in sections.locator("[data-section-summary]").all_inner_texts():
            assert line.strip(), "a section without a summary"
        assert page.locator("[data-section-summary='prefs']").inner_text() == "Geen voorkeuren"

        # Voorkeuren by keyboard: opening it closes Doel en sport (one section at a time).
        _on_summary(page, "[data-section='prefs']")
        assert _open_sections(page) == ["prefs"]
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
        assert "Nog niet opgeslagen" in page.locator("[data-builder-status]").inner_text()

        # Uren en trainingsdagen: Voorkeuren closes and keeps its live summary. Saturday off
        # as a training day (a rest day, #339) contradicts the long run (#290 F19), warned
        # in Voorkeuren; gone once undone.
        open_section(page, "hours")
        assert _open_sections(page) == ["hours"]
        line = page.locator("[data-section-summary='prefs']").inner_text()
        assert "Lange duurloop: za of zo" in line, line
        _press_chip(page, "training_days", "5", steps=120)
        warning = page.locator("[data-pref-conflict-list]")
        page.wait_for_function("() => document.querySelector('[data-pref-conflict-list]')")
        assert "rustdag (za)" in warning.text_content(), warning.text_content()
        page.keyboard.press("Space")
        page.wait_for_function("() => !document.querySelector('[data-pref-conflict-list]')")

        # On a phone: opening Voorkeuren below the long Uren en trainingsdagen closes that one, and
        # Voorkeuren comes into view at the top instead of off screen.
        page.set_viewport_size({"width": 390, "height": 800})
        page.locator("[data-section='prefs'] > summary").click()
        page.wait_for_function("() => document.querySelector(\"[data-section='prefs']\").open")
        assert _open_sections(page) == ["prefs"]
        page.wait_for_function(
            "() => { const b = document.querySelector(\"[data-section='prefs'] > summary\")"
            ".getBoundingClientRect(); return b.top >= 0 && b.bottom <= window.innerHeight; }",
            timeout=5000,
        )
        # The preference rows are their own group: closing and opening one leaves the
        # section open.
        row = page.locator("[data-pref-row='long_run_days']")
        if row.evaluate("d => d.open"):
            row.locator(":scope > summary").focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => !document.querySelector('[data-pref-row]').open")
        _on_summary(page, "[data-pref-row='long_run_days']", steps=40)
        assert _open_sections(page) == ["prefs"]

        # Save stays in reach while a long section is open, also on a phone.
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 800})
            page.locator("[data-pref-row='long_run_days'] summary").scroll_into_view_if_needed()
            box = page.locator("[data-builder-save]").bounding_box()
            assert box and box["y"] + box["height"] <= 800, (width, box)
            page.evaluate("window.scrollTo(0, 0)")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        page.set_viewport_size({"width": 1280, "height": 900})

        # Save → the preview says where the preferences landed and that this save removes
        # the choices no longer used; nothing is stored yet.
        page.locator("[data-pref-row='long_run_days'] summary").focus()
        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-builder-save')", steps=200
        ), "Save is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.id === 'plan-preview-title'", timeout=30000
        )
        text = page.locator("dialog.plan-preview-dialog").inner_text()
        assert "Je voorkeuren in het schema" in text, text
        assert "lange duurloop op za of zo" in text, text
        assert "Niet meer gebruikt in de schemabouwer, deze wijziging haalt ze weg" in text, text
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        page.keyboard.press("Escape")
        page.wait_for_function(
            "() => !document.querySelector('dialog.plan-preview-dialog')?.open", timeout=10000
        )
        stored = prefs.load(data_dir)["plan_builder"]["preferences"]
        assert stored == {"easy_days": [4], "key_time": ["morning"]}
        assert not errors, errors
        context.close()
        browser.close()
