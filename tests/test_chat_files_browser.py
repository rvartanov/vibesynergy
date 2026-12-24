"""Photos and files in a chat window (#1014) at 390 px, with the parts of ``js/chat_files.js``
against the real portal API: the plus and its choices, what waits above the field and stays
there after a reload, the Files tab, one file large, putting it back in and removing it. A
photo that goes up is a new one, without what the camera wrote in it.

A throwaway portal with made-up pictures and text.
"""

from __future__ import annotations

import copy
import io

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe
from PIL import Image, ImageDraw
from sqlalchemy import text

from vibesynergy.coach_runner import catalog, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app

pytestmark = pytest.mark.integration

PHONE = {"width": 390, "height": 844}

MOUNT = """async ({photos}) => {
  // The page's own copies of the modules (their address holds the version).
  const app = document.querySelector('script[type=module]').src;
  const js = (name) => import(new URL(`${name}.js`, app).href);
  const { chatFiles } = await js('chat_files_api');
  const { chatTabs, fileField, fileList, messageFiles, openFile } = await js('chat_files');
  const window_ = document.createElement('dialog');
  window_.className = 'chat-dialog';
  window_.setAttribute('aria-label', 'Chat');
  document.body.append(window_);
  window_.showModal();
  window_.innerHTML = `<div class="chat-frame">
    <div data-tabs></div>
    <div id="p-files" class="chat-log" tabindex="0"></div>
    <div id="p-talk" class="chat-frame" style="padding:0">
    <div class="chat-log" data-log tabindex="0"></div>
    <div class="chat-form"><div id="w" data-wait></div>
    <textarea class="chat-input" aria-label="Bericht"></textarea>
    <div class="chat-actions"><div data-plus></div><p class="sub chat-status" role="status"></p>
    <button class="btn primary" type="button">Versturen</button></div></div></div></div>`;
  const q = (s) => window_.querySelector(s);
  const store = chatFiles();
  const say = (words) => { q('.chat-status').textContent = words || ''; };
  const field = fileField({ host: q('[data-wait]'), plusHost: q('[data-plus]'),
    store, say, photos: () => photos });
  const open = (file, from) => openFile(file, { store, from,
    insert: async (f) => { field.set(await store.putIn(f.id)); tabs.pick('talk'); },
    removed: () => { list.load(); field.load(); } });
  const list = fileList(q('#p-files'), { store, open });
  const tabs = chatTabs(q('[data-tabs]'), { ids: 'c',
    panels: { talk: q('#p-talk'), files: q('#p-files') },
    show: (id) => { if (id === 'files') list.load(); } });
  window.sent = () => q('[data-log]').replaceChildren(messageFiles(field.files(), { store, open }));
  await field.load();
}"""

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


def _open(page, base: str, photos: str = "") -> None:
    page.goto("about:blank")  # a new page, not only another address in this one
    page.goto(f"{base}/#/dashboard")
    page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
    page.evaluate(MOUNT, {"photos": photos})


def test_add_find_back_put_in_and_remove(runtime, tmp_path) -> None:
    require_browser()
    from playwright.sync_api import expect, sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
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
        page.evaluate("() => window.sent()")
        expect(page.locator(".chat-msg-photo img")).to_have_js_property("naturalWidth", 1568)

        # As if they were sent: they are in the list and no longer wait.
        with runtime.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO chat_message (session_id, seq, role, text, status, created_at, "
                    "updated_at) "
                    "SELECT id, 1, 'user', 'Synthetic', 'done', '2030-01-02 10:00:00', "
                    "'2030-01-02 10:00:00' "
                    "FROM chat_session"
                )
            )
            conn.execute(
                text("UPDATE chat_file_use SET message_id = (SELECT id FROM chat_message)")
            )
        _open(page, base)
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

        # A model that reads no images: the photo choices are grey and say why.
        _open(page, base, "Je AI-model kan geen foto's lezen.")
        plus.click()
        expect(page.get_by_role("button", name="Foto kiezen")).to_be_disabled()
        expect(page.locator(".chat-plus-why")).to_be_visible()
        expect(page.get_by_role("button", name="Bestand kiezen")).to_be_enabled()
        page.screenshot(path=str(tmp_path / "grey.png"))
        assert not errors, errors
        browser.close()


class Coach:
    """Answers in words and keeps what it was sent."""

    def __init__(self):
        self.requests = []

    def create(self, request):
        self.requests.append(copy.deepcopy(request))  # the turn goes on with its list
        return {
            "content": [{"type": "text", "text": "Dat past goed in je week."}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 900, "output_tokens": 40},
        }


def test_the_chat_itself_sends_shows_and_removes_a_photo(runtime, monkeypatch, tmp_path) -> None:
    """The chat window of the app: only what was sent goes to the AI coach, without words too."""
    chrome = require_browser()
    from playwright.sync_api import expect, sync_playwright

    runner_settings.set_api_key(runtime, "sk-ant-api03-SYNTHETIC-chat-files-key")
    runner_settings.save(runtime, {"enabled": True})
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    coach = Coach()
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": coach)
    monkeypatch.setattr(catalog, "reads_images", lambda *_: True)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/dashboard")
        page.wait_for_function("() => document.querySelector('#view h1')", timeout=20000)
        page.locator("header .chat-open").click()
        chat = page.locator("dialog.chat-dialog")
        expect(chat.locator(".chat-empty")).to_be_visible()
        send = chat.get_by_role("button", name="Versturen", exact=True)

        chat.get_by_role("button", name="Foto of bestand toevoegen").click()
        with page.expect_file_chooser() as chooser:
            chat.get_by_role("button", name="Foto kiezen").click()
        chooser.value.set_files({"name": "IMG_1.jpg", "mimeType": "image/jpeg", "buffer": _photo()})
        expect(chat.locator(".chat-waiting-file.photo img")).to_have_count(1)
        assert not coach.requests
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "chat-waiting.png"))
        send.click()
        expect(chat.locator(".chat-coach")).to_contain_text("Dat past goed in je week.")
        expect(chat.locator(".chat-mine .chat-msg-photo img")).to_have_count(1)
        expect(chat.locator(".chat-waiting-file")).to_have_count(0)
        last = coach.requests[0]["messages"][-1]["content"]
        assert [b["type"] for b in last].count("image") == 1
        assert page.evaluate(FITS) <= 0
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "chat-sent.png"))

        chat.get_by_role("tab", name="Bestanden").click()
        expect(chat.locator(".chat-file-row")).to_have_count(1)
        expect(send).to_be_hidden()
        assert run_axe(page) == []
        page.screenshot(path=str(tmp_path / "chat-files.png"))
        chat.get_by_role("tab", name="Gesprek").click()
        chat.get_by_role("button", name="Foto bekijken").click()
        sheet = page.locator("dialog.chat-file-sheet")
        sheet.get_by_role("button", name="Verwijderen").click()
        sheet.get_by_role("button", name="Voorgoed verwijderen").click()
        expect(sheet).to_have_count(0)
        expect(chat.locator(".chat-mine")).to_contain_text("Er is een foto verwijderd.")
        expect(chat).to_be_visible()
        assert not errors, errors
        browser.close()
