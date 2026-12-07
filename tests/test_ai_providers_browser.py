"""The AI providers and model levels of Settings → AI coach at phone width (the AI list).

A new install in Dutch at 390 px: the six providers in the list's order, a model level that
still needs a model with the provider's suggestion, "Denkniveau" for the thinking level; axe
clean and nothing wider than the screen. A throwaway portal with a made-up key and a model
list put in the store directly: no provider is reached.
"""

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.coach_runner import catalog
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app

pytestmark = [pytest.mark.integration, pytest.mark.fresh_install]

KEY = "sk-ant-made-up-browser-key-never-shown"
NAMES = [
    "Anthropic (Claude)",
    "OpenAI",
    "Google (Gemini)",
    "xAI (Grok)",
    "OpenRouter",
    "Lokale server",
]


def test_providers_and_choose_a_model_at_phone_width(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    runner_settings.set_api_key(runtime, KEY)
    effort = {"kind": "effort", "values": ["low", "medium", "high"], "adaptive": True}
    models = [
        {
            "id": "claude-made-up-big-2",
            "name": "Big 2",
            "created": "2026-11-01",
            "reasoning": effort,
        },
        {
            "id": "claude-made-up-haiku-2",
            "name": "Small 2",
            "created": "2026-10-01",
            "reasoning": effort,
        },
    ]
    runner_settings.store(runtime).set(
        catalog.CACHE_DOC,
        {"anthropic": {"models": models, "fetched_at": utc_now().isoformat(), "error": None}},
    )
    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 390, "height": 844}, locale="nl-NL")
            context.add_init_script(axe)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(base + "/#/coach/settings")
            page.locator("[data-unchosen]").wait_for()
            names = page.locator("details[name=coach-providers] > summary strong").all_inner_texts()
            assert names == NAMES
            medium = page.locator("details[data-level=medium]")
            assert "Kies een model" in medium.locator("summary").inner_text()
            medium.locator("summary").click()
            use = medium.locator("[data-level-use=medium]")
            assert use.is_visible() and "claude-made-up-big-2" in use.inner_text()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            # Choosing the suggestion saves it at once; the level then runs on it.
            use.click()
            page.locator("[data-runner-status]").get_by_text("Opgeslagen.", exact=True).wait_for()
            chosen = runner_settings.level_choice(runner_settings.load(runtime), "medium")
            assert (chosen["provider"], chosen["model"]) == ("anthropic", "claude-made-up-big-2")
            assert medium.locator("label", has_text="Denkniveau").is_visible()
            assert not page.get_by_text("Nadenken").count()
            assert KEY not in page.content()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            assert not errors
            browser.close()
