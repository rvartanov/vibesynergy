"""The paid speech service (#1047): what goes to it, what comes back, and that its key stays."""

import base64

import pytest
import requests
from fastapi.testclient import TestClient

from vibesynergy.coach_runner import catalog, speech
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.portal.app import create_portal_app

KEY = "sk-SYNTHETIC-speech-key"
WRITE = {"x-vibesynergy": "portal"}


class Reply:
    def __init__(self, status=200, body=None, text=""):
        self.status_code, self.body, self.text = status, body, text

    def json(self):
        if self.body is None:
            raise ValueError
        return self.body


@pytest.fixture
def service(monkeypatch):
    calls = []

    class Service:
        reply = Reply()

        def post(self, url, **what):
            calls.append((url, what))
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply

    made = Service()
    made.calls = calls
    monkeypatch.setattr(requests, "post", made.post)
    return made


@pytest.fixture
def client(runtime):
    return TestClient(create_portal_app(runtime), base_url="http://localhost")


def spoken(text):
    audio = {"data": base64.b64encode(b"mp3").decode(), "transcript": text}
    return Reply(body={"choices": [{"message": {"audio": audio}}]})


def test_the_key_is_kept_and_never_given_back(client, runtime):
    assert client.get("/api/speech").json()["data"]["ready"] is False
    assert client.post("/api/speech/key", json={"value": "hello"}, headers=WRITE).status_code == 400
    assert client.post("/api/speech/key", json={"value": KEY}).status_code == 403
    saved = client.post("/api/speech/key", json={"value": KEY}, headers=WRITE)
    assert saved.json()["data"]["own_key"] is True and KEY not in saved.text
    # A key for speech changes nothing for the AI coach: no model may start to run on it.
    assert runner_settings.api_key(runtime, "openai") is None
    assert not runner_settings.load(runtime).api_key_set
    assert client.post("/api/speech/key/clear", headers=WRITE).json()["data"]["ready"] is False
    runner_settings.set_api_key(runtime, KEY, provider="openai")
    assert client.get("/api/speech").json()["data"]["ready"] is True


def test_a_recording_becomes_text(client, runtime, service):
    url = "/api/speech/listen?language=nl"
    sound = {**WRITE, "content-type": "audio/webm;codecs=opus"}
    assert client.post(url, content=b"sound", headers=sound).json()["code"] == "no_key"
    speech.set_key(runtime, KEY)
    service.reply = Reply(body={"text": " Hoe train ik vandaag? "})
    assert client.post(url, content=b"sound", headers=sound).json()["data"] == {
        "text": "Hoe train ik vandaag?"
    }
    address, sent = service.calls[-1]
    assert address == "https://api.openai.com/v1/audio/transcriptions"
    assert sent["files"]["file"] == ("speech.webm", b"sound", "audio/webm")
    assert sent["data"]["languages[]"] == "nl" and sent["allow_redirects"] is False
    done = len(service.calls)
    wrong = client.post(url, content=b"x", headers={**WRITE, "content-type": "text/plain"})
    assert wrong.json()["code"] == "format"
    assert client.post(url, content=b"", headers=sound).json()["data"] == {"text": ""}
    assert len(service.calls) == done


def test_a_long_recording_is_refused_before_it_goes_out(client, runtime, service, monkeypatch):
    speech.set_key(runtime, KEY)
    monkeypatch.setattr(speech, "MAX_AUDIO", 3)
    sound = {**WRITE, "content-type": "audio/mp4"}
    reply = client.post("/api/speech/listen", content=b"four", headers=sound)
    assert (reply.status_code, service.calls) == (413, [])


def test_text_becomes_sound_and_only_that_text(client, runtime, service):
    speech.set_key(runtime, KEY)
    asked = {"text": "Rustig fietsen, 60 minuten.", "voice": "cedar", "language": "nl"}
    service.reply = spoken("Rustig fietsen, zestig minuten.")
    reply = client.post("/api/speech/read", json=asked, headers=WRITE)
    assert (reply.content, reply.headers["content-type"]) == (b"mp3", "audio/mpeg")
    sent = service.calls[-1][1]["json"]
    assert sent["audio"] == {"voice": "cedar", "format": "mp3"} and sent["store"] is False
    assert sent["messages"][-1]["content"] == asked["text"]
    # A voice that answers instead of reads is not passed on as the AI coach.
    service.reply = spoken("Sure, what would you like to know about cycling today?")
    assert client.post("/api/speech/read", json=asked, headers=WRITE).json()["code"] == (
        "other_words"
    )
    service.reply = Reply(body={"choices": []})
    assert client.post("/api/speech/read", json=asked, headers=WRITE).json()["code"] == "empty"


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (Reply(401, {"error": {"message": f"Incorrect API key {KEY}"}}), "key"),
        (Reply(429, {"error": {"type": "insufficient_quota"}}), "credit"),
        (Reply(429, {"error": {"code": "slow_down"}}), "busy"),
        (Reply(503), "busy"),
        (Reply(400, {"error": "x"}), "refused"),
        (requests.ConnectionError(KEY), "unreachable"),
    ],
)
def test_a_refusal_is_a_plain_sentence_without_the_key(client, runtime, service, reply, code):
    speech.set_key(runtime, KEY)
    service.reply = reply
    given = client.post("/api/speech/read", json={"text": "Rust."}, headers=WRITE)
    assert (given.status_code, given.json()["code"]) == (502, code)
    assert KEY not in given.text


def test_the_words_during_the_talking_come_over_a_connection_of_their_own(
    client, runtime, service, monkeypatch
):
    speech.set_key(runtime, KEY)
    replies = [Reply(body={"value": "ek_SHORT"}), Reply(201, text="v=0 answer")]

    def post(url, **what):
        service.calls.append((url, what))
        return replies.pop(0)

    monkeypatch.setattr(requests, "post", post)
    offer = {"sdp": "v=0 offer", "language": "nl"}
    reply = client.post("/api/speech/captions", json=offer, headers=WRITE)
    assert reply.json() == {"data": {"sdp": "v=0 answer"}}  # neither key goes to the browser
    (first, made), (second, call) = service.calls
    assert first == "https://api.openai.com/v1/realtime/client_secrets"
    heard = made["json"]["session"]["audio"]["input"]["transcription"]
    assert (heard["model"], heard["languages"]) == (speech.CAPTION_MODEL, ["nl"])
    assert second == "https://api.openai.com/v1/realtime/calls" and call["data"] == b"v=0 offer"
    assert call["headers"]["Authorization"] == "Bearer ek_SHORT"
    big = {"sdp": "x" * (speech.MAX_SDP + 1)}
    assert client.post("/api/speech/captions", json=big, headers=WRITE).status_code == 400
    assert len(service.calls) == 2


def test_the_athlete_chooses_the_model_per_kind_of_work(client, runtime, service, monkeypatch):
    rows = [
        ("gpt-transcribe", 5),
        ("gpt-4o-transcribe", 3),
        ("gpt-4o-transcribe-diarize", 3),
        ("gpt-4o-mini-transcribe-2025-03-20", 2),
        ("whisper-1", 1),
        ("gpt-live-transcribe", 6),
        ("gpt-realtime-whisper", 4),
        ("gpt-audio-1.5", 4),
        ("gpt-audio-mini", 2),
        ("gpt-live-1.2", 7),
        ("text-model-a", 9),
    ]
    listed = {"data": [{"id": name, "created": at} for name, at in rows]}
    monkeypatch.setattr(catalog, "_get_json", lambda url, headers: listed)
    assert client.get("/api/speech/models").json()["code"] == "no_key"
    speech.set_key(runtime, KEY)
    found = client.get("/api/speech/models").json()["data"]
    assert found["models"]["listen"] == ["gpt-transcribe", "gpt-4o-transcribe", "whisper-1"]
    assert found["models"]["captions"] == ["gpt-live-transcribe", "gpt-realtime-whisper"]
    assert found["models"]["read"] == ["gpt-audio-1.5", "gpt-audio-mini"]
    assert found["recommended"]["listen"] == "gpt-transcribe"

    service.reply = Reply(body={"text": "Hoi"})
    sound = {**WRITE, "content-type": "audio/mp4"}
    client.post("/api/speech/listen?language=nl&model=whisper-1", content=b"x", headers=sound)
    sent = service.calls[-1][1]["data"]
    assert (sent["model"], sent["language"]) == ("whisper-1", "nl") and "languages[]" not in sent
    client.post("/api/speech/listen?model=text-model-a", content=b"x", headers=sound)
    assert service.calls[-1][1]["data"]["model"] == speech.LISTEN_MODEL  # it cannot listen
    service.reply = spoken("Rust.")
    asked = {"text": "Rust.", "model": "gpt-audio-mini"}
    client.post("/api/speech/read", json=asked, headers=WRITE)
    assert service.calls[-1][1]["json"]["model"] == "gpt-audio-mini"


def test_a_refusal_is_logged_without_the_key_or_the_words(client, runtime, service, caplog):
    speech.set_key(runtime, KEY)
    service.reply = Reply(400, {"error": {"message": f"{KEY} said Rust."}})
    client.post("/api/speech/read", json={"text": "Rust."}, headers=WRITE)
    [line] = [r.getMessage() for r in caplog.records if "speech" in r.getMessage()]
    assert "400" in line and KEY not in line and "Rust" not in line
