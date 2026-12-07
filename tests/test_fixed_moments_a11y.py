"""Fixed moments in the plan builder (#249), by keyboard only: every kind is added and
chosen with the keyboard, its defaults follow the kind, every other week asks for its start
date, and a moment is removed again; Save opens the preview, which lists the moment. The
moments are an accordion: each is one closed row with a summary ("Do · avond — Training
geven 60' · ..."), a new one opens with focus in its first field, and only one is open at a
time. Axe clean with moments in the form and in the preview, at desktop and phone width. A throwaway
portal with synthetic data."""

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
from vibesynergy.query import plan_builder

pytestmark = pytest.mark.integration

FOCUS_KIND = (
    "() => document.activeElement?.name === 'fixed_kind'"
    " && document.activeElement.closest('[data-fixed]')"
)


def _choose(page, kind: str) -> None:
    """Arrow through the focused kind list until ``kind`` is chosen (each change redraws
    the form and puts focus back on the same list)."""
    for _ in range(40):
        page.wait_for_function(FOCUS_KIND, timeout=5000)
        if page.evaluate("document.activeElement.value") == kind:
            return
        page.keyboard.press("ArrowDown")
    raise AssertionError(f"{kind} is not reached with the arrow keys")


def test_every_kind_by_keyboard(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _season(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    defaults = plan_builder.FIXED_KINDS
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/planning/builder/settings")
        page.locator("[data-builder]").wait_for()
        # The builder's sections are closed rows (#270): Vaste momenten opens by keyboard.
        open_section(page, "fixed")

        for kind in defaults:
            assert tab_until(
                page, "() => document.activeElement?.hasAttribute('data-fixed-add')", steps=200
            ), "Add a fixed moment is not reached by Tab"
            page.keyboard.press("Enter")
            page.wait_for_function(FOCUS_KIND, timeout=5000)
            _choose(page, kind)
            row = page.locator("[data-fixed]").last
            load = row.locator("[name=fixed_load]").input_value()
            assert load == defaults[kind]["load"], (kind, load)
            counts = row.locator("[name=fixed_counts]").is_checked()
            assert counts == defaults[kind]["counts"], kind
            assert tab_until(
                page,
                "() => document.activeElement?.hasAttribute('data-fixed-remove')",
                steps=20,
            ), "Remove is not reached by Tab"
            page.keyboard.press("Enter")
            page.wait_for_function(
                "() => document.activeElement?.hasAttribute('data-fixed-add')", timeout=5000
            )
            assert not page.locator("[data-fixed]").count()

        # Two moments to keep: giving a training on Thursday, pilates every other week.
        for kind in ("coaching", "pilates"):
            assert tab_until(
                page, "() => document.activeElement?.hasAttribute('data-fixed-add')", steps=200
            )
            page.keyboard.press("Enter")
            _choose(page, kind)
        # The accordion: the new moment is the open one; the first is a closed summary row.
        first, second = page.locator("[data-fixed]").all()
        assert page.locator("details[data-fixed][open]").count() == 1
        assert second.evaluate("d => d.open") and not first.evaluate("d => d.open")
        summary = first.locator("[data-fixed-summary]")
        assert summary.inner_text().startswith("Di · avond — "), summary.inner_text()
        assert "elke week" in summary.inner_text()
        # Open the first by keyboard: the second closes.
        first.locator("summary").focus()
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector(\"[data-fixed='0']\").open"
            " && !document.querySelector(\"[data-fixed='1']\").open"
        )
        first.locator("[name=fixed_day]").focus()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("ArrowDown")  # Tuesday → Thursday
        page.wait_for_function(
            "() => document.querySelector(\"[data-fixed='0'] [data-fixed-summary]\")"
            ".textContent.startsWith('Do ')"
        )
        assert page.locator("details[data-fixed][open]").count() == 1
        second.locator("summary").focus()
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.querySelector(\"[data-fixed='1']\").open")
        assert not first.evaluate("d => d.open")
        second.locator("[name=fixed_frequency]").focus()
        page.keyboard.press("ArrowDown")  # every week → every other week
        page.wait_for_function(
            "() => document.activeElement?.name === 'fixed_frequency'", timeout=5000
        )
        start = page.locator("[data-fixed='1'] [name=fixed_start]")
        start.wait_for()
        start.focus()
        page.keyboard.type("16112026")
        assert "om de week" in page.locator("[data-fixed='1'] [data-fixed-summary]").inner_text()
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert wide <= 1, f"the page scrolls sideways at {width}px"
        page.set_viewport_size({"width": 1280, "height": 900})

        assert tab_until(
            page, "() => document.activeElement?.hasAttribute('data-builder-save')", steps=80
        ), "Save is not reached by Tab"
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.activeElement?.id === 'plan-preview-title'", timeout=30000
        )
        dialog = page.locator("dialog.plan-preview-dialog")
        text = dialog.inner_text()
        assert "Training geven" in text, text
        violations = run_axe(page)
        assert not violations, json.dumps(violations, indent=2)
        page.keyboard.press("Escape")
        page.wait_for_function(
            "() => !document.querySelector('dialog.plan-preview-dialog')?.open", timeout=10000
        )
        assert "fixed" not in (prefs.load(runtime.settings.data_dir).get("plan_builder") or {})
        assert not errors, errors
        context.close()
        browser.close()
