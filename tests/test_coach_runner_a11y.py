"""Coach via API settings and report replies by keyboard only, axe clean, NL and EN.

A throwaway portal; nothing calls the model or sends mail.
"""

import json
from datetime import UTC, date, datetime

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe, tab_until
from sqlalchemy import delete, insert, select

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner import signin
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_replies, coach_workouts
from vibesynergy.store.schema import coach_reply, coach_run

pytestmark = pytest.mark.integration

KEY = "sk-ant-api03-SYNTHETIC-a11y-key-never-shown"


def test_coach_runner_keyboard_and_axe(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    entry = coach_workouts.coach_write(
        runtime.engine,
        entry_type="morning",
        summary="Alex, houd de duurloop vandaag rustig.",
        details="HRV binnen band.",
        idempotency_key="morning-a11y",
        for_date=date(2026, 11, 1),
        author="client:coach-runner",
    )
    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for language, theme, width in [("en", "light", 1280), ("nl", "dark", 390)]:
                runner_settings.clear_api_key(runtime)
                context = browser.new_context(
                    viewport={"width": width, "height": 900},
                    locale="nl-NL" if language == "nl" else "en-GB",
                    color_scheme=theme,
                )
                context.add_init_script(axe)
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
                saved = "Opgeslagen." if language == "nl" else "Saved."

                # Settings → AI coach → Limits and provider: paste the key, then switch it on, by
                # keyboard only.
                page.goto(base + "/#/coach/settings?open=limits")
                page.locator("#coach-runner-key-anthropic").wait_for()
                assert page.locator("input[name=enabled]").is_disabled()
                assert tab_until(
                    page,
                    "() => document.activeElement?.id === 'coach-runner-key-anthropic'",
                    steps=150,
                )
                page.keyboard.type(KEY)
                page.keyboard.press("Tab")
                assert page.evaluate(
                    "() => document.activeElement?.dataset?.keySave === 'anthropic'"
                )
                page.keyboard.press("Enter")
                page.locator("[data-runner-status]").get_by_text(saved, exact=True).wait_for()
                assert runner_settings.load(runtime).api_key_set
                assert tab_until(
                    page, "() => document.activeElement?.name === 'enabled'", steps=150
                )
                page.keyboard.press("Space")
                page.locator("[data-body=limits] .notice").first.wait_for()
                # The "choose a model" notice is there before the switch saves: wait for it.
                for _ in range(50):
                    if runner_settings.load(runtime).enabled:
                        break
                    page.wait_for_timeout(100)
                assert runner_settings.load(runtime).enabled
                page.evaluate("window.scrollTo(0, 0)")
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert KEY not in page.content()

                # The report page a mail links to: reply by keyboard only.
                page.goto(base + f"/#/coach/report/{entry['id']}")
                reply_id = f"reply-new-{entry['id']}"
                page.locator(f"#{reply_id}").wait_for()
                assert tab_until(
                    page, f"() => document.activeElement?.id === '{reply_id}'", steps=150
                )
                page.keyboard.type("Akkoord")
                page.keyboard.press("Tab")
                page.keyboard.press("Enter")
                sent = (
                    "Verstuurd. Je AI-coach leest het in de volgende update van het advies."
                    if language == "nl"
                    else "Sent. Your AI coach reads it in the next update of the advice."
                )
                page.get_by_text(sent, exact=True).wait_for()
                with runtime.engine.connect() as conn:
                    texts = conn.execute(select(coach_reply.c.text)).scalars().all()
                assert texts[-1] == "Akkoord" and len(texts) == (1 if language == "en" else 2)
                # The unread reply can still be changed; it saves as you type.
                edit = page.locator("[data-reply-id] textarea").first
                edit.focus()
                page.keyboard.press("End")
                page.keyboard.type(", graag")
                page.keyboard.press("Tab")
                page.locator("[data-reply-edit-status]").first.get_by_text(
                    saved, exact=True
                ).wait_for()
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

                # The AI coach's answer (#606) sits in the same thread, quiet and read-only; the
                # reply it answers can no longer be changed.
                coach_replies.add_answer(
                    runtime.engine, entry["id"], "Prima, rustig aan.", read_at=utc_now()
                )
                page.goto(base + "/#/coach")
                page.goto(base + f"/#/coach/report/{entry['id']}")
                page.locator(".coach-reply-answer").wait_for()
                assert page.locator("[data-reply-id]").count() == 0
                assert page.locator(".coach-reply-answer .ai-mark").count() == 1
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                with runtime.engine.begin() as conn:  # the next language starts without it
                    conn.execute(delete(coach_reply).where(coach_reply.c.author == "coach"))

                # The feed shows the same reply box; an older entry sits in the collapsed
                # archive, which opens by keyboard.
                page.goto(base + "/#/coach")
                archive = page.locator(".coach-archive > summary")
                archive.wait_for()
                archive.focus()
                page.keyboard.press("Enter")
                page.locator(f"#{reply_id}").wait_for()
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert not errors
                context.close()
            browser.close()


def test_update_limit_tick_box_and_number(runtime):
    """#169: the tick box saves at once, the number with its Save button; 390 px wide."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-GB")
            context.add_init_script(axe)
            page = context.new_page()
            # The limit is part of the morning advice's card on Settings → AI coach → Tasks.
            page.goto(base + "/#/coach/tasks")
            page.locator("[data-group-card=daily] > summary").click()
            page.locator("[data-task-card=morning] > summary").click()
            box = page.locator("input[name=advice_limited]")
            number = page.locator("input[name=advice_max_runs]")
            box.wait_for()
            assert box.is_checked() and number.input_value() == "2"
            number.fill("7")
            assert runner_settings.load(runtime).advice["max_runs"] == 2  # not saved yet
            page.locator("[data-advice-limit-save]").click()
            page.wait_for_function(
                "() => document.querySelector('input[name=advice_max_runs]')?.value === '7'"
                " && document.querySelector('[data-runner-status]')?.textContent === 'Saved.'"
            )
            assert runner_settings.load(runtime).advice["max_runs"] == 7
            page.locator("input[name=advice_limited]").uncheck()
            page.wait_for_function(
                "() => document.querySelector('input[name=advice_max_runs]')?.disabled"
            )
            assert runner_settings.load(runtime).advice["limited"] is False
            page.wait_for_function(
                "() => document.querySelector('input[name=advice_max_runs]')?.disabled"
            )
            assert page.get_by_text("No daily limit", exact=False).first.is_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            browser.close()


def test_sign_in_card_at_phone_width(runtime):
    """#399: a linked account on a phone shows Unlink and Manage usage; axe clean, nothing wider
    than the screen, no token on the page. No provider is reached: the link is made in the
    store directly (the sign-in itself is tests/test_signin_device_browser.py)."""
    import time as _time

    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base:
        axe = axe_script()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-GB")
            context.add_init_script(axe)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(base + "/#/coach/settings?open=limits")
            token = "made-up-access-token-never-shown"
            runner_settings.store(runtime).set(
                "signin_openai",
                {
                    "access_token": token,
                    "refresh_token": "made-up-refresh-token",
                    "expires_at": _time.time() + 3600,
                    "client_id": signin.OPENAI_DEVICE_CLIENT_ID,
                    "account_id": "acct-made-up",
                    "linked_at": "2026-12-01T08:00:00+00:00",
                },
            )
            page.reload()
            openai = page.locator(
                "details[name=coach-providers]:has([data-signin-unlink=openai]) > summary"
            )
            openai.wait_for()
            openai.click()
            assert page.locator("[data-signin-unlink=openai]").is_visible()
            assert page.get_by_role("link", name="Manage usage").is_visible()
            assert (
                token not in page.content() and signin.OPENAI_DEVICE_CLIENT_ID not in page.content()
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            violations = run_axe(page)
            assert not violations, json.dumps(violations, indent=2)
            assert not errors
            browser.close()


def test_settings_load_with_a_finished_run(runtime):
    """A task with a last run shows its status chip; the page does not fall back to
    "This part could not load right now." (the chip colour map was missing)."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    started = datetime(2026, 11, 1, 6, 0, tzinfo=UTC)
    with runtime.engine.begin() as conn:
        for job, status in [("morning", "done"), ("evening", "failed")]:
            conn.execute(
                insert(coach_run).values(
                    job=job,
                    run_key=f"{job}-2026-11-01",
                    for_date=date(2026, 11, 1),
                    trigger="schedule",
                    status=status,
                    attempts=1,
                    model="made-up-model",
                    started_at=started,
                    updated_at=started,
                    finished_at=started,
                    turns=1,
                    input_tokens=0,
                    output_tokens=0,
                    cache_write_tokens=0,
                    cache_read_tokens=0,
                    cost_usd=0.01,
                )
            )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(locale="en-GB").new_page()
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(base + "/#/coach/tasks")
        page.locator("[data-task-card] .chip.good").first.wait_for(state="attached")
        assert page.locator("[data-task-card] .chip.warning").count() >= 1
        assert page.locator(".notice.error").count() == 0
        assert not [e for e in errors if "TONE" in e or "failed to load" in e], errors
        browser.close()
