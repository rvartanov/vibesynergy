"""The Knowledge base section (#331) in a browser: the More menu group, the six tabs with a
search above them, closed rows with quiet icons, "Show archived", an article with its notes
and a collapsed Details, the redirects from Coach, axe clean and no sideways scroll at 375
and 1280 px. A throwaway portal; every text is made up."""

import json

import pytest
from browser_helpers import axe_script, forget_open_parts, portal_server, require_browser, run_axe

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
    """Open a page and wait until that page is drawn: a page opened just before it, still
    loading, can show its heading first."""
    page.goto(f"{base}/{route}")
    page.wait_for_function(
        "() => location.hash && document.querySelector('#view')?.dataset.renderedRoute"
        " === location.hash && document.querySelector('#view h1')",
        timeout=20000,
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
            forget_open_parts(runtime)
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
                "Workouts",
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
        group.locator("summary").click()
        assert group.locator("a").all_inner_texts() == [
            "Methodes",
            "Workouts",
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
        # The menu opens on the section of the page you are on; the other one stays closed.
        open_groups = page.locator("#more-menu details.more-group[open] > summary")
        assert open_groups.all_inner_texts() == ["Kennisbank"]
        browser.close()


def test_a_note_that_departs_from_a_rule_shows_the_marker(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    _seed(runtime)
    kb_notes.add_note(
        runtime.engine,
        "evidence-synthetic",
        "Synthetic note that goes against the rule.",
        author="coach",
        departs_from=["syn-1"],
    )
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width, height in ((1280, 900), (375, 800), (320, 700)):
            where = f"{width}px"
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_init_script(axe_script())
            page = context.new_page()
            _open(page, base, "#/kb/articles/evidence-synthetic")
            marked = page.locator("[data-notes] [data-departs]")
            assert marked.count() == 1, where  # only the note that departs, not the plain one
            assert marked.inner_text().strip() == "Wijkt af van regel SYN-1", where
            assert marked.locator("svg").get_attribute("aria-hidden") == "true", where
            assert marked.get_by_role("link", name="SYN-1").get_attribute("href") == (
                "#/kb/rules/SYN-1"
            ), where
            assert not _sideways(page), (where, _sideways(page))
            violations = run_axe(page)
            assert not violations, (where, json.dumps(violations, indent=2))
            context.close()
        browser.close()


def test_notes_and_custom_articles(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    _seed(runtime)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width, height in ((1280, 900), (375, 800)):
            where = f"{width}px"
            forget_open_parts(runtime)
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_init_script(axe_script())
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc, errors=errors: errors.append(str(exc)))
            notes = page.locator("[data-notes]")
            flash = page.locator("[data-kb-flash]")

            # A shipped article has no edit control, but takes notes with an explicit Save.
            _open(page, base, "#/kb/articles/evidence-synthetic")
            assert page.locator("[data-edit-open]").count() == 0, where
            assert page.locator("[data-archive]").count() == 0, where
            notes.get_by_role("button", name="Notitie toevoegen").click()
            form = notes.locator("#kb-note-new")
            assert form.is_visible(), where
            form.get_by_label("Notitie").fill(f"Keep it easy in week three {width}.")
            assert (
                notes.locator("li", has_text=f"easy in week three {width}").count() == 0
            )  # not saved yet
            form.get_by_role("button", name="Opslaan").click()
            flash.get_by_text("Notitie toegevoegd.").wait_for()
            assert page.evaluate("() => document.activeElement.hasAttribute('data-kb-flash')")
            item = notes.locator("li", has_text=f"Keep it easy in week three {width}.")
            assert item.count() == 1, where
            assert "Jij" in item.inner_text(), item.inner_text()

            # Edit, then remove, then undo the removal.
            item.get_by_role("button", name="Bewerken").click()
            editor = item.locator("form")
            editor.get_by_label("Notitie").fill(f"Keep it easy in week four {width}.")
            editor.get_by_role("button", name="Opslaan").click()
            flash.get_by_text("Notitie gewijzigd.").wait_for()
            item = notes.locator("li", has_text=f"week four {width}")
            assert item.count() == 1, where
            assert not _sideways(page), (where, _sideways(page))
            violations = run_axe(page)
            assert not violations, (where, json.dumps(violations, indent=2))
            item.get_by_role("button", name="Verwijderen").click()
            flash.get_by_text("Notitie verwijderd.").wait_for()
            assert notes.locator("li", has_text=f"week four {width}").count() == 0, where
            flash.get_by_role("button", name="Ongedaan maken").click()
            flash.get_by_text("Ongedaan gemaakt.").wait_for()
            assert notes.locator("li", has_text=f"week four {width}").count() == 1, where

            # The note shows in the list as an icon with a name, and in Changes with its undo.
            _open(page, base, "#/kb/articles")
            row = page.locator("#view details.kb-row", has_text="Synthetic evidence")
            assert "Heeft notities" in row.locator(".kb-mark").first.inner_text(), where
            _open(page, base, "#/kb/changes")
            page.locator("#view [data-change]").first.wait_for()
            assert page.locator("#view", has_text="Note: Synthetic evidence").count() >= 1, where

            # A new custom article in a section: explicit Save, then it is editable.
            _open(page, base, "#/kb/methods")
            card = page.locator("[data-new-article]")
            assert card.locator("#kb-new-form").is_hidden(), where
            card.get_by_role("button", name="Nieuw eigen artikel").click()
            card.get_by_label("Titel").fill(f"My taper habits {width}")
            card.get_by_label("Tekst").fill(f"Two easy days before a race {width}.")
            card.get_by_label("Bronnen, één per regel (een link mag)").fill(
                "Synthetic taper review https://example.test/taper"
            )
            card.get_by_role("button", name="Opslaan").click()
            _wait_hash(page, f"#/kb/methods/my-taper-habits-{width}")
            page.locator("[data-kb-flash]").get_by_text("Opgeslagen.").wait_for()
            assert _h1(page) == f"My taper habits {width}", where
            assert page.locator("#view [data-article-text]").inner_text() == (
                f"Two easy days before a race {width}."
            )
            assert page.get_by_role("link", name="https://example.test/taper").count() == 1
            page.get_by_role("button", name="Bewerken").first.click()
            page.get_by_label("Tekst").fill(f"Three easy days before a race {width}.")
            page.locator("#kb-edit-form").get_by_role("button", name="Opslaan").click()
            page.wait_for_function(
                "() => document.querySelector('[data-article-text]')?.textContent"
                ".startsWith('Three easy days')"
            )
            violations = run_axe(page)
            assert not violations, (where, json.dumps(violations, indent=2))
            page.get_by_role("button", name="Archief").click()
            page.locator("[data-kb-flash]").get_by_text("Gearchiveerd.").wait_for()
            assert page.locator("[data-edit-open]").count() == 0, where
            assert page.locator("[data-note-add]").count() == 0, where  # archived: read-only

            # Without an AI coach the draft request is greyed with its reason, never hidden.
            _open(page, base, "#/kb/articles")
            off = page.locator("[data-new-article] [data-coach-talk-off]")
            assert off.is_visible(), where
            assert not _sideways(page), (where, _sideways(page))
            violations = run_axe(page)
            assert not violations, (where, json.dumps(violations, indent=2))
            assert not errors, errors
            context.close()
        browser.close()
