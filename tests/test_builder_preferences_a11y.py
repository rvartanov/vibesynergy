"""The plan builder in sections, with day and time preferences (#270), by keyboard only.

The builder is seven closed rows with a one-line summary (the first open): Doel en sport,
Methode, Uren en ritme, Kracht mobiliteit en core, Vaste momenten, Voorkeuren, Wedstrijden.
Weekday choices are toggle chips (Ma … Zo and Geen voorkeur) with aria-pressed; a
preference row and its section summarise the choice ("Lange duurloop: za of zo"); options
show only when they apply (a test day only with test weeks on); Save stays in reach. The
preview names where the preferences landed. Axe clean at desktop and phone width. A
throwaway portal with synthetic data."""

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
    "Uren en ritme",
    "Kracht, mobiliteit en core",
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


def test_sections_and_preference_chips_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder")
        page.locator("[data-builder]").wait_for()

        # Seven sections, each a row with its summary; only the first is open.
        sections = page.locator("details.builder-section")
        titles = [t.strip() for t in sections.locator(".builder-section-title").all_inner_texts()]
        assert titles == TITLES, titles
        assert [s.evaluate("d => d.open") for s in sections.all()] == [True] + [False] * 6
        for line in sections.locator("[data-section-summary]").all_inner_texts():
            assert line.strip(), "a section without a summary"
        assert page.locator("[data-section-summary='prefs']").inner_text() == "Geen voorkeuren"

        # Voorkeuren by keyboard. A running plan: run days, long run and run key sessions,
        # no swim days, brick or test day (tests are off).
        _on_summary(page, "[data-section='prefs']")
        rows = page.locator("[data-pref-row]")
        keys = [r.get_attribute("data-pref-row") for r in rows.all()]
        assert {"run_days", "long_run_days", "key_run_days", "easy_days"} <= set(keys)
        # The general hard days and longest session are gone (#290 F19).
        assert not {"swim_days", "brick_days", "test_days", "open_water_days", "hard_days"} & set(
            keys
        ), keys
        assert not page.locator("[name='pref_longest']").count()

        # Run days: Tuesday and Thursday, then "Geen voorkeur" clears them.
        _on_summary(page, "[data-pref-row='run_days']", steps=10)
        _press_chip(page, "pref-run_days", "1")
        assert page.evaluate("document.activeElement.getAttribute('aria-pressed')") == "true"
        _press_chip(page, "pref-run_days", "3")
        assert _pressed(page, "pref-run_days") == ["1", "3"]
        summary = page.locator("[data-pref-summary='run_days']")
        assert summary.inner_text() == "di of do"
        _press_chip(page, "pref-run_days", "none")
        assert _pressed(page, "pref-run_days") == ["none"]
        assert summary.inner_text() == "geen voorkeur"

        # Long run: Saturday or Sunday.
        _on_summary(page, "[data-pref-row='long_run_days']")
        # One preference row open at a time: opening this one closed the run days.
        assert not page.locator("[data-pref-row='run_days']").evaluate("d => d.open")
        _press_chip(page, "pref-long_run_days", "5")
        _press_chip(page, "pref-long_run_days", "6")
        assert _pressed(page, "pref-long_run_days") == ["5", "6"]
        assert page.locator("[data-pref-summary='long_run_days']").inner_text() == "za of zo"
        line = page.locator("[data-section-summary='prefs']").inner_text()
        assert "Lange duurloop: za of zo" in line, line

        # Day choices that contradict each other are warned before the build (#290 F19): a
        # key run on Friday while Friday stays easy; no warning once Friday is no key day.
        assert not page.locator("[data-pref-conflict-list]").count()
        _on_summary(page, "[data-pref-row='key_run_days']")
        _press_chip(page, "pref-key_run_days", "4")
        _on_summary(page, "[data-pref-row='easy_days']")
        _press_chip(page, "pref-easy_days", "4")
        warning = page.locator("[data-pref-conflict-list]")
        warning.wait_for()
        assert "rustig blijft (vr)" in warning.inner_text(), warning.inner_text()
        _on_summary(page, "[data-pref-row='key_run_days']", steps=400)
        _press_chip(page, "pref-key_run_days", "none")
        page.wait_for_function("() => !document.querySelector('[data-pref-conflict-list]')")

        # Key sessions in the morning (time of day, for days with two sessions).
        _on_summary(page, "[data-pref-row='key_time']", steps=80)
        _press_chip(page, "pref-key_time", "morning")
        assert page.locator("[data-pref-summary='key_time']").inner_text() == "ochtend"
        assert "Nog niet opgeslagen" in page.locator("[data-builder-status]").inner_text()

        # Options only when they apply: test weeks on brings the test day; the sections and
        # row that was open stays open (still only one), and the focus stays on the switch.
        open_section(page, "method")
        assert tab_until(page, "() => document.activeElement?.name === 'tests'", steps=200)
        page.keyboard.press("Space")
        page.wait_for_function("() => document.querySelector(\"[data-pref-row='test_days']\")")
        assert page.evaluate("document.activeElement?.name") == "tests"
        assert page.locator("[data-section='prefs']").evaluate("d => d.open")
        assert page.locator("[data-pref-row='key_time']").evaluate("d => d.open")
        assert page.locator("[data-pref-row][open]").count() == 1
        assert _pressed(page, "pref-long_run_days") == ["5", "6"]

        # Save stays in reach while a long section is open, also on a phone.
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 800})
            page.locator("[data-pref-row='easy_days'] summary").scroll_into_view_if_needed()
            box = page.locator("[data-builder-save]").bounding_box()
            assert box and box["y"] + box["height"] <= 800, (width, box)
            page.evaluate("window.scrollTo(0, 0)")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        page.set_viewport_size({"width": 1280, "height": 900})

        # Save → the preview says where the preferences landed; nothing is stored yet.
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
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        page.keyboard.press("Escape")
        page.wait_for_function(
            "() => !document.querySelector('dialog.plan-preview-dialog')?.open", timeout=10000
        )
        stored = prefs.load(runtime.settings.data_dir).get("plan_builder") or {}
        assert "preferences" not in stored
        assert not errors, errors
        context.close()
        browser.close()
