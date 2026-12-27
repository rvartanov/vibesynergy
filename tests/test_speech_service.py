"""The paid speech service (#1047): what goes to it, what comes back, and that its key stays."""

import base64

import pytest
import requests
from fastapi.testclient import TestClient

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner import speech
from vibesynergy.portal.app import create_portal_app

KEY = "sk-SYNTHETIC-speech-key"
WRITE = {"x-vibesynergy": "portal"}


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self.body = status, body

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
