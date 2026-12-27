"""A live conversation (#1048): what goes to the service, its monthly maximum, and that a spoken
yes publishes nothing."""

import pytest
from fastapi.testclient import TestClient

from vibesynergy.coach_runner import chat, chat_publish, speech, speech_live
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q

WRITE = {"x-vibesynergy": "portal"}


@pytest.fixture
def client(runtime):
    return TestClient(create_portal_app(runtime), base_url="http://localhost")


@pytest.fixture
def sent(monkeypatch):
    out = []

    def post(rt, path, **what):
        out.append((path, what["json"]))
        return {"session": {"id": f"live_{len(out)}"}, "transport": {"sdp": "v=0 answer"}}

    monkeypatch.setattr(speech, "post", post)
    return out


def test_the_ai_coach_thinks_and_the_service_only_talks(client, runtime, sent):
    session = chat_q.main_session(runtime.engine)
    chat_q.start_message(runtime.engine, session["id"], "Mijn vraag van gisteren", None)
    offer = {"sdp": "v=0 offer", "language": "nl", "voice": "cedar", "model": "gpt-audio-1.5"}
    reply = client.post("/api/speech/live", json=offer, headers=WRITE).json()["data"]
    assert (reply["id"], reply["sdp"]) == ("live_1", "v=0 answer")
    path, body = sent[0]
    made = body["session"]
    assert path == "/live/sessions" and body["transport"] == {"type": "webrtc", "sdp": "v=0 offer"}
    assert made["model"] == speech.LIVE_MODEL  # the asked model cannot do this
    assert made["delegation"] == {"type": "client"} and made["store"] is False
    assert "Speak Dutch" in made["instructions"]
    assert made["input"][0]["content"][0]["text"] == "Mijn vraag van gisteren"
    assert "idle_timeout_s" not in made  # a slow answer must still be told
    wrong = client.post("/api/speech/live", json={**offer, "session_id": 999}, headers=WRITE)
    assert (wrong.status_code, len(sent)) == (404, 1)


def test_the_monthly_maximum_stops_a_new_conversation(client, sent, monkeypatch):
    offer = {"sdp": "v=0 offer"}

    def cap(**what):
        return client.post("/api/speech/live/cap", json=what, headers=WRITE)

    def used(ident, seconds):
        body = {"id": ident, "seconds": seconds}
        return client.post("/api/speech/live/used", json=body, headers=WRITE).json()["data"]

    assert cap(on=True, usd=1).json()["data"]["left_s"] == 1200
    assert client.post("/api/speech/live", json=offer, headers=WRITE).json()["data"]["left_s"] == (
        1200 - speech_live.FIRST_S
    )
    assert used("live_1", 600)["usd"] == 0.5
    assert used("live_1", 20)["seconds"] == 600  # it never goes down
    assert used("someone_else", 900)["seconds"] == 600
    assert used("live_1", 1300)["left_s"] == 0
    refused = client.post("/api/speech/live", json=offer, headers=WRITE)
    assert (refused.status_code, refused.json()["code"], len(sent)) == (409, "cap", 1)
    assert cap(on=True, usd=0).status_code == 400
    assert cap(on=False).json()["data"]["left_s"] is None
    assert client.post("/api/speech/live", json=offer, headers=WRITE).status_code == 200
    monkeypatch.setattr(speech_live, "_month", lambda rt: "2030-01")
    assert client.get("/api/speech").json()["data"]["live"]["seconds"] == 0


def test_the_voice_starts_without_lab_results_and_with_short_texts(runtime, monkeypatch):
    lab = [{"tool": chat_q.LAB_RESULTS, "ok": True}]
    said = [
        {"role": "assistant", "status": "done", "text": "Ferritine 1", "tools": lab},
        {"role": "assistant", "status": "running", "text": "Half", "tools": None},
        {"role": "user", "status": "done", "text": "x" * 5000, "tools": None},
    ]
    monkeypatch.setattr(chat_q, "page", lambda *a, **k: {"messages": said})
    [only] = speech_live._history(runtime, 1)
    assert only["content"][0]["text"] == "x" * speech_live.HISTORY_CHARS


def test_a_page_that_just_leaves_has_its_conversation_ended(client, sent, monkeypatch):
    ended = []

    def hang_up(rt, session):
        ended.append(session)
        raise speech.SpeechError("The speech service could not do this.", "refused")

    monkeypatch.setattr(speech, "hang_up", hang_up)
    client.post("/api/speech/live", json={"sdp": "v=0 offer"}, headers=WRITE)
    for ident in ("live_1", "../other"):
        body = {"id": ident, "seconds": 20, "hang_up": True}
        assert client.post("/api/speech/live/used", json=body, headers=WRITE).status_code == 200
    assert ended == ["live_1"]


def test_a_spoken_message_is_marked_and_its_yes_publishes_nothing(runtime):
    from datetime import date

    page = {"hash": "#/", "title": "Vandaag", "spoken": "live"}
    session = chat_q.main_session(runtime.engine)
    user = chat_q.start_message(runtime.engine, session["id"], "Ja, zet maar op Strava", page)
    assert user["page"]["spoken"] == "live"
    assert "live gesprek" in chat.now_lines(runtime, date(2026, 1, 5), user["page"])
    assert "live gesprek" not in chat.now_lines(runtime, date(2026, 1, 5), {"hash": "#/"})
    assert chat_publish.refusal(runtime, session["id"], user, {}) == chat_publish.SPOKEN
