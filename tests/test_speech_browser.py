"""Speech in steps (#1047) on a phone: turned on in the settings of the AI coach, the
microphone writes in the message field, "Read aloud" stands under an answer, and the answer to a
spoken question is read by itself. Where the browser cannot listen, the chat says what does work.

The browser's own microphone and voice are stand-ins that note what they were asked, so no sound
is made or recorded; the answers come from a fake model.
"""

from __future__ import annotations

import base64
import io
import os
import wave
from dataclasses import replace

import pytest
from browser_helpers import axe_script, portal_server, require_browser, run_axe

from vibesynergy.coach_runner import runner, speech
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

pytestmark = pytest.mark.integration

VOICE = """
  window.said = []; window.ears = [];
  const voice = {name: 'Voice A', voiceURI: 'voice-a', lang: 'en-GB'};
  class Words { constructor(text) { this.text = text; } }
  const synth = {
    getVoices: () => [voice],
    speak: (u) => { window.said.push(u); },
    cancel: () => { window.cancelled = (window.cancelled || 0) + 1; },
    addEventListener: () => {}, removeEventListener: () => {},
  };
  Object.defineProperty(window, 'speechSynthesis', {value: synth, configurable: true});
  window.SpeechSynthesisUtterance = Words;
"""
EARS = """
  class Ears {
    start() { window.ears.push(this); setTimeout(() => this.onaudiostart?.(), 0); }
    stop() { this.onend?.(); }
    abort() { this.onerror?.({error: 'aborted'}); this.onend?.(); }
  }
  window.SpeechRecognition = Ears; window.webkitSpeechRecognition = Ears;
  window.hear = (...texts) => {
    const results = texts.map((t) => { const r = [{transcript: t}]; r.isFinal = true; return r; });
    window.ears.at(-1).onresult({results});
  };
"""
# A connection that never leaves the page: what the service would say is put in by `sketch`.
LINE = """
  window.lines = [];
  window.RTCPeerConnection = class {
    constructor() {
      this.iceGatheringState = 'complete'; this.signalingState = 'stable'; window.lines.push(this);
    }
    createDataChannel() { return (this.channel = {}); }
    addTrack() {}
    async createOffer() { return {type: 'offer', sdp: 'v=0 offer'}; }
    async setLocalDescription(d) { this.localDescription = d; }
    async setRemoteDescription(d) { this.answer = d.sdp; }
    close() { this.signalingState = 'closed'; }
  };
  window.sketch = (id, delta) => window.lines.at(-1).channel.onmessage({data: JSON.stringify(
    {type: 'conversation.item.input_audio_transcription.delta', item_id: id, delta})});
"""
DEAF = "delete window.SpeechRecognition; delete window.webkitSpeechRecognition;"


class Fake:
    def create(self, request):
        return {
            "content": [{"type": "text", "text": "# Today\n- An **easy** ride of one hour"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 900, "output_tokens": 40},
        }


@pytest.fixture
def base(runtime, monkeypatch):
    settings = replace(runtime.settings, server={"public_url": "https://server.example.ts.net"})
    rt = Runtime.open(settings)
    prefs.save(rt.settings.data_dir, {"language": "en"})
    runner_settings.set_api_key(rt, "sk-ant-api03-SYNTHETIC-speech-key")
    runner_settings.save(rt, {"enabled": True})
    fake = Fake()
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    with portal_server(create_portal_app(rt)) as url:
        yield url
    rt.close()


@pytest.fixture
def phone(base):
    chrome = require_browser()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        # A made-up microphone that is allowed: the recording is real, its sound a beep.
        fake = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]
        browser = playwright.chromium.launch(executable_path=chrome, headless=True, args=fake)

        def start(ears: str, width: int = 375):
            page = browser.new_context(
                viewport={"width": width, "height": 700}, is_mobile=True, has_touch=True
            ).new_page()
            page.add_init_script(VOICE + ears)
            page.add_init_script(axe_script())
            page.errors = []
            page.on("pageerror", lambda exc: page.errors.append(str(exc)))
            page.goto(f"{base}/#/coach/settings?open=speech")
            page.locator('[data-body="speech"] [name="on"]').wait_for()
            return page

        yield start
        browser.close()


def _shot(page, name: str) -> None:
    if folder := os.environ.get("PART_SHOT"):
        page.screenshot(path=f"{folder}/speech-{name}.png")


def _open(page):
    page.locator("header .chat-open").click()
    page.locator("#chat-input").wait_for()


def test_off_by_default_and_the_choices_hold_on_this_device(phone) -> None:
    page = phone(EARS, 320)
    box = page.locator('[data-body="speech"]')
    assert not box.locator('[name="on"]').is_checked()
    assert box.locator("select:enabled").count() == 0
    _open(page)
    assert page.locator(".chat-mic").count() == 1 and not page.locator(".chat-mic").is_visible()
    page.locator("[data-chat-close]").click()

    box.locator('[name="on"]').check()
    box.get_by_text("Saved on this device.").wait_for()
    box.locator('[name="voice"]').select_option("voice-a")
    box.locator('[name="pace"]').select_option("1.2")
    summary = page.locator('details[data-row="speech"] [data-summary]')
    assert summary.inner_text() == "Talk and read aloud"
    box.get_by_role("button", name="Hear an example").click()
    heard = page.evaluate("() => { const u = window.said.at(-1); return [u.voice.name, u.rate]; }")
    assert heard == ["Voice A", 1.2]
    page.evaluate("window.scrollTo(0, 0)")
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    box.scroll_into_view_if_needed()
    _shot(page, "settings")

    page.reload()
    box.locator('[name="on"]').wait_for()
    assert box.locator('[name="on"]').is_checked()
    assert box.locator('[name="pace"]').input_value() == "1.2"
    box.locator('[name="read"]').select_option("nobody")
    assert summary.inner_text() == "Talk, answers as text"
    assert not page.errors, page.errors


def test_a_spoken_question_is_written_sent_and_its_answer_read(phone) -> None:
    page = phone(EARS)
    page.locator('[data-body="speech"] [name="on"]').check()
    _open(page)
    field, mic = page.locator("#chat-input"), page.locator(".chat-mic")
    field.fill("Coach,")
    mic.click()
    page.get_by_text("I am listening…").wait_for()
    assert mic.get_attribute("aria-pressed") == "true"
    page.evaluate("window.hear('how do I', 'train today')")
    assert field.input_value() == "Coach, how do I train today"
    _shot(page, "listening")
    assert run_axe(page) == []
    mic.click()
    page.get_by_text("Check the text, then send it.").wait_for()
    assert mic.get_attribute("aria-pressed") == "false"
    # Nothing goes by itself: the words wait in the field, also after the window closed.
    assert page.locator(".chat-msg").count() == 0
    page.locator("[data-chat-close]").click()
    _open(page)
    assert field.input_value() == "Coach, how do I train today"

    page.locator("[data-chat-send]").click()
    stop = page.get_by_role("button", name="Stop reading")
    stop.wait_for()
    texts = page.evaluate("window.said.map((u) => u.text)")
    assert texts[-1] == "Today. An easy ride of one hour."
    _shot(page, "reading")
    assert run_axe(page) == []
    page.evaluate("window.said.at(-1).onend()")
    page.get_by_role("button", name="Read aloud").click()
    stop.click()
    page.get_by_role("button", name="Read aloud").wait_for()

    # A typed question is not read by itself, and closing the window ends the reading.
    field.fill("And tomorrow?")
    before = page.evaluate("window.said.length")
    page.locator("[data-chat-send]").click()
    page.get_by_role("button", name="Read aloud").nth(1).wait_for()
    assert page.evaluate("window.said.length") == before
    page.get_by_role("button", name="Read aloud").nth(1).click()
    stop.wait_for()
    page.locator("[data-chat-close]").click()
    page.wait_for_function("() => !document.querySelector('dialog.chat-dialog[open]')")
    cancelled = page.evaluate("window.cancelled")
    assert cancelled and stop.count() == 0
    assert not page.errors, page.errors


def test_typing_ends_the_listening_and_keeps_what_was_typed(phone) -> None:
    page = phone(EARS)
    page.locator('[data-body="speech"] [name="on"]').check()
    _open(page)
    field, mic = page.locator("#chat-input"), page.locator(".chat-mic")
    mic.click()
    page.evaluate("window.hear('my knee')")
    field.press_sequentially(" hurts")
    assert mic.get_attribute("aria-pressed") == "false"
    page.evaluate("window.hear('something else')")  # a late word changes nothing
    assert field.input_value() == "my knee hurts"
    mic.click()
    page.evaluate("window.ears.at(-1).onerror({error: 'not-allowed'})")
    page.get_by_text("The microphone is not allowed here.").wait_for()
    assert not page.errors, page.errors


def test_where_the_browser_cannot_listen_the_keyboard_is_named(phone) -> None:
    page = phone(DEAF)
    box = page.locator('[data-body="speech"]')
    assert "This browser cannot listen." in box.inner_text()
    box.locator('[name="on"]').check()
    assert box.locator('[name="listen"]').is_disabled()
    assert box.locator('[name="read"]').is_enabled()
    _open(page)
    page.locator(".chat-mic").click()
    page.get_by_text("use the microphone on your keyboard").first.wait_for()
    assert page.evaluate("document.activeElement.id") == "chat-input"
    assert not page.errors, page.errors


def _sound(seconds: float) -> str:
    out = io.BytesIO()
    with wave.open(out, "wb") as made:
        made.setnchannels(1)
        made.setsampwidth(2)
        made.setframerate(8000)
        made.writeframes(bytes(int(16000 * seconds)))
    return base64.b64encode(out.getvalue()).decode()


def test_the_paid_service_listens_and_reads(phone, monkeypatch) -> None:
    """On a phone whose browser can do neither: a key, the choice, a recording and a voice."""
    calls = []
    trouble = []

    def service(rt, path, **what):
        calls.append((path, what))
        if trouble:
            raise speech.SpeechError(*trouble)
        if path == "/audio/transcriptions":
            return {"text": "How do I train today?"}
        text = what["json"]["messages"][-1]["content"]
        return {"choices": [{"message": {"audio": {"data": _sound(1.5), "transcript": text}}}]}

    monkeypatch.setattr(speech, "post", service)
    page = phone(DEAF, 320)
    box = page.locator('[data-body="speech"]')
    box.locator('[name="on"]').check()
    assert box.locator('[name="listen"]').is_disabled()
    box.get_by_text("(paid): add a key below").first.wait_for(state="attached")
    box.get_by_role("button", name="Save key").click()
    box.get_by_text("Paste the key first.").wait_for()
    box.locator("#speech-key").fill("sk-SYNTHETIC-key")
    box.locator('[name="auto"]').uncheck()  # another choice does not lose what was typed
    box.locator('[name="auto"]').check()
    box.get_by_role("button", name="Save key").click()
    box.get_by_text("Key saved", exact=True).wait_for()
    assert box.locator("#speech-key").input_value() == ""
    box.locator('[name="listen"]').select_option("service")
    box.locator('[name="captionModel"]').select_option("off")
    box.locator('[name="read"]').select_option("service")
    box.locator('[name="serviceVoice"]').select_option("cedar")
    page.evaluate("window.scrollTo(0, 0)")
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    box.scroll_into_view_if_needed()
    _shot(page, "service")

    _open(page)
    field, mic = page.locator("#chat-input"), page.locator(".chat-mic")
    mic.click()
    page.get_by_text("I am listening…").wait_for()
    page.wait_for_timeout(600)
    mic.click()
    page.get_by_text("Check the text, then send it.").wait_for()
    assert field.input_value() == "How do I train today?"
    path, sent = calls[-1]
    assert path == "/audio/transcriptions" and len(sent["files"]["file"][1]) > 100

    page.locator("[data-chat-send]").click()
    stop = page.get_by_role("button", name="Stop reading")
    stop.wait_for()
    page.get_by_role("button", name="Read aloud").wait_for()  # it ends by itself
    path, sent = calls[-1]
    assert sent["json"]["messages"][-1]["content"] == "Today. An easy ride of one hour."
    assert sent["json"]["audio"]["voice"] == "cedar"
    page.get_by_role("button", name="Read aloud").click()
    stop.click()
    page.get_by_role("button", name="Read aloud").wait_for()

    trouble[:] = ["There is no credit left at the speech service.", "credit"]
    page.get_by_role("button", name="Read aloud").click()
    page.get_by_text("There is no credit left at the speech service.").wait_for()
    assert page.evaluate("window.said.length") == 0
    assert not page.errors, page.errors


def test_the_words_show_while_you_talk_and_the_model_is_yours(phone, monkeypatch) -> None:
    asked = []
    trouble = []

    def listen(rt, audio, kind, language, model=""):
        asked.append(model)
        if trouble:
            raise speech.SpeechError(*trouble)
        return "How do I train today?"

    monkeypatch.setattr(speech, "listen", listen)
    monkeypatch.setattr(speech, "captions", lambda rt, sdp, language, model="": "v=0 answer")
    monkeypatch.setattr(
        speech,
        "state",
        lambda rt: {
            "name": "Service A",
            "ready": True,
            "own_key": True,
            "coach_key": False,
            "voices": ["marin"],
        },
    )
    models = {"listen": ["model-a", "model-b"], "captions": ["model-c"], "read": ["model-d"]}
    recommended = {"listen": "model-a", "captions": "model-c", "read": "model-d"}
    monkeypatch.setattr(speech, "models", lambda rt: {"models": models, "recommended": recommended})
    page = phone(DEAF + LINE, 320)
    box = page.locator('[data-body="speech"]')
    box.locator('[name="on"]').check()
    box.locator('[name="listen"]').select_option("service")
    chosen = box.get_by_label("Model that writes down your words")
    assert chosen.locator("option").all_inner_texts() == ["Recommended (model-a)", "model-b"]
    chosen.select_option("model-b")
    page.evaluate("window.scrollTo(0, 0)")
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    chosen.scroll_into_view_if_needed()
    _shot(page, "models")

    _open(page)
    field, mic = page.locator("#chat-input"), page.locator(".chat-mic")
    mic.click()
    page.get_by_text("Tap the microphone again when you are done.").wait_for()
    page.wait_for_function("() => window.lines.at(-1)?.answer === 'v=0 answer'")
    page.evaluate(
        "() => { sketch('a', 'How do I'); sketch('a', ' trail'); sketch('b', 'to day'); }"
    )
    assert field.input_value() == "How do I trail to day"  # a first sketch, while he talks
    _shot(page, "words")
    mic.click()
    page.get_by_text("Check the text, then send it.").wait_for()
    assert field.input_value() == "How do I train today?"  # the recording is written out
    assert asked == ["model-b"]
    assert page.evaluate("window.lines.at(-1).signalingState") == "closed"

    # When the recording cannot be written out, what was already shown stays.
    trouble[:] = ["The speech service is too busy. Try again in a moment.", "busy"]
    field.fill("")
    mic.click()
    page.wait_for_function("() => window.lines.length === 2 && window.lines[1].answer")
    page.evaluate("sketch('c', 'My knee hurts')")
    mic.click()
    page.get_by_text("Check the text, then send it.").wait_for()
    assert field.input_value() == "My knee hurts"
    assert not page.errors, page.errors


# The service's side of a live conversation: `live(event)` says what it would send.
LIVE_LINE = """
  window.calls = [];
  window.RTCPeerConnection = class extends EventTarget {
    constructor() {
      super(); this.iceGatheringState = 'complete'; this.connectionState = 'new';
      window.calls.push(this); this.sent = [];
    }
    createDataChannel() {
      const channel = new EventTarget();
      channel.readyState = 'open';
      channel.send = (text) => this.sent.push(JSON.parse(text));
      return (this.channel = channel);
    }
    addTrack(track) {
      this.track = track;
      return {replaceTrack: async (next) => { this.track = next; }};
    }
    async createOffer() { return {type: 'offer', sdp: 'v=0 offer'}; }
    async setLocalDescription(d) { this.localDescription = d; }
    async setRemoteDescription(d) { this.answer = d.sdp; }
    close() { this.closed = true; }
  };
  window.live = (event) => window.calls.at(-1).channel.dispatchEvent(
    new MessageEvent('message', {data: JSON.stringify(event)}));
"""


def _talk(page, who: str, text: str) -> None:
    kind = f"session.{who}_transcript.delta"
    page.evaluate("(e) => window.live(e)", {"type": kind, "delta": text})


def _live_service(monkeypatch) -> list:
    started = []

    def post(rt, path, **what):
        started.append((path, what))
        return {"session": {"id": "live_1"}, "transport": {"sdp": "v=0 answer"}}

    monkeypatch.setattr(speech, "post", post)
    monkeypatch.setattr(speech, "hang_up", lambda rt, ident: started.append(("hang up", ident)))
    monkeypatch.setattr(speech, "_own_key", lambda rt: "sk-SYNTHETIC-key")
    models = {"listen": [], "captions": [], "read": [], "live": ["model-l", "model-m"]}
    monkeypatch.setattr(
        speech, "models", lambda rt: {"models": models, "recommended": {"live": "model-l"}}
    )
    return started


def test_a_live_conversation_shows_what_is_said_and_the_ai_coach_answers(phone, monkeypatch):
    started = _live_service(monkeypatch)
    page = phone(DEAF + LIVE_LINE, 320)
    box = page.locator('[data-body="speech"]')
    box.locator('[name="on"]').check()
    box.locator('[name="mode"]').select_option("live")
    box.get_by_label("Model that listens and talks").select_option("model-m")
    box.get_by_label("Maximum in dollars a month").fill("8")
    box.get_by_role("button", name="Save", exact=True).click()
    box.get_by_text("Saved.", exact=True).wait_for()
    assert box.get_by_label("Maximum in dollars a month").input_value() == "8"
    page.evaluate("window.scrollTo(0, 0)")
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    box.scroll_into_view_if_needed()
    _shot(page, "live-settings")

    _open(page)
    mic, panel = page.locator(".chat-mic"), page.locator(".chat-live")
    mic.click()
    page.wait_for_function("() => window.calls.at(-1)?.answer === 'v=0 answer'")
    assert started[0][0] == "/live/sessions"
    page.evaluate("window.live({type: 'session.started'})")
    panel.get_by_text("I am listening…").wait_for()
    _talk(page, "input", " How do I")
    _talk(page, "input", " train today?")
    panel.get_by_text("How do I train today?").wait_for()
    page.evaluate("window.live({type: 'session.delegation.created', delegation: {id: 'd1'}})")
    _talk(page, "output", " Let me look.")
    page.locator(".chat-msg").nth(1).get_by_text("ride of one hour").wait_for()
    page.wait_for_function(
        "() => window.calls[0].sent.some((e) => e.type === 'session.commentary.append')"
    )
    [told] = page.evaluate(
        "window.calls[0].sent.filter((e) => e.type === 'session.commentary.append')"
    )
    assert told["delegation_id"] == "d1"
    assert told["content"] == "Today. An easy ride of one hour."
    asked = page.locator(".chat-msg").first.inner_text()
    assert "How do I train today?" in asked
    _talk(page, "output", " An easy ride today, one hour.")
    lines = panel.locator(".chat-live-line").all_inner_texts()
    assert lines[0].endswith("How do I train today?") and len(lines) == 2
    _shot(page, "live")
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= 320

    panel.get_by_role("button", name="Microphone off").click()
    panel.get_by_text("Your microphone is off").wait_for()
    panel.get_by_role("button", name="End the conversation").click()
    page.wait_for_function("() => window.calls[0].sent.at(-1).type === 'session.close'")
    page.evaluate(
        "window.live({type: 'session.closed', reason: 'close_requested', usage: {seconds: 95}})"
    )
    panel.wait_for(state="detached")
    assert page.evaluate("window.calls[0].closed") is True
    assert mic.get_attribute("aria-pressed") == "false"
    page.wait_for_timeout(300)
    page.reload()
    page.get_by_text("Talked this month: 2 minutes").wait_for(state="attached")
    assert not page.errors, page.errors


def test_a_live_question_survives_late_words_a_double_hand_over_and_a_lost_stream(
    phone, monkeypatch
):
    started = _live_service(monkeypatch)
    page = phone(DEAF + LIVE_LINE)
    box = page.locator('[data-body="speech"]')
    box.locator('[name="on"]').check()
    box.locator('[name="mode"]').select_option("live")
    # The first answer's stream breaks for good: the chat is read again and has the answer.
    broken = []

    def stream(route):
        if broken:
            route.continue_()
        else:
            broken.append(1)
            page.wait_for_timeout(500)
            route.fulfill(status=502, body="")

    page.route("**/api/chat/messages/*/stream", stream)
    _open(page)
    page.locator(".chat-mic").click()
    page.wait_for_function("() => window.calls.at(-1)?.answer === 'v=0 answer'")
    page.evaluate("window.live({type: 'session.started'})")
    for ident in ("d1", "d2"):
        page.evaluate(
            "(id) => window.live({type: 'session.delegation.created', delegation: {id}})", ident
        )
    page.wait_for_timeout(1500)  # the words come long after the hand-over
    _talk(page, "input", " How do I train today?")
    sent = "window.calls[0].sent.filter((e) => e.type === 'session.{}.append')"
    page.wait_for_function(f"() => {sent.format('commentary')}.length === 1", timeout=15000)
    page.wait_for_function(f"() => {sent.format('thinking')}.length === 1")
    [told] = page.evaluate(sent.format("commentary"))
    [quiet] = page.evaluate(sent.format("thinking"))
    assert (told["delegation_id"], told["content"]) == ("d1", "Today. An easy ride of one hour.")
    assert (quiet["delegation_id"], quiet["content"]) == ("d2", "")
    assert page.locator(".chat-msg").count() == 2

    # Closing the chat ends the conversation, also when the service says nothing back.
    page.locator("[data-chat-close]").click()
    page.wait_for_function("() => window.calls[0].closed")
    for _ in range(50):  # the request to hang up is still on its way
        if started[-1] == ("hang up", "live_1"):
            break
        page.wait_for_timeout(100)
    assert started[-1] == ("hang up", "live_1")
    assert not page.errors, page.errors


# The clock and what the page thinks is visible, both to move by hand.
AWAY = """
  const real = Date.now.bind(Date);
  window.ahead = 0;
  Date.now = () => real() + window.ahead;
  let away = false;
  Object.defineProperty(document, 'hidden', {get: () => away});
  window.away = (now) => { away = now; document.dispatchEvent(new Event('visibilitychange')); };
"""


def _live(page, background: str | None = None):
    box = page.locator('[data-body="speech"]')
    box.locator('[name="on"]').check()
    box.locator('[name="mode"]').select_option("live")
    choice = box.locator('[name="background"]')
    if background is None:
        assert choice.input_value() == "5"
    else:
        choice.select_option(background)
        page.reload()
        assert choice.input_value() == background
    _open(page)
    page.locator(".chat-mic").click()
    page.wait_for_function("() => window.calls.at(-1)?.answer === 'v=0 answer'")
    page.evaluate("window.live({type: 'session.started'})")
    panel = page.locator(".chat-live")
    panel.get_by_text("I am listening…").wait_for()
    return panel


def _closes(page) -> int:
    return page.evaluate("window.calls[0].sent.filter((e) => e.type === 'session.close').length")


def _pass(page, seconds: int, *, words: bool) -> None:
    """Let time go by, with or without somebody talking."""
    page.evaluate("(s) => { window.ahead += s * 1000; }", seconds)
    if words:
        _talk(page, "input", " more")
    page.wait_for_timeout(1300)


def test_a_live_conversation_goes_on_in_the_background_as_long_as_you_chose(phone, monkeypatch):
    _live_service(monkeypatch)
    page = phone(DEAF + LIVE_LINE + AWAY)
    panel = _live(page)
    page.evaluate("window.away(true)")
    for _ in range(5):
        _pass(page, 55, words=True)
    assert _closes(page) == 0  # 4:35 of talking in the background
    _pass(page, 30, words=True)
    assert _closes(page) == 1
    page.evaluate("window.live({type: 'session.closed', reason: 'close_requested'})")
    page.get_by_text("The live conversation ended in the background.").wait_for()
    assert panel.count() == 0
    assert page.errors == []


def test_until_you_end_it_still_ends_after_a_minute_of_silence(phone, monkeypatch):
    _live_service(monkeypatch)
    page = phone(DEAF + LIVE_LINE + AWAY)
    _live(page, "")
    page.evaluate("window.away(true)")
    for _ in range(8):
        _pass(page, 55, words=True)
    assert _closes(page) == 0
    # The clock of a page nobody sees can stand still: it is over at the return.
    page.evaluate("window.ahead += 61000; window.away(false)")
    assert _closes(page) == 1
    assert page.errors == []


def test_a_microphone_the_device_took_is_shown_and_taken_back(phone, monkeypatch):
    started = _live_service(monkeypatch)
    page = phone(DEAF + LIVE_LINE + AWAY, 320)
    panel = _live(page)
    page.evaluate("window.first = window.calls[0].track; window.away(true)")
    page.evaluate("window.first.dispatchEvent(new Event('mute'))")
    panel.get_by_text("Your device paused the microphone").wait_for()
    button = panel.get_by_role("button", name="Turn the microphone on")
    assert button.get_attribute("aria-pressed") is None
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    _shot(page, "live-paused")
    page.evaluate("window.away(false)")
    panel.get_by_text("I am listening…").wait_for()
    page.wait_for_function("() => window.calls[0].track !== window.first")
    assert page.evaluate("window.calls[0].track.readyState") == "live"
    assert page.evaluate("window.first.readyState") == "ended"
    # By hand, when the device keeps it: first refused, then given.
    page.evaluate(
        """() => { const devices = navigator.mediaDevices, ask = devices.getUserMedia.bind(devices);
        let refused = false;
        devices.getUserMedia = async (what) => {
          if (refused) return ask(what);
          refused = true;
          throw new Error('busy');
        };
        window.calls[0].track.dispatchEvent(new Event('ended')); }"""
    )
    button.click()
    panel.get_by_text("The microphone did not come back.").wait_for()
    button.click()
    panel.get_by_text("I am listening…").wait_for()
    assert [path for path, _ in started].count("/live/sessions") == 1  # still the same one
    assert page.errors == []


def test_an_app_on_the_home_screen_says_what_a_phone_can_do(phone, monkeypatch):
    _live_service(monkeypatch)
    page = phone(DEAF + "Object.defineProperty(navigator, 'standalone', {value: true});", 320)
    box = page.locator('[data-body="speech"]')
    box.locator('[name="on"]').check()
    box.locator('[name="mode"]').select_option("live")
    box.get_by_text("You opened VibeSynergy from the home screen.").wait_for()
    assert run_axe(page) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    box.locator('[name="background"]').scroll_into_view_if_needed()
    _shot(page, "live-home-screen")
