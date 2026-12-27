"""A live conversation (#1048): what goes to the service, its monthly maximum, and that a spoken
yes publishes nothing."""

import time

import pytest
from fastapi.testclient import TestClient

from vibesynergy.coach_runner import chat, chat_publish, speech, speech_live
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q

WRITE = {"x-vibesynergy": "portal"}


@pytest.fixture(autouse=True)
def real_watch(monkeypatch):
    """The last moments are looked at by hand here, but for the test that asks for the real one."""
    real = speech_live._watch
    monkeypatch.setattr(speech_live, "_watch", lambda rt: None)
    return real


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


@pytest.fixture
def moment(monkeypatch):
    """The clock, to move by hand, and the conversations the server ended."""

    class Moment:
        now = time.time()
        ended: list[str] = []  # noqa: RUF012
        problem: speech.SpeechError | None = None

    out = Moment()
    out.ended = []

    def hang_up(rt, session):
        out.ended.append(session)
        if out.problem:
            raise out.problem

    monkeypatch.setattr(speech_live.time, "time", lambda: out.now)
    monkeypatch.setattr(speech, "hang_up", hang_up)
    return out


def _start(client) -> None:
    client.post("/api/speech/live", json={"sdp": "v=0 offer"}, headers=WRITE)


def _report(client, seconds: int, **more) -> dict:
    body = {"id": "live_1", "seconds": seconds, **more}
    return client.post("/api/speech/live/used", json=body, headers=WRITE).json()["data"]


def test_a_page_that_falls_silent_has_its_conversation_ended_here(client, runtime, sent, moment):
    _start(client)
    moment.now += 60
    _report(client, 60, stop_in=60)
    moment.now += 60 + speech_live.LATE_S - 1
    speech_live.overdue(runtime)
    assert moment.ended == []
    moment.now += 1
    speech_live.overdue(runtime)
    assert moment.ended == ["live_1"]
    assert speech_live.state(runtime)["seconds"] == 150  # what it really lasted
    moment.now += 3600
    speech_live.overdue(runtime)
    assert moment.ended == ["live_1"]


def test_a_page_never_moves_the_end_past_the_monthly_maximum(client, runtime, sent, moment):
    client.post("/api/speech/live/cap", json={"on": True, "usd": 1}, headers=WRITE)
    _start(client)
    _report(client, 1190, stop_in=86_400)
    moment.now += 10
    speech_live.overdue(runtime)
    assert moment.ended == ["live_1"]


def test_without_a_maximum_a_far_end_is_still_near(client, runtime, sent, moment):
    client.post("/api/speech/live/cap", json={"on": False}, headers=WRITE)
    _start(client)
    _report(client, 20, stop_in=86_400)
    moment.now += speech_live.MAX_WAIT_S + speech_live.LATE_S
    speech_live.overdue(runtime)
    assert moment.ended == ["live_1"]


def test_one_that_said_goodbye_is_left_alone_and_a_failed_end_is_tried_again(
    client, runtime, sent, moment
):
    _start(client)
    moment.problem = speech.SpeechError("The speech service could not be reached.", "unreachable")
    _report(client, 20, hang_up=True)
    assert moment.ended == ["live_1"]
    moment.now += speech_live.RETRY_S
    moment.problem = None
    speech_live.overdue(runtime)
    assert moment.ended == ["live_1"] * 2
    client.post("/api/speech/live", json={"sdp": "v=0 offer"}, headers=WRITE)
    body = {"id": "live_2", "seconds": 30, "over": True, "stop_in": 40}
    client.post("/api/speech/live/used", json=body, headers=WRITE)
    moment.now += 3600
    speech_live.overdue(runtime)
    assert moment.ended == ["live_1"] * 2


def test_a_restart_and_a_new_month_forget_no_open_conversation(
    client, runtime, sent, moment, monkeypatch
):
    _start(client)
    moment.now += 3600
    speech_live.resume(runtime)
    speech_live.overdue(runtime)
    assert moment.ended == []  # its page can still report
    monkeypatch.setattr(speech_live, "_month", lambda rt: "2030-01")
    moment.now += speech_live.REPORT_S
    speech_live.overdue(runtime)
    assert moment.ended == ["live_1"]


def test_the_last_moment_is_kept_by_itself(runtime, sent, monkeypatch, real_watch):
    ended = []
    monkeypatch.setattr(speech, "hang_up", lambda rt, session: ended.append(session))
    monkeypatch.setattr(speech_live, "REPORT_S", 0.2)
    monkeypatch.setattr(speech_live, "LOOK_S", 0.05)
    monkeypatch.setattr(speech_live, "_watch", real_watch)
    for wanted in (["live_1"], ["live_1", "live_2"]):  # and once more after it was idle
        speech_live.start(runtime, "v=0 offer")
        until = time.time() + 10
        while (ended != wanted or speech_live._watched) and time.time() < until:
            time.sleep(0.02)
        assert ended == wanted and not speech_live._watched
