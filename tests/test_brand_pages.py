"""The app's mark on every page and the MegaVibe umbrella line (#528, design-system rule 46).
The browser test walks the sign-in page, the offline page and the portal footer at phone
widths."""

import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.core.app_icons import favicon_link
from vibesynergy.portal.app import create_portal_app

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/vibesynergy/portal/static"
MARK = (STATIC / "icon.svg").read_text().strip()


def test_every_portal_page_links_the_favicon() -> None:
    pages = sorted(STATIC.glob("*.html"))
    assert pages
    for page in pages:
        assert re.search(r'<link rel="icon"[^>]+>', page.read_text()), page.name


def test_inline_marks_are_the_icon_file() -> None:
    """The offline page and the server's own pages carry icon.svg inline: keep them equal."""
    offline = (STATIC / "offline.html").read_text()
    uris = re.findall(r'"data:image/svg\+xml,([^"]+)"', offline + favicon_link())
    assert len(uris) == 3
    assert {unquote(uri) for uri in uris} == {MARK}


def test_brand_folder_passes_the_design_system_check() -> None:
    pages = [str((STATIC / name).relative_to(ROOT)) for name in ("index.html", "login.html")]
    done = subprocess.run(
        [sys.executable, "tools/check_brand.py", "--pages", *pages],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_portal_serves_the_icon_set_of_the_brand_folder() -> None:
    """tools/brand.py writes both; the portal's copy is what the package ships."""
    icons = [p for p in (ROOT / "brand/icons").iterdir() if p.name != "manifest.webmanifest"]
    assert icons
    for icon in icons:
        served = STATIC / ("icon.svg" if icon.name == "icon.svg" else f"brand/{icon.name}")
        assert icon.read_bytes() == served.read_bytes(), icon.name
    manifest = (STATIC / "manifest.webmanifest").read_text().replace('"brand/', '"')
    assert (ROOT / "brand/icons/manifest.webmanifest").read_text() == manifest
    mark = "megavibe/mark-dark.svg"
    served_mark = STATIC / "brand/megavibe-mark.svg"
    assert (ROOT / "brand" / mark).read_bytes() == served_mark.read_bytes()


@pytest.mark.integration
def test_mark_and_umbrella_line_on_phone_widths(runtime) -> None:
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        for width, scheme in [(320, "dark"), (375, "light")]:
            context = browser.new_context(
                viewport={"width": width, "height": 800}, color_scheme=scheme
            )
            context.add_init_script(axe_script())
            page = context.new_page()
            for path, ready in [
                ("/login", "[data-login] form"),
                ("/static/offline.html", "h1"),
                ("/#/dashboard", "[data-part-of-brand]"),
            ]:
                page.goto(base + path)
                page.locator(ready).first.wait_for()
                if path == "/#/dashboard":
                    link = page.locator("[data-part-of-brand]")
                    assert link.get_attribute("href") == "https://megavibe.nl"
                    assert link.inner_text().strip() == "Part of MegaVibe"
                    image = link.locator("img")
                    assert image.get_attribute("alt") == ""
                else:
                    image = page.locator("main img")
                image.evaluate("img => img.decode()")
                assert image.evaluate("img => img.naturalWidth > 0"), path
                violations = run_axe(page)
                assert not violations, json.dumps(violations, indent=2)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            context.close()
        browser.close()
