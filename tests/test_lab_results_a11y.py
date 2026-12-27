"""Health → Lab results (#219) in the browser, by keyboard: add with an explicit Save, the
out-of-range icon with its name, the history with its chart, change, delete with one
question and undo, and unsaved input offered back. Axe clean and no sideways scroll at
320, 375 and 1280 px, in Dutch. Synthetic values only."""

import io
import json
from datetime import date

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import lab_results

pytestmark = pytest.mark.integration


def _seed(engine) -> None:
    today = date(2026, 9, 30)
    for month, value in ((3, 45.0), (6, 38.0), (9, 21.5)):
        lab_results.add(
            engine,
            day=date(2026, month, 1),
            test="ferritin",
            value=value,
            ref_low=30,
            ref_high=400,
            author="portal",
            today=today,
        )
    lab_results.add(
        engine,
        day=date(2026, 9, 1),
        test="A made-up marker with a rather long name",
        value=1.25,
        unit="mmol/L",
        note="synthetic",
        author="portal",
        today=today,
    )


def _clean(page, width: int) -> None:
    violations = run_axe(page)
    assert not violations, json.dumps(violations, indent=2)
    wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert wide <= 1, f"the page scrolls sideways at {width}px"


@pytest.mark.parametrize("width", [320, 375, 1280])
def test_lab_results_by_keyboard(runtime, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime.engine)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/#/lab")
        page.get_by_role("heading", level=1, name="Labuitslagen").wait_for()
        rows = page.locator("[data-lab-row]")
        rows.first.wait_for()
        # The test outside its range comes first, with a named icon.
        assert rows.count() == 2
        assert "Ferritine" in rows.first.locator("summary").inner_text()
        assert rows.first.get_by_role("img", name="Onder de referentiewaarden").count() >= 1
        assert "01-09-2026" in rows.first.locator("summary").inner_text()
        _clean(page, width)

        rows.first.locator("summary").focus()
        page.keyboard.press("Enter")
        rows.first.locator("[data-lab-chart] svg").wait_for(timeout=20000)
        _clean(page, width)

        # Add by keyboard; nothing is stored before Save.
        page.locator("[data-lab-add]").focus()
        page.keyboard.press("Enter")
        page.locator("#lab-test").select_option("vitamin_d")
        assert page.locator("#lab-unit").input_value() == "nmol/L"
        page.locator("#lab-value").fill("62,5")
        _clean(page, width)
        assert len(lab_results.results(runtime.engine)) == 4
        page.locator("#lab-result [type=submit]").focus()
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Opgeslagen.").wait_for()
        assert page.locator("[data-lab-form-card]").is_hidden()
        assert lab_results.results(runtime.engine, test="vitamin_d")[0]["value"] == 62.5

        # Change one, then delete it (asked once) and undo.
        entry = rows.filter(has_text="Ferritine").locator("[data-lab-entry]").first
        if not rows.filter(has_text="Ferritine").evaluate("el => el.open"):
            rows.filter(has_text="Ferritine").locator("summary").click()
        entry.locator("[data-lab-edit]").click()
        assert page.locator("#lab-value").input_value() == "21,5"
        page.locator("#lab-value").fill("abc")
        page.locator("#lab-result [type=submit]").click()
        assert page.locator("[data-lab-error]").is_visible()
        _clean(page, width)
        page.locator("#lab-value").fill("33")
        page.locator("#lab-result [type=submit]").click()
        page.locator("[data-lab-status]", has_text="Opgeslagen.").wait_for()
        delete = entry.locator("[data-lab-delete]")
        delete.focus()
        page.keyboard.press("Enter")
        assert delete.inner_text() == "Echt verwijderen?"
        assert len(lab_results.results(runtime.engine, test="ferritin")) == 3
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Verwijderd.").wait_for()
        assert len(lab_results.results(runtime.engine, test="ferritin")) == 2
        _clean(page, width)
        page.locator("[data-lab-undo]").focus()
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Ongedaan gemaakt.").wait_for()
        assert len(lab_results.results(runtime.engine, test="ferritin")) == 3

        # What you type survives a reload: offered back, restored on request.
        page.locator("[data-lab-add]").click()
        page.locator("#lab-value").fill("7")
        page.reload()
        restore = page.get_by_role("button", name="Terugzetten")
        restore.wait_for()
        _clean(page, width)
        restore.click()
        assert page.locator("#lab-value").input_value() == "7"
        # Cancelled is cancelled: the next reload does not offer it again.
        page.locator("[data-lab-cancel]").click()
        page.reload()
        rows.first.wait_for()
        assert page.get_by_role("button", name="Terugzetten").count() == 0

        assert not errors, errors
        context.close()
        browser.close()


CSV = """Datum;Bepaling;Uitslag;Eenheid;Referentie
01-09-2026;Ferritine;21,5;ug/l;30 - 400
01-09-2026;Natrium;140;mmol/L;130-150
01-09-2026;Voorbeeldstof X;1,5;mmol/L;
01-09-2026;Kalium;?;mmol/L;
01-09-2026;CRP;< 5;mg/L;< 10
"""


@pytest.mark.parametrize("width", [320, 375, 1280])
def test_results_from_a_file(runtime, width):
    """From a file (#219): read in the browser, checked, saved together, taken back."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    _seed(runtime.engine)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        context = browser.new_context(viewport={"width": width, "height": 800})
        context.add_init_script(axe_script())
        page = context.new_page()
        errors: list[str] = []
        sent: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request",
            lambda r: sent.append(f"{r.url} {r.post_data or ''}") if r.method == "POST" else None,
        )
        page.goto(f"{base}/#/lab")
        page.locator("[data-lab-import]").focus()
        page.keyboard.press("Enter")
        page.get_by_role("heading", name="Uitslagen uit een bestand").wait_for()
        _clean(page, width)

        def choose(text: str, name: str = "person-a.csv") -> None:
            page.locator("[data-lab-import-host] input[type=file]:not([capture])").set_input_files(
                {"name": name, "mimeType": "text/csv", "buffer": text.encode()}
            )

        choose("a;b\n1;2\n")
        page.get_by_role("alert").filter(has_text="Geen uitslagen gevonden").wait_for()
        _clean(page, width)
        choose(CSV)
        page.get_by_role("heading", name="Kijk 5 uitslagen na").wait_for()
        _clean(page, width)
        rows = page.locator("[data-import-row]")
        save = page.locator("[data-import-save]")
        assert page.locator("#lab-import-date").input_value() == "2026-09-01"
        assert "Staat er al" in rows.nth(0).inner_text()
        assert "komt erbij als eigen test" in rows.nth(2).inner_text()
        assert [rows.nth(i).get_by_role("checkbox").is_enabled() for i in range(5)] == [
            False,
            True,
            True,
            False,
            False,
        ]
        assert save.inner_text() == "2 uitslagen opslaan"

        # Fill in what was not clear; the check survives a reload, half-typed input too.
        rows.nth(3).get_by_role("button", name="Invullen: Kalium").focus()
        page.keyboard.press("Enter")
        page.locator("#lab-import-3-value").fill("4,5")
        _clean(page, width)
        page.reload()
        page.locator("#lab-import-3-value").wait_for()
        assert page.locator("#lab-import-3-value").input_value() == "4,5"
        save.click()
        assert page.locator("[data-import-error]").is_visible()
        page.locator("#lab-import-3-value").focus()
        page.keyboard.press("Enter")
        assert save.inner_text() == "3 uitslagen opslaan"
        rows.nth(2).get_by_role("checkbox").uncheck()
        assert save.inner_text() == "2 uitslagen opslaan"
        # Another day: the first one is no longer there already.
        page.locator("#lab-import-date").fill("2026-09-02")
        page.locator("#lab-import-date").dispatch_event("change")
        assert save.inner_text() == "3 uitslagen opslaan"
        rows.nth(0).get_by_role("checkbox").uncheck()
        assert len(lab_results.results(runtime.engine)) == 4
        save.focus()
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="2 uitslagen opgeslagen.").wait_for()
        _clean(page, width)
        assert lab_results.results(runtime.engine, test="potassium")[0]["value"] == 4.5
        assert lab_results.results(runtime.engine, test="sodium")[0]["date"] == "2026-09-02"
        page.keyboard.press("Enter")
        page.locator("[data-lab-status]", has_text="Ongedaan gemaakt.").wait_for()
        assert len(lab_results.results(runtime.engine)) == 4
        assert page.evaluate("Object.keys(sessionStorage).filter(k => k.includes('lab'))") == []

        # Only the chosen results left the browser: no file, no name, no unticked result.
        posted = " ".join(sent)
        assert "Natrium" not in posted and "sodium" in posted
        assert not [w for w in ("person-a", "Voorbeeldstof", "Bepaling") if w in posted]
        assert not errors, errors
        context.close()
        browser.close()


PDF_PAGE = """<style>body{font:12px sans-serif} td,th{padding:4px 24px 4px 0;text-align:left}
sup{font-size:7px}</style><p>person-a &middot; Geboortedatum: 01-01-1990</p>
<p>Datum afname: 01-09-2026</p><table>
<tr><th>Bepaling</th><th>Uitslag</th><th>Eenheid</th><th>Referentiewaarden</th></tr>
<tr><td>Natrium</td><td>140</td><td>mmol/L</td><td>130 - 150</td></tr>
<tr><td>Leukocyten</td><td>5,5</td><td>10<sup>9</sup>/L</td><td>4 - 10</td></tr>
<tr><td>CRP</td><td>&lt; 5</td><td>mg/L</td><td>&lt; 10</td></tr></table>"""


def test_results_from_a_pdf(runtime):
    """A PDF with text is read in the browser and goes nowhere."""
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        maker = browser.new_page()
        maker.set_content(PDF_PAGE)
        report = maker.pdf()
        page = browser.new_page()
        errors: list[str] = []
        posts: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        page.goto(f"{base}/#/lab")
        page.locator("[data-lab-import]").click()
        file = page.locator("[data-lab-import-host] input[type=file]:not([capture])")
        file.set_input_files({"name": "a.pdf", "mimeType": "application/pdf", "buffer": report})
        page.get_by_role("heading", name="Kijk 3 uitslagen na").wait_for()
        assert page.locator("#lab-import-date").input_value() == "2026-09-01"
        rows = [r.inner_text() for r in page.locator("[data-import-row]").all()]
        assert "140 mmol/L" in rows[0] and "Referentie 130" in rows[0]
        assert "5,5 10^9/L" in rows[1]
        assert "Geen exact getal" in rows[2]
        assert not [p for p in posts if "lab" in p]
        page.locator("[data-import-save]").click()
        page.locator("[data-lab-status]", has_text="2 uitslagen opgeslagen.").wait_for()
        assert [r["value"] for r in lab_results.results(runtime.engine)] == [140, 5.5]
        assert not errors, errors
        browser.close()


def _picture():
    """A made-up report as a picture: white, with a black line where a name would stand."""
    from PIL import Image, ImageDraw

    picture = Image.new("RGB", (600, 800), "white")
    draw = ImageDraw.Draw(picture)
    draw.rectangle((40, 40, 300, 60), fill="red")
    draw.rectangle((40, 400, 560, 410), fill="blue")
    return picture


def _saved(picture, form: str, **more) -> bytes:
    out = io.BytesIO()
    picture.save(out, form, **more)
    return out.getvalue()


def _scan_pdf(picture) -> bytes:
    """Two pages as scanners write them: one in JPEG 2000, one in fax compression."""
    width, height = picture.size
    fax = picture.convert("L").point(lambda v: 255 if v > 200 else 0).convert("1")
    strips = _fax_strip(fax)
    pages = [
        (_saved(picture, "JPEG2000"), "/JPXDecode", ""),
        (
            strips,
            "/CCITTFaxDecode",
            f"/ColorSpace /DeviceGray /BitsPerComponent 1 "
            f"/DecodeParms << /K -1 /Columns {width} /Rows {height} /BlackIs1 true >>",
        ),
    ]
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 >>",
    ]
    for n, (data, how, more) in enumerate(pages):
        first = 3 + 3 * n
        draw = f"q {width} 0 0 {height} 0 0 cm /I Do Q".encode()
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            f"/Contents {first + 1} 0 R "
            f"/Resources << /XObject << /I {first + 2} 0 R >> >> >>".encode(),
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(draw), draw),
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/Filter {how} {more} /Length {len(data)} >>\nstream\n".encode()
            + data
            + b"\nendstream",
        ]
    out, places = b"%PDF-1.7\n", []
    for n, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        table,
    )


def _fax_strip(fax) -> bytes:
    """The fax data of a one-strip TIFF."""
    from PIL import Image

    data = _saved(fax, "TIFF", compression="group4", strip_size=10**9)
    tags = Image.open(io.BytesIO(data)).tag_v2
    (start,), (size,) = tags[273], tags[279]
    return data[start : start + size]


COPIED = {
    "date": "01-09-2026",
    "results": [
        {"name": "Ferritine", "value": "50", "unit": "µg/L", "range": "20 - 200"},
        {"name": "Kalium", "value": None, "unit": "mmol/L"},
        {"name": "Natrium", "value": "40", "unit": "mmol/L", "sample": "urine"},
    ],
}


class Reader:
    """The AI coach's model, scripted; keeps the pictures it got."""

    def __init__(self):
        self.pictures = []
        self.copied = COPIED

    def create(self, request):
        import base64

        from PIL import Image

        source = request["messages"][0]["content"][0]["source"]
        data = base64.b64decode(source["data"])
        self.pictures.append((data, Image.open(io.BytesIO(data)).convert("RGB")))
        text = json.dumps(self.copied if len(self.pictures) == 1 else {"date": None, "results": []})
        return {
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 10},
        }


@pytest.fixture
def reader(monkeypatch):
    from vibesynergy.coach_runner import lab_reader, runner

    made = Reader()
    monkeypatch.setattr(lab_reader, "state", lambda _rt: "ok")
    monkeypatch.setattr("vibesynergy.coach_runner.chat.unavailable", lambda _rt: None)
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": made)
    return made


@pytest.mark.parametrize("width", [390, 1280])
def test_a_photo_goes_to_the_ai_only_on_a_tap_and_without_the_covered_parts(runtime, reader, width):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    exif = _picture().getexif()
    exif[0x010E] = "made-up place"
    photo = _saved(_picture(), "JPEG", exif=exif, quality=95)
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.add_init_script(axe_script())
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(f"{base}/#/lab")
        page.locator("[data-lab-import]").click()
        page.get_by_role("button", name="Foto maken").wait_for()
        page.locator("[data-import-camera]").set_input_files(
            {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": photo}
        )
        page.get_by_role("heading", name="Dit is een scan of foto").wait_for()
        covers = page.locator(".lab-cover")
        assert covers.count() == 1
        _clean(page, width)

        # Two taps make a cover, a drag too; from the keyboard one appears to be moved.
        more = page.get_by_role("button", name="Nog een stuk afdekken")
        inside = page.locator(".lab-page-in")
        more.click()
        inside.scroll_into_view_if_needed()
        inside.click(position={"x": 20, "y": 150})
        inside.click(position={"x": 120, "y": 190})
        assert covers.count() == 2
        more.focus()
        page.keyboard.press("Enter")
        assert covers.count() == 3
        before = covers.nth(2).bounding_box()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Shift+ArrowRight")
        after = covers.nth(2).bounding_box()
        assert after["y"] > before["y"] and after["width"] > before["width"]
        page.keyboard.press("Enter")
        assert covers.count() == 2
        page.wait_for_timeout(200)
        assert reader.pictures == []

        # "From a file" once more keeps the picture and its covers.
        page.locator("[data-lab-import]").click()
        assert covers.count() == 2
        page.get_by_role("button", name="Laat AI dit lezen").click()
        page.get_by_role("heading", name="Kijk 3 uitslagen na").wait_for()
        ((sent, picture),) = reader.pictures
        assert b"made-up place" not in sent and b"Exif" not in sent
        assert max(picture.getpixel((100, 50))) < 20  # the name, under the first cover
        assert picture.getpixel((300, 405))[2] > 150  # the rest is as it was
        assert min(picture.getpixel((300, 700))) > 240
        rows = page.locator("[data-import-row]")
        assert page.locator("#lab-import-date").input_value() == "2026-09-01"
        assert "50 µg/L" in rows.nth(0).inner_text()
        assert "Vul die zelf in" in rows.nth(1).inner_text()
        assert "naam van de test is niet duidelijk" in rows.nth(2).inner_text()
        assert page.get_by_text("Gelezen door AI. Vergelijk elke waarde").is_visible()
        assert page.locator(".lab-page img").count() == 1
        _clean(page, width)
        # The results wait for the athlete after a reload; the picture is gone.
        page.reload()
        page.get_by_role("heading", name="Kijk 3 uitslagen na").wait_for()
        assert page.locator(".lab-page").count() == 0
        kept = page.evaluate("JSON.stringify([{...sessionStorage}, {...localStorage}])")
        assert "blob:" not in kept and "data:image" not in kept
        page.locator("[data-import-save]").click()
        page.locator("[data-lab-status]", has_text="1 uitslag opgeslagen.").wait_for()
        assert len(lab_results.results(runtime.engine, test="ferritin")) >= 1
        assert not errors, errors
        browser.close()


def test_a_scanned_pdf_shows_its_pages_and_sends_the_chosen_ones(runtime, reader):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(f"{base}/#/lab")
        page.locator("[data-lab-import]").click()
        file = page.locator("[data-lab-import-host] input[type=file]:not([capture])")
        scan = {"name": "a.pdf", "mimeType": "application/pdf", "buffer": _scan_pdf(_picture())}
        file.set_input_files(scan)
        page.get_by_role("heading", name="Dit is een scan of foto").wait_for()
        assert page.locator(".lab-page img").count() == 2
        page.get_by_role("button", name="Laat AI dit lezen").click()
        page.get_by_role("heading", name="Kijk 3 uitslagen na").wait_for()
        first, second = (picture for _, picture in reader.pictures)
        assert first.size == second.size == (1800, 2400)
        assert first.getpixel((900, 1215))[2] > 150 and max(second.getpixel((900, 1215))) < 60
        assert min(first.getpixel((900, 2000))) > 240 and min(second.getpixel((900, 2000))) > 240

        # Cancel right after the tap: nothing goes any more.
        page.locator("[data-import-cancel]").click()
        page.locator("[data-lab-import]").click()
        file.set_input_files(scan)
        page.get_by_role("heading", name="Dit is een scan of foto").wait_for()
        assert page.locator(".lab-cover").count() == 2  # every page starts with one
        page.evaluate(
            """() => { document.querySelector("[data-scan-read]").click();
                       document.querySelector("[data-import-cancel]").click(); }"""
        )
        page.wait_for_timeout(1000)
        assert len(reader.pictures) == 2

        # Only the ticked page goes; after Cancel nothing is left to go on with.
        page.locator("[data-lab-import]").click()
        file.set_input_files(scan)
        page.get_by_role("checkbox", name="Pagina 1 versturen").uncheck()
        page.get_by_role("button", name="Laat AI dit lezen").click()
        page.get_by_role("alert").filter(has_text="AI vond geen uitslagen").wait_for()
        assert len(reader.pictures) == 3
        page.locator("[data-import-cancel]").click()
        assert page.locator("[data-lab-import-host]").inner_html() == ""
        assert not errors, errors

        # The session is revoked before the second page: the first page's results go too.
        reader.pictures.clear()
        calls = []

        def second_refused(route):
            if route.request.method != "POST":
                return route.continue_()
            calls.append(1)
            if len(calls) == 1:
                return route.continue_()
            body = json.dumps({"error": "signed out", "code": "session_revoked"})
            return route.fulfill(status=401, content_type="application/json", body=body)

        page.route("**/lab-results/reader*", second_refused)
        page.locator("[data-lab-import]").click()
        file.set_input_files(scan)
        page.get_by_role("button", name="Laat AI dit lezen").click()
        page.get_by_role("alert").filter(has_text="AI kon dit niet lezen").wait_for()
        assert len(calls) == 2 and page.locator("[data-import-save]").count() == 0
        assert not page.evaluate("JSON.stringify(sessionStorage).includes('Ferritine')")
        browser.close()


def _held(page) -> None:
    """Until the page waits for the test (``wait_for_function`` needs the eval the CSP bars)."""
    for _ in range(100):
        if page.evaluate("Boolean(window.go)"):
            return
        page.wait_for_timeout(50)
    raise AssertionError("nothing is held")


def test_a_urine_result_is_checked_and_an_older_scan_never_replaces_a_newer_file(runtime, reader):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    sodium = {"name": "Natrium", "value": "40", "unit": None, "range": None, "date": None}
    reader.copied = {"date": "01-09-2026", "results": [{**sodium, "sample": "urine"}]}
    photo = {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": _saved(_picture(), "JPEG")}
    csv = {
        "name": "b.csv",
        "mimeType": "text/csv",
        "buffer": b"Datum;Test;Uitslag;Eenheid\n2026-08-01;Kalium;4,5;mmol/L\n",
    }
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        # Reading a file and the AI's answer wait until the test lets them go on.
        page.add_init_script(
            """const [read, call] = [Blob.prototype.arrayBuffer, window.fetch];
            window.hold = {};
            const held = (key) =>
              window.hold[key] ? new Promise((go) => { window.go = go; }) : null;
            Blob.prototype.arrayBuffer = async function () {
              await held("file");
              return read.call(this);
            };
            window.fetch = async (...args) => {
              const answer = await call(...args);
              if (String(args[0]).includes("lab-results/reader")) await held("reader");
              return answer;
            };"""
        )
        page.goto(f"{base}/#/lab")
        host = page.locator("[data-lab-import-host]")
        file = host.locator("input[type=file]:not([capture])")

        # Cancel while the file is still being prepared: it does not come back.
        page.locator("[data-lab-import]").click()
        page.evaluate("window.hold.file = true")
        file.set_input_files(photo)
        _held(page)
        page.locator("[data-import-cancel]").click()
        page.evaluate("window.hold.file = false; window.go(); window.go = null")
        page.wait_for_timeout(700)
        assert host.inner_html() == ""

        # The unit filled in leaves the name to check: this is no blood result.
        page.locator("[data-lab-import]").click()
        file.set_input_files(photo)
        page.get_by_role("button", name="Laat AI dit lezen").click()
        row = page.locator("[data-import-row]")
        row.get_by_role("button", name="Invullen").click()
        row.locator("[name=unit]").fill("mmol/L")
        row.locator("button[type=submit]").click()
        assert "naam van de test is niet duidelijk" in row.inner_text()
        assert page.locator("[data-import-save]").is_disabled()
        row.get_by_role("button", name="Invullen").click()
        row.locator("button[type=submit]").click()
        assert page.locator("[data-import-save]").is_enabled()
        # A later correction does not ask for the name again.
        row.get_by_role("button", name="Bewerken").click()
        row.locator("[name=value]").fill("41")
        row.locator("button[type=submit]").click()
        assert page.locator("[data-import-save]").is_enabled()
        page.locator("[data-import-cancel]").click()

        # Left while the AI reads one report; another file is being checked when it is done.
        reader.pictures.clear()
        page.locator("[data-lab-import]").click()
        file.set_input_files(photo)
        page.get_by_role("button", name="Laat AI dit lezen").wait_for()
        page.evaluate("window.hold.reader = true")
        page.get_by_role("button", name="Laat AI dit lezen").click()
        _held(page)
        page.evaluate("location.hash = '#/settings'")
        host.wait_for(state="detached")
        page.evaluate("window.hold.reader = false; location.hash = '#/lab'")
        page.locator("[data-lab-import]").click()
        file.set_input_files(csv)
        page.get_by_role("heading", name="Kijk 1 uitslag na").wait_for()
        page.evaluate("window.go()")
        page.wait_for_timeout(500)
        page.reload()
        page.get_by_role("heading", name="Kijk 1 uitslag na").wait_for()
        assert "Kalium" in page.locator("[data-import-row]").inner_text()
        assert not errors, errors
        browser.close()


@pytest.mark.parametrize(
    ("state", "says"),
    [("off", "is een AI-coach nodig"), ("budget", "maandlimiet"), ("no_images", "geen beelden")],
)
def test_without_an_ai_that_reads_images_the_button_says_why(runtime, monkeypatch, state, says):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    from vibesynergy.coach_runner import lab_reader

    monkeypatch.setattr(lab_reader, "state", lambda _rt: state)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    with portal_server(create_portal_app(runtime)) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_context(viewport={"width": 390, "height": 900}).new_page()
        page.add_init_script(axe_script())
        page.goto(f"{base}/#/lab")
        page.locator("[data-lab-import]").click()
        page.locator("[data-import-camera]").set_input_files(
            {"name": "a.png", "mimeType": "image/png", "buffer": _saved(_picture(), "PNG")}
        )
        assert page.get_by_role("button", name="Laat AI dit lezen").is_disabled()
        assert says in page.locator("#lab-scan-why").inner_text()
        _clean(page, 390)
        page.locator("[data-scan-manual]").click()
        page.locator("[data-lab-form]:visible, form.lab-form:visible").first.wait_for()
        browser.close()
