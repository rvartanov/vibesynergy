"""The Knowledge base section (#331) in a browser: the More menu group, the six tabs with a
search above them, closed rows with quiet icons, "Show archived", an article with its notes
and a collapsed Details, the redirects from Coach, axe clean and no sideways scroll at 375
and 1280 px. A throwaway portal; every text is made up."""

import json

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import kb_notes, knowledge

pytestmark = pytest.mark.integration


def _seed(runtime) -> None:
    engine = runtime.engine
    knowledge.upsert_article(
        engine,
        slug="method-synthetic",
        author="user",
        title="Synthetic method",
        body_md="Synthetic method text.",
        topic="plan-methods",
    )
    knowledge.upsert_article(
        engine,
        slug="evidence-synthetic",
        author="user",
        title="Synthetic evidence",
        body_md="Synthetic evidence text that cites OTHER-2.",
        topic="synthetic-topic",
        rules=[{"id": "SYN-1", "text": "Synthetic rule one.", "grade": "B"}],
        sources=[{"citation": "Synthetic source, 2020.", "url": "https://example.test/s"}],
    )
    knowledge.upsert_article(
        engine,
        slug="evidence-other",
        author="user",
        title="Other evidence",
        body_md="Other text.",
        topic="other-topic",
        rules=[{"id": "OTHER-2", "text": "Synthetic rule two.", "grade": "C"}],
    )
    knowledge.upsert_article(
        engine,
        slug="evidence-old",
        author="user",
        title="Old evidence",
        body_md="Old text.",
        topic="old-topic",
        status="archived",
    )
    knowledge.upsert_article(
        engine,
        slug="my-take",
        author="user",
        title="My own take",
        body_md="Synthetic custom text.",
        topic="example",
        layer="private",
        supplements="method-synthetic",
    )
    kb_notes.add_note(engine, "evidence-synthetic", "Synthetic note text.", author="user")


def _open(page, base: str, route: str) -> None:
    page.evaluate("() => document.querySelector('#view h1')?.setAttribute('data-old', '')")
    page.goto(f"{base}/{route}")
    page.wait_for_function(
        "() => document.querySelector('#view h1:not([data-old])')", timeout=20000
    )


def _wait_hash(page, hash_: str) -> None:
    page.wait_for_function("(h) => location.hash === h", arg=hash_, timeout=20000)


def _h1(page) -> str:
    return page.evaluate("() => document.querySelector('#view h1').textContent")


def _sideways(page) -> int:
    return page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )


def test_knowledge_base_section(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width, height in ((1280, 900), (375, 800)):
            where = f"{width}px"
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))

            # The tab row, with the search above it.
            _open(page, base, "#/kb/methods")
            assert _h1(page) == "Methodes", where
            tabs = page.evaluate(
                "() => [...document.querySelectorAll('nav.home-tabs .home-tabs-row a')]"
                ".map(a => a.textContent)"
            )
            assert tabs == [
                "Methodes",
                "Trainingen",
                "Artikelen",
                "Regels",
                "Bronnen",
                "Wijzigingen",
            ], tabs
            assert page.evaluate(
                "() => document.querySelector('nav.home-tabs form.kb-search')"
                ".compareDocumentPosition(document.querySelector('.home-tabs-row')) "
                "& Node.DOCUMENT_POSITION_FOLLOWING"
            ), where
            assert page.locator("nav.home-tabs a[aria-current=page]").inner_text() == "Methodes"

            # Closed rows; the custom icon has an accessible name, no text badge.
            rows = page.locator("#view details.kb-row")
            assert rows.count() == 2, where
            own = page.locator("#view details.kb-row", has_text="My own take")
            assert own.locator(".kb-mark .visually-hidden").inner_text() == "Eigen artikel"
            assert not own.evaluate("d => d.open")
            own.locator("summary").click()
            own.get_by_role("link", name="Lees het artikel").click()
            _wait_hash(page, "#/kb/methods/my-take")

            # An article: text, notes, sources, rules as links, a collapsed Details.
            _open(page, base, "#/kb/articles/evidence-synthetic")
            assert _h1(page) == "Synthetic evidence", where
            assert page.locator("[data-notes] li").inner_text().startswith("Synthetic note text.")
            assert page.get_by_role("link", name="SYN-1").get_attribute("href") == (
                "#/kb/rules/SYN-1"
            )
            assert page.get_by_role("link", name="OTHER-2").count() == 1
            details = page.locator("[data-details]")
            assert not details.evaluate("d => d.open"), where
            details.locator("summary").click()
            assert details.evaluate("d => d.open")
            assert not _sideways(page), (where, _sideways(page))
            violations = run_axe(page)
            assert not violations, (where, json.dumps(violations, indent=2))

            # An address without its section is corrected in place.
            _open(page, base, "#/kb/article/evidence-synthetic")
            _wait_hash(page, "#/kb/articles/evidence-synthetic")

            # Archived articles are behind a filter.
            _open(page, base, "#/kb/articles")
            assert page.locator("#view details.kb-row", has_text="Old evidence").count() == 0
            page.get_by_label("Toon gearchiveerde").check()
            _wait_hash(page, "#/kb/articles?archived=1")
            page.locator("#view details.kb-row", has_text="Old evidence").wait_for()
            assert page.locator("#view details.kb-row", has_text="Other evidence").count() == 0
            assert not _sideways(page), where

            # Rules, Sources, Changes and the workouts tab.
            _open(page, base, "#/kb/rules/SYN-1")
            page.locator("#rule-SYN-1[open]").wait_for()
            assert "Synthetic rule one." in page.locator("#rule-SYN-1").inner_text()
            _open(page, base, "#/kb/sources")
            assert page.locator("#view details.kb-row").count() >= 1
            _open(page, base, "#/kb/changes")
            assert page.locator("#view [data-change]").count() >= 1
            _open(page, base, "#/kb/workouts")
            for route in ("rules", "sources", "changes", "workouts"):
                _open(page, base, f"#/kb/{route}")
                violations = run_axe(page)
                assert not violations, (where, route, json.dumps(violations, indent=2))
                assert not _sideways(page), (where, route)

            # Search over the whole knowledge base, from the field above the tabs.
            _open(page, base, "#/kb/methods")
            page.get_by_role("searchbox").fill("synthetic")
            page.keyboard.press("Enter")
            _wait_hash(page, "#/kb/search?q=synthetic")
            page.locator("#view .kb-list li").first.wait_for()
            assert page.locator("#view .kb-list li", has_text="Synthetic evidence").count() >= 1
            assert page.locator("#view .kb-list li", has_text="Old evidence").count() == 0
            violations = run_axe(page)
            assert not violations, (where, json.dumps(violations, indent=2))

            # Old Coach addresses redirect.
            _open(page, base, "#/coach/methods")
            _wait_hash(page, "#/kb/methods")
            _open(page, base, "#/coach/knowledge")
            _wait_hash(page, "#/kb/changes")
            _open(page, base, "#/coach/knowledge/evidence-synthetic")
            _wait_hash(page, "#/kb/articles/evidence-synthetic")
            _open(page, base, "#/knowledge")
            _wait_hash(page, "#/kb/changes")
            _open(page, base, "#/kb")
            _wait_hash(page, "#/kb/methods")
            assert not errors, errors
            context.close()
        browser.close()


def test_more_menu_group(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 375, "height": 800})
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        page.locator(".more-toggle").click()
        group = page.locator("#more-menu .more-group", has_text="Kennisbank")
        assert group.locator("a").all_inner_texts() == [
            "Methodes",
            "Trainingen",
            "Artikelen",
            "Regels",
            "Bronnen",
            "Wijzigingen",
        ]
        group.get_by_role("link", name="Regels").click()
        page.wait_for_function("() => location.hash === '#/kb/rules'")
        page.locator(".more-toggle").click()
        assert (
            page.locator("#more-menu a[data-more=kb-rules]").get_attribute("aria-current") == "page"
        )
        browser.close()
