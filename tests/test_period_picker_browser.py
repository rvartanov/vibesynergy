"""One period picker for every chart page (#296), on a phone (390 px): Training → Form and
Health → Sleep show the same picker with the same choices, it works by keyboard and keeps
focus, a choice survives leaving the page and coming back, and the picker (with its custom
dates open) fits without sideways scrolling. Axe clean. A throwaway portal without data."""

from __future__ import annotations

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

CHOICES = [
    "7 days",
    "This week",
    "2 weeks",
    "Month",
    "3 months",
    "6 months",
    "Year to date",
    "12 months",
    "All time",
    "Year",
    "Custom range",
]
PICKER = "#view [data-period-picker=period]"
PRESET = f"{PICKER} [name=period-preset]"


def _go(page, base: str, route: str, name: str) -> None:
    """Open a page and wait for its own picker. Going from one page to another is only a
    change of the address, so the picker of the page just left is still there, and the same
    selector, until the router replaces it: wait for the page named in `data-page`."""
    page.goto(f"{base}/#/{route}")
    page.locator(
        f"#view[data-page={name}] [data-period-picker=period] [name=period-preset]"
    ).wait_for(timeout=20000)


def _fits(page) -> None:
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, "the page scrolls sideways at 390px"
    right = page.evaluate(
        f"() => Math.max(...[...document.querySelectorAll('{PICKER} *')]"
        ".map((el) => el.getBoundingClientRect().right))"
    )
    assert right <= 390, f"the period picker reaches {right}px"


def _clean(page) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)


def test_one_period_picker_on_a_phone(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-GB")
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        # Training → Form: the shared picker, its labelled choices, its default.
        _go(page, base, "zones/form", "zones")
        view = page.locator("#view")
        assert view.get_by_role("combobox", name="Period", exact=True).count() == 1
        assert page.locator(f"{PRESET} option").all_inner_texts() == CHOICES
        assert page.locator(PRESET).input_value() == "last_3m"
        assert not page.locator("#form-range").count()  # the old range select is gone
        _fits(page)
        _clean(page)

        # By keyboard: 3 months -> 6 months; the page redraws and focus stays on the picker.
        page.locator(PRESET).focus()
        page.keyboard.press("ArrowDown")
        page.wait_for_function("() => location.hash === '#/zones/form?period=last_6m'")
        page.wait_for_function(
            "() => document.activeElement && document.activeElement.name === 'period-preset'"
        )
        assert page.locator(PRESET).input_value() == "last_6m"

        # Health → Recovery & sleep: the same picker with the same choices, without "All time":
        # the page shows a point per day, at most 400.
        _go(page, base, "recovery", "recovery")
        assert page.locator(f"{PRESET} option").all_inner_texts() == [
            name for name in CHOICES if name != "All time"
        ]
        assert page.locator(PRESET).input_value() == "last_1m"  # the page's own default
        # The custom range opens two labelled dates and Apply, still within the phone.
        page.locator(PRESET).select_option("custom")
        page.locator(f"{PICKER} [name=period-start]").wait_for()
        assert view.get_by_label("From", exact=True).count() == 1
        assert view.get_by_label("To", exact=True).count() == 1
        _fits(page)
        _clean(page)
        page.locator(PRESET).select_option("last_12m")
        page.wait_for_function(
            "() => location.hash.startsWith('#/recovery?')"
            " && location.hash.includes('period=last_12m')"
        )

        # Leaving and coming back: each page opens on its own last choice.
        _go(page, base, "zones/form", "zones")
        assert page.locator(PRESET).input_value() == "last_6m"
        _go(page, base, "recovery", "recovery")
        assert page.locator(PRESET).input_value() == "last_12m"
        assert not errors, errors
        browser.close()


@pytest.mark.parametrize(
    "stored", ['{"period":"all"}', '{"start":"2020-01-01","end":"2026-01-01"}'], ids=["all", "own"]
)
def test_a_remembered_period_that_is_too_long_recovers(runtime, stored) -> None:
    """A browser that remembered "All time" (or long dates of its own) for Recovery opens the
    page on its default; own dates over the limit are refused at the picker."""
    chrome = require_browser(axe=False)
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": 375, "height": 844}).new_page()
        page.goto(f"{base}/#/dashboard")
        page.evaluate("v => localStorage.setItem('vibesynergy.period.recovery', v)", stored)
        _go(page, base, "recovery", "recovery")
        assert page.locator(PRESET).input_value() == "last_1m"
        page.locator(PRESET).select_option("custom")
        page.locator(f"{PICKER} [name=period-start]").fill("2020-01-01")
        page.locator(f"{PICKER} [data-apply=period]").click()
        page.get_by_text("Choose at most 400 days.").wait_for()
        assert not page.locator("#view > .notice.error").count()
        browser.close()
