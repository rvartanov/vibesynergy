"""The AI providers and the task rows of Settings → AI coach at phone width (the AI list, #421).

A new install in Dutch at 390 px: the six providers in the list's order; every task has its
own provider, model and thinking level, a provider that is not set up cannot be chosen, the
model is a dropdown of the provider's list with the recommended one preselected and marked
(nothing saved until it is confirmed), the recommendation line follows the model, another
provider refills the dropdown, a saved model that left the list stays with its note, only a
provider without a list gets a text field, and "Recommended model for every task" shows what
changes before it applies it. Axe clean and nothing wider than the screen. A throwaway portal
with made-up keys and model lists put in the store directly: no provider is reached.
"""

import json
import os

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
    "OpenAI-compatibele API",
    "Lokale server",
]
SAVED = "() => document.querySelector('[data-runner-status]').textContent === 'Opgeslagen.'"
NO_OVERFLOW = "document.documentElement.scrollWidth <= window.innerWidth"


def _setup(runtime) -> None:
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.set_api_key(runtime, "sk-made-up-openai-browser-key", provider="openai")
    runner_settings.set_api_key(runtime, "made-up-google-browser-key", provider="google")
    effort = {"kind": "effort", "values": ["low", "medium", "high"], "adaptive": True}

    def model(id_, name, created):
        return {"id": id_, "name": name, "created": created, "reasoning": effort}

    anthropic = [
        model("claude-made-up-opus-2", "Opus 2", "2026-11-03"),
        model("claude-made-up-sonnet-2", "Sonnet 2", "2026-11-02"),
        model("claude-made-up-haiku-2", "Haiku 2", "2026-11-01"),
    ]
    openai = [
        model("gpt-made-up-5", "", "2026-11-02"),
        model("gpt-made-up-5-mini", "", "2026-11-01"),
    ]
    now = utc_now().isoformat()
    runner_settings.store(runtime).set(
        catalog.CACHE_DOC,
        {
            "anthropic": {"models": anthropic, "fetched_at": now, "error": None},
            "openai": {"models": openai, "fetched_at": now, "error": None},
        },
    )
    # A model saved earlier that the provider no longer lists (put in directly: a save
    # checks the list).
    runner_settings.store(runtime).set(
        runner_settings.SETTINGS_DOC,
        {
            "choice_version": runner_settings.CHOICE_VERSION,
            "tasks_version": runner_settings.TASKS_VERSION,
            "tasks": {"evening": {"provider": "anthropic", "model": "claude-made-up-old-1"}},
        },
    )


def _chosen(runtime, task: str) -> tuple[str, str, str]:
    found = runner_settings.load(runtime).tasks[task]
    return found["provider"], found["model"], found["reasoning"]


APPLIED = "() => /Opgeslagen voor/.test(document.querySelector('[data-runner-status]').textContent)"


def _open_group(page, group: str):
    card = page.locator(f"[data-group-card={group}]")
    if card.get_attribute("open") is None:
        card.locator(":scope > summary").click()
    return card


def test_task_rows_at_phone_width(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _setup(runtime)
    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 390, "height": 844}, locale="nl-NL")
            context.add_init_script(axe)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            # Providers are under Settings → AI coach → Limits and provider; the tasks in its Tasks
            # row (the old Tasks address opens it).
            page.goto(base + "/#/coach/settings?open=limits")
            page.locator("details[name=coach-providers]").first.wait_for()
            names = page.locator("details[name=coach-providers] > summary strong").all_inner_texts()
            assert names == NAMES
            # A provider with an address of its own: address and key save together.
            card = page.locator("details[name=coach-providers]:has([name=compatible_url])")
            card.locator("> summary").click()
            card.locator("[name=compatible_url]").fill("http://127.0.0.1:9/v1")
            card.locator("input[type=password]").fill("made-up-gateway-key")
            assert page.evaluate(NO_OVERFLOW)
            assert run_axe(page) == []
            shots = os.environ.get("PART_SHOT")
            if shots:
                card.screenshot(path=f"{shots}/compatible.png")
            card.locator("[data-key-save]").click()
            page.locator("[data-runner-status]", has_text="Opgeslagen.").wait_for()
            assert card.locator("[data-models-refresh]").is_enabled()  # the card stays open
            assert card.get_attribute("open") is not None
            assert runner_settings.load(runtime).compatible_url == "http://127.0.0.1:9/v1"
            assert runner_settings.api_key(runtime, "compatible") == "made-up-gateway-key"
            assert "http://127.0.0.1:9/v1" in card.locator("> summary").inner_text()
            page.goto(base + "/#/coach/tasks")
            page.locator("[data-unchosen]").wait_for()
            page.locator("[data-group-card=daily]").wait_for()
            assert not page.locator("[data-level]").count()
            assert not page.locator("datalist").count()

            # Nothing chosen: the recommended model is preselected and marked, not saved.
            # The helper model of the daily advice is the injury check's.
            assert "Kies een model" in page.locator("[data-group-card=chat] > summary").inner_text()
            daily = _open_group(page, "daily")
            injury = daily.locator('[data-model-slot="daily.helper"]')
            model = injury.locator("select[data-pick=model]")
            assert model.input_value() == "claude-made-up-sonnet-2"
            texts = model.locator("option").all_inner_texts()
            assert texts == ["Opus 2", "Sonnet 2 (aanbevolen)", "Haiku 2"]
            advice = injury.locator("[data-pick=advice]")
            assert "Aanbevolen: Sonnet 2, denkniveau" in advice.inner_text()
            assert "lichter" not in advice.inner_text()
            assert injury.locator("label", has_text="Denkniveau").is_visible()
            assert _chosen(runtime, "injury")[1] == ""
            # Only providers that are set up can be chosen.
            provider = injury.locator("[data-pick=provider]")
            xai = provider.locator("option[value=xai]")
            assert xai.is_disabled() and "niet gekoppeld" in xai.inner_text()
            assert not provider.locator("option[value=openai]").is_disabled()
            assert page.evaluate(NO_OVERFLOW)
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)

            # Confirming saves it; a lighter model saves at once and the line says so.
            injury.locator("[data-pick=use]").click()
            page.wait_for_function(SAVED)
            assert _chosen(runtime, "injury")[:2] == ("anthropic", "claude-made-up-sonnet-2")
            assert "Sonnet 2" in daily.locator("[data-group-line]").inner_text()
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            model.select_option("claude-made-up-haiku-2")
            page.wait_for_function(SAVED)
            assert _chosen(runtime, "injury")[1] == "claude-made-up-haiku-2"
            assert "lichter dan aanbevolen" in advice.inner_text()

            # Another provider refills the dropdown at once, with its own recommendation, and
            # nothing is saved.
            provider.select_option("openai")
            texts = injury.locator("select[data-pick=model] option").all_inner_texts()
            assert texts == ["gpt-made-up-5 (aanbevolen)", "gpt-made-up-5-mini"]
            assert "Aanbevolen: gpt-made-up-5" in advice.inner_text()
            assert _chosen(runtime, "injury")[1] == "claude-made-up-haiku-2"
            # Back to a provider with a suggestion: preselected, still not saved until
            # it is confirmed.
            provider.select_option("anthropic")
            assert model.input_value() == "claude-made-up-sonnet-2"
            assert injury.locator("[data-pick=confirm]").is_visible()
            page.wait_for_timeout(300)
            assert _chosen(runtime, "injury")[1] == "claude-made-up-haiku-2"
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            injury.locator("[data-pick=use]").click()
            page.wait_for_function(SAVED)
            assert _chosen(runtime, "injury")[1] == "claude-made-up-sonnet-2"
            assert injury.locator("[data-pick=confirm]").is_hidden()

            # Refreshing a provider's list is on Settings (with the provider); the Tasks
            # page reads the list it was drawn with.
            assert model.input_value() == "claude-made-up-sonnet-2"

            # One model for when a provider fails: chosen in its own row, and off again.
            card = page.locator("[data-fallback-card]")
            assert "geen gekozen" in card.locator("> summary").inner_text()
            card.locator("> summary").click()
            card.locator("[data-pick=provider]").select_option("openai")
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            card.locator("select[data-pick=model]").select_option("gpt-made-up-5")
            page.wait_for_function(SAVED)
            saved = runner_settings.load(runtime).fallback
            assert (saved["provider"], saved["model"]) == ("openai", "gpt-made-up-5")
            assert "gpt-made-up-5" in card.locator("> summary").inner_text()
            assert page.evaluate(NO_OVERFLOW)
            assert run_axe(page) == []
            card.locator("[data-fallback-off]").click()
            card.get_by_text("geen gekozen").wait_for()
            assert runner_settings.load(runtime).fallback == {}
            _open_group(page, "daily")  # one group is open at a time

            # A saved model that left the list stays chosen, with its note.
            evening = page.locator("[data-task-card=evening]")
            evening.locator(":scope > summary").click()
            if not evening.locator("[data-own-model]").is_checked():
                evening.locator("[data-own-model]").check()
            gone = evening.locator("select[data-pick=model] option:checked")
            assert gone.inner_text() == "claude-made-up-old-1 (niet meer in de lijst)"
            assert "blijft werken" in evening.locator("[data-pick=note]").inner_text()

            # Only a provider without any list gets a text field, with why and a refresh.
            evening.locator("[data-pick=provider]").select_option("google")
            evening.locator("input[data-pick=model]").wait_for()
            # The page fetches a missing list in the background: first "no list yet", then
            # why it could not be fetched.
            page.wait_for_function(
                """() => document.querySelector('[data-task-card=evening] [data-pick=why]')
                  ?.textContent.includes('Typ de naam van het model')"""
            )
            assert evening.locator("[data-pick=refresh]").is_visible()
            evening.locator("[data-pick=provider]").select_option("anthropic")
            assert evening.locator("select[data-pick=model]").count() == 1
            assert page.evaluate(NO_OVERFLOW)

            # Everything back to the recommendation: a preview first, saved only on Apply.
            every = _open_group(page, "all")
            assert daily.get_attribute("open") is None  # one group open at a time
            every.locator("[data-group-advice]").click()
            preview = every.locator("[data-preview]")
            preview.locator("[data-preview-apply]").wait_for()
            assert "Opus 2" in preview.inner_text()
            assert _chosen(runtime, "replan")[1] == ""
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            preview.locator("[data-preview-apply]").click()
            page.wait_for_function(APPLIED)
            assert _chosen(runtime, "replan") == ("anthropic", "claude-made-up-opus-2", "high")
            for task in ("chat", "reply", "chat_summary", "morning", "evening", "checkin"):
                assert _chosen(runtime, task)[1] == "claude-made-up-haiku-2", task
            for task in ("injury", "weekly", "monthly", "race", "test", "insight", "kb"):
                assert _chosen(runtime, task)[1] == "claude-made-up-sonnet-2", task
            for task in ("plan_chat", "replan", "block"):
                assert _chosen(runtime, task)[1] == "claude-made-up-opus-2", task
            chat = page.locator("[data-group-card=chat]")
            assert "Haiku 2 + Opus 2" in chat.locator("[data-group-line]").inner_text()

            # One task gets a model of its own; the group's next model leaves it alone.
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            daily = _open_group(page, "daily")
            evening = page.locator("[data-task-card=evening]")
            if evening.get_attribute("open") is None:
                evening.locator(":scope > summary").click()
            assert not evening.locator("[data-own-model]").is_checked()
            evening.locator("[data-own-model]").check()
            evening.locator("select[data-pick=model]").select_option("claude-made-up-opus-2")
            page.wait_for_function(SAVED)
            assert "1 taak met een eigen model" in daily.locator("[data-group-line]").inner_text()
            assert "eigen model · Opus 2" in evening.locator("[data-task-line]").inner_text()
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            main = daily.locator('[data-model-slot="daily.main"]')
            main.locator("select[data-pick=model]").focus()
            main.locator("select[data-pick=model]").select_option("claude-made-up-sonnet-2")
            page.wait_for_function(SAVED)
            assert _chosen(runtime, "morning")[1] == "claude-made-up-sonnet-2"
            assert _chosen(runtime, "evening")[1] == "claude-made-up-opus-2"
            assert daily.get_attribute("open") is not None
            assert page.evaluate("document.activeElement.id") == "coach-group-daily-main-model"
            assert page.evaluate(NO_OVERFLOW)
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            # Its switch off: the task follows the group again.
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            evening.locator("[data-own-model]").uncheck()
            page.wait_for_function(SAVED)
            assert _chosen(runtime, "evening")[1] == "claude-made-up-sonnet-2"
            assert "eigen model" not in daily.locator("[data-group-line]").inner_text()

            # One group back to the recommendation, and one model for everything.
            daily.locator("[data-group-advice]").click()
            daily.locator("[data-preview-apply]").click()
            page.wait_for_function(APPLIED)
            assert _chosen(runtime, "evening")[1] == "claude-made-up-haiku-2"
            assert _chosen(runtime, "injury")[1] == "claude-made-up-sonnet-2"
            every = _open_group(page, "all")
            every.locator("select[data-pick=model]").select_option("claude-made-up-opus-2")
            every.locator("select[data-pick=reasoning]").select_option("medium")
            assert _chosen(runtime, "evening")[1] == "claude-made-up-haiku-2"  # not saved yet
            every.locator("[data-all-one]").click()
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            every.locator("[data-preview-apply]").click()
            page.wait_for_function(APPLIED)
            for task in runner_settings.RECOMMENDED:
                assert _chosen(runtime, task) == ("anthropic", "claude-made-up-opus-2", "medium")
            assert not page.locator("[data-unchosen]").count()

            # A name typed while another choice is still being saved stays, and so does the focus.
            chat = _open_group(page, "chat")
            helper = chat.locator('[data-model-slot="chat.helper"]')
            helper.locator("[data-pick=provider]").select_option("google")
            typed = helper.locator("input[data-pick=model]")
            typed.wait_for()
            waiting = []
            page.route("**/api/coach-runner/settings*", lambda route: waiting.append(route))
            page.evaluate("document.querySelector('[data-runner-status]').textContent = ''")
            main = chat.locator('[data-model-slot="chat.main"]')
            main.locator("select[data-pick=model]").select_option("claude-made-up-sonnet-2")
            typed.press_sequentially("gemini-half")
            assert waiting
            waiting[0].continue_()
            page.wait_for_function(SAVED)
            assert typed.input_value() == "gemini-half"
            assert page.evaluate("document.activeElement.id") == "coach-group-chat-helper-model"
            page.unroute("**/api/coach-runner/settings*")
            assert _chosen(runtime, "chat")[1] == "claude-made-up-sonnet-2"
            assert KEY not in page.content()
            assert page.evaluate(NO_OVERFLOW)
            assert not errors
            browser.close()


def test_a_gateway_model_is_offered_once(runtime):
    """A gateway that also lists its models per thinking level: the plain name is offered; a
    name with a level that was chosen stays, says so, and shows no second level."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    plain = "sub-x/claude-opus-9-test"
    names = [plain, f"{plain}/low", f"{plain}/medium", f"{plain}/high"]
    runner_settings.save(runtime, {"compatible_url": "http://127.0.0.1:9/v1"})
    rows = [{"id": x, "name": "", "created": "", "reasoning": {}} for x in names]
    now = utc_now().isoformat()
    runner_settings.store(runtime).set(
        catalog.CACHE_DOC, {"compatible": {"models": rows, "fetched_at": now, "error": None}}
    )
    chosen = {"provider": "compatible", "model": f"{plain}/medium", "reasoning": ""}
    tasks = {t: dict(chosen) for t in ("chat", "reply", "chat_summary")}
    runner_settings.save(runtime, {"tasks": tasks})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(
            viewport={"width": 390, "height": 844}, locale="nl-NL"
        ).new_page()
        page.goto(base + "/#/coach/tasks")
        page.locator("[data-group-card=chat]").wait_for()
        main = _open_group(page, "chat").locator('[data-model-slot="chat.main"]')
        model = main.locator("select[data-pick=model]")
        assert model.input_value() == f"{plain}/medium"
        options = model.locator("option").evaluate_all("els => els.map((el) => el.value)")
        assert options == [plain, f"{plain}/medium"]
        note = main.locator("[data-pick=note]")
        assert note.inner_text() == "Het denkniveau hoort bij deze naam: Middel."
        level = main.locator("select[data-pick=reasoning]")
        assert not level.is_visible()
        assert page.evaluate(NO_OVERFLOW)
        model.select_option(plain)
        page.wait_for_function(SAVED)
        assert _chosen(runtime, "chat")[1] == plain
        level.wait_for()
        browser.close()
