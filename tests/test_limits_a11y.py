"""Health → Complaints → Limits in a real browser (#332): closed rows, one open at a time,
"Understood as" under each limit, add, change the wording and end by keyboard, nothing wider
than a phone. Synthetic limits only."""

import json

from browser_helpers import axe_script, forget_open_parts, portal_server, require_browser, run_axe

from vibesynergy.core.timeutil import today_in
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import limits


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


def test_limits_by_keyboard_on_a_phone_and_a_desktop(runtime):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    today = today_in(runtime.settings.timezone)
    for words in ("geen springen zolang mijn knie gevoelig is", "no overhead pressing"):
        limits.add(runtime.engine, words, author="portal", today=today)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width in (1280, 375):
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": 800})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            page.goto(f"{base}/#/injuries")
            page.locator("[data-limits-row] > summary").click()  # Limits is a closed row (#461)
            page.locator("#limits-title").wait_for()
            page.evaluate("() => scrollTo(0, 0)")
            rows = page.locator("[data-limit-row][name=limits]")
            assert rows.count() >= 2
            assert not page.locator("[data-limit-row][open]").count()
            first = page.locator(".limit-item", has_text="geen springen")
            second = page.locator(".limit-item", has_text="overhead")
            assert "springen" in first.locator("[data-limit-summary]").inner_text().lower()
            _clean(page, width)

            # One open at a time; "Understood as" is shown in the open one.
            first.locator("[data-limit-row] > summary").focus()
            page.keyboard.press("Enter")
            assert "Begrepen als:" in first.locator(".limit-understood").inner_text()
            second.locator("[data-limit-row] > summary").focus()
            page.keyboard.press("Enter")
            assert page.locator("[data-limit-row][open]").count() == 1
            _clean(page, width)

            # Change the wording: saved, redrawn with that limit open, the change in history.
            second.locator("textarea[name=text]").fill(f"no overhead pressing until {width}")
            second.locator("[data-limit-edit] [type=submit]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-limits-status]", has_text="Opgeslagen.").wait_for()
            opened = page.locator("[data-limit-row][open]")
            assert opened.count() == 1
            assert f"until {width}" in opened.locator("> summary").inner_text()
            assert "Tekst gewijzigd" in opened.locator(".limit-history-list").text_content()

            # Add one: it opens with how it was understood.
            page.locator("#limit-add-text").fill(f"geen lunges {width}")
            page.locator("[data-limit-add] [type=submit]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-limits-status]", has_text="Toegevoegd.").wait_for()
            assert "lunges" in page.locator("[data-limit-row][open] > summary").inner_text()
            _clean(page, width)

            # A sport pause read from the words is only a suggestion: one tap confirms it.
            weeks = 2 if width == 1280 else 3
            page.locator("#limit-add-text").fill(f"geen zwemmen voor {weeks} weken")
            page.locator("[data-limit-add] [type=submit]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-limits-status]", has_text="Toegevoegd.").wait_for()
            swim = page.locator(".limit-item", has_text=f"geen zwemmen voor {weeks} weken")
            assert "wacht op je bevestiging" in swim.locator(".limit-understood").inner_text()
            _clean(page, width)
            swim.locator("[data-limit-confirm] [type=submit]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-limits-status]", has_text="Opgeslagen.").wait_for()
            swim = page.locator(".limit-item", has_text=f"geen zwemmen voor {weeks} weken")
            assert "geen zwemtrainingen" in swim.locator(".limit-understood").inner_text().lower()
            assert not swim.locator("[data-limit-confirm]").count()

            # End it: it folds away under Ended and stays.
            added = page.locator(".limit-item", has_text=f"geen lunges {width}")
            added.locator("[data-limit-row] > summary").focus()
            page.keyboard.press("Enter")
            added.locator("[data-limit-end] [type=submit]").focus()
            page.keyboard.press("Enter")
            page.locator("[data-limits-status]", has_text="Beëindigd.").wait_for()
            ended = page.locator("details.limits-ended")
            assert ended.count() == 1
            assert f"geen lunges {width}" in ended.inner_text()
            _clean(page, width)
            assert not errors, errors
            context.close()
        browser.close()
