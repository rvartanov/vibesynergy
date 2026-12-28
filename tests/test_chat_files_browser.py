"""Photos and files in the chat window (#1014) at 390 px, against a real portal with a
scripted AI coach: the plus and its choices, what waits above the field and stays there after a
reload, sending it, the Files tab, one file large, putting it back in and removing it. A photo
that goes up is a new one, without what the camera wrote in it.

A throwaway portal with made-up pictures and text; nothing leaves the test.
"""

from __future__ import annotations

import base64
import io

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from PIL import Image, ImageDraw
from test_chat import enable, said, tool_use
from test_coach_runner import FakeModel

from vibesynergy.coach_runner import catalog, runner
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}

FITS = """() => { const de = document.documentElement;
  const f = document.querySelector('.chat-frame');
  return Math.max(de.scrollWidth - de.clientWidth, f.scrollWidth - f.clientWidth); }"""


def _photo() -> bytes:
    """A made-up whiteboard, larger than what goes up, with a place in its metadata."""
    picture = Image.new("RGB", (3000, 2000), "white")
    ImageDraw.Draw(picture).rectangle((200, 200, 1500, 400), fill="red")
    exif = Image.Exif()
    exif[0x010F] = "Synthetic camera"
    exif.get_ifd(0x8825)[1] = "N"
    out = io.BytesIO()
    picture.save(out, "JPEG", exif=exif)
    return out.getvalue()


def _open(page, base: str) -> None:
    page.goto("about:blank")  # a new page, not only another address in this one
    page.goto(f"{base}/#/dashboard")
    page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
    # The page opens the chat again by itself after a reload.
    if not page.locator("dialog.chat-dialog[open]").count():
        page.locator("header .chat-open").click()
    page.locator("dialog.chat-dialog[open] .chat-plus").wait_for(timeout=10000)
    page.locator(".chat-empty, .chat-msg").first.wait_for(timeout=10000)


def test_add_send_find_back_put_in_and_remove(runtime, tmp_path, monkeypatch) -> None:
    require_browser()
    from playwright.sync_api import expect, sync_playwright

    enable(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    fake = FakeModel(said("Mooi schema."), said("Ja, dat past."))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=require_browser(), headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        _open(page, base)

        plus = page.get_by_role("button", name="Foto of bestand toevoegen")
        plus.click()
        assert page.locator(".chat-plus-choice").all_inner_texts() == [
            "Foto maken",
            "Foto kiezen",
            "Bestand kiezen",
        ]
        assert run_axe(page) == []
        page.keyboard.press("Escape")
        expect(page.locator(".chat-plus-menu")).to_be_hidden()
        expect(plus).to_be_focused()

        # The camera's own name and place stay on the phone; the photo that goes up is small.
        plus.click()
        with page.expect_file_chooser() as chooser, page.expect_request("**/chat/files*") as sent:
            page.get_by_role("button", name="Foto kiezen").click()
            chooser.value.set_files(
                {"name": "IMG_1.jpg", "mimeType": "image/jpeg", "buffer": _photo()}
            )
        body = sent.value.post_data_buffer or b""
        assert b"Synthetic camera" not in body and b"IMG_1" not in body
        expect(page.locator(".chat-waiting-file.photo img")).to_have_count(1)
        page.wait_for_function(
            "() => document.querySelector('.chat-waiting-file.photo img').naturalWidth > 0"
        )
        assert "zonder de plaats van een foto" in page.locator(".chat-files-note").inner_text()

        plus.click()
        with page.expect_file_chooser() as chooser:
            page.get_by_role("button", name="Bestand kiezen").click()
        plan = {"name": "rooster.csv", "mimeType": "text/csv", "buffer": b"dag;tijd\nma;18:00\n"}
        wrong = {"name": "a.zip", "mimeType": "application/zip", "buffer": b"PK\x03\x04\x00\x00"}
        chooser.value.set_files([plan, wrong])
        expect(page.locator(".chat-status")).to_contain_text("Dit soort bestand werkt hier niet")
        expect(page.locator(".chat-waiting-file")).to_have_count(2)
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "waiting.png"))

        # Leaving loses nothing.
        _open(page, base)
        expect(page.locator(".chat-waiting-file")).to_have_count(2)

        # Sent without a word: they stand in the message and no longer wait, the AI coach got
        # them, and nothing jumps out of the window.
        page.get_by_role("button", name="Versturen").click()
        expect(page.locator(".chat-coach .chat-text")).to_have_text("Mooi schema.")
        expect(page.locator(".chat-waiting-file")).to_have_count(0)
        expect(page.locator(".chat-msg-photo img")).to_have_js_property("naturalWidth", 1568)
        expect(page.locator(".chat-msg-file")).to_contain_text("rooster.csv")
        content = fake.requests[0]["messages"][-1]["content"]
        assert [b["type"] for b in content] == ["text", "text", "image"]
        assert "ma;18:00" in content[0]["text"]
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "sent.png"))

        # A new page load shows them again.
        _open(page, base)
        expect(page.locator(".chat-msg-photo img")).to_have_count(1)
        page.get_by_role("tab", name="Bestanden").click()
        rows = page.locator(".chat-file-row")
        expect(rows).to_have_count(2)
        expect(page.get_by_role("button", name="Versturen")).to_be_hidden()
        assert "Van jou" in rows.first.inner_text()
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "list.png"))

        page.locator(".chat-file-row", has_text="rooster.csv").click()
        sheet = page.locator("dialog.chat-file-sheet")
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "sheet.png"))
        with page.expect_download() as download:
            sheet.get_by_role("link", name="Downloaden").click()
        assert download.value.suggested_filename == "rooster.csv"
        sheet.get_by_role("button", name="Invoegen in het gesprek").click()
        expect(sheet).to_have_count(0)
        expect(page.locator(".chat-waiting-file")).to_contain_text("rooster.csv")
        page.get_by_role("button", name="rooster.csv weghalen").click()
        expect(page.locator(".chat-waiting-file")).to_have_count(0)

        # Removing asks once, in the same place.
        page.get_by_role("tab", name="Bestanden").click()
        page.locator(".chat-file-row", has_text="Foto").click()
        sheet.get_by_role("button", name="Verwijderen").click()
        page.screenshot(path=str(tmp_path / "remove.png"))
        sheet.get_by_role("button", name="Voorgoed verwijderen").click()
        expect(rows).to_have_count(1)

        # The conversation says so too, without a new load.
        page.get_by_role("tab", name="Gesprek").click()
        expect(page.locator(".chat-msg-photo")).to_have_count(0)
        expect(page.locator(".chat-mine")).to_contain_text("Er is een foto verwijderd.")

        # A model that reads no images: the photo choices are grey and say why.
        monkeypatch.setattr(catalog, "reads_images", lambda *_: False)
        _open(page, base)
        plus.click()
        expect(page.get_by_role("button", name="Foto kiezen")).to_be_disabled()
        expect(page.locator(".chat-plus-why")).to_be_visible()
        expect(page.get_by_role("button", name="Bestand kiezen")).to_be_enabled()
        page.screenshot(path=str(tmp_path / "grey.png"))
        assert not errors, errors
        browser.close()


def test_a_file_the_ai_coach_made_stands_under_its_answer(runtime, monkeypatch, tmp_path) -> None:
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    enable(runtime)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    rows = [["dag", "km"], ["maandag", 10.5]]
    fake = FakeModel(
        tool_use("chat_file_make", {"name": "schema van de week", "rows": rows}),
        said("Je schema staat hieronder."),
    )
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        _open(page, base)
        page.locator("#chat-input").fill("Zet mijn week in een tabel")
        page.get_by_role("button", name="Versturen").click()
        made = page.locator(".chat-coach .chat-msg-file")
        expect(made).to_contain_text("schema van de week.csv")
        words = page.locator(".chat-coach .chat-text").bounding_box()
        box = made.bounding_box()
        assert words and box and box["y"] >= words["y"] + words["height"]
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "made.png"))
        made.click()
        sheet = page.locator("dialog.chat-file-sheet")
        expect(sheet).to_contain_text("Van de AI-coach")
        with page.expect_download() as download:
            sheet.get_by_role("link", name="Downloaden").click()
        assert download.value.suggested_filename == "schema van de week.csv"
        assert download.value.path().read_bytes().decode("utf-8-sig") == (
            "dag;km\r\nmaandag;10,5\r\n"
        )
        assert not errors, errors
        browser.close()


def test_a_file_being_taken_out_does_not_go_along(runtime, monkeypatch) -> None:
    """Take it out and send at once: the message goes without it, however slow the server is."""
    require_browser()
    from playwright.sync_api import expect, sync_playwright

    enable(runtime)
    fake = FakeModel(said("Good."))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=require_browser(), headless=True)
        page = browser.new_context(viewport=PHONE).new_page()
        _open(page, base)
        page.locator(".chat-plus").click()
        with page.expect_file_chooser() as chooser:
            page.locator(".chat-plus-choice").last.click()
        plan = {"name": "week.csv", "mimeType": "text/csv", "buffer": b"day;time\nMon;18:00\n"}
        chooser.value.set_files([plan])
        expect(page.locator(".chat-waiting-file .chat-file-name")).to_have_count(1)
        held = []
        page.route("**/chat/waiting-files/*", lambda route: held.append(route))
        page.locator(".chat-file-off").click()
        page.locator("[data-chat-input], .chat-form textarea").first.fill("Hello")
        with page.expect_request(
            lambda r: r.method == "POST" and r.url.split("?")[0].endswith("chat/messages")
        ) as sent:
            page.locator("[data-chat-send]").click()
        assert held and "files" not in sent.value.post_data_json
        for route in held:
            route.continue_()
        browser.close()


def _pdf() -> str:
    """A made-up PDF: words on the first page, only a picture on the second, nothing on the
    third."""
    words = b"BT /F1 12 Tf 40 700 Td (Week one has three easy runs) Tj ET"
    scan = b"q 400 0 0 400 40 200 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q"
    font = b"<</Font<</F1<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>"
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Count 3/Kids[3 0 R 5 0 R 7 0 R]>>"]
    for number, drawn in ((4, words), (6, scan), (8, b"")):
        parts.append(
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Resources%s/Contents %d 0 R>>"
            % (font, number)
        )
        parts.append(b"<</Length %d>>stream\n%s\nendstream" % (len(drawn), drawn))
    out, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (number, part)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1)
    out += b"".join(b"%010d 00000 n \n" % place for place in places)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(parts) + 1, start)
    return base64.b64encode(out).decode()


def test_a_scanned_page_between_pages_with_words_is_seen(runtime) -> None:
    require_browser()
    from playwright.sync_api import sync_playwright

    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=require_browser(), headless=True)
        page = browser.new_page()
        page.goto(f"{base}/#/dashboard")
        found = page.evaluate(
            """async (text) => {
              const { pdfWords } = await import("./static/js/lab_pdf.js");
              const pages = await pdfWords(Uint8Array.from(atob(text), (c) => c.charCodeAt(0)));
              return pages.map((page) => [page.length > 0, Boolean(page.scan)]);
            }""",
            _pdf(),
        )
        browser.close()
    assert found == [[True, False], [False, True], [False, False]]
