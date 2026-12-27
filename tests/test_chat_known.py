"""Known parts the app shows by itself in the chat (#1053): no model, kept in the conversation,
and only for a message that asks for that part and nothing else."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_activity_efforts import _run
from test_chat import DAY, NOW, FakeModel, enable, said
from test_chat_functions import freeze
from test_sleep_check import _other_night

from vibesynergy.coach_runner import chat, chat_known
from vibesynergy.derive import unify
from vibesynergy.model import Activity
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal import chat_api, prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q

HEADERS = {"x-vibesynergy": "portal"}


@pytest.mark.parametrize(
    ("text", "known"),
    [
        ("Toon mijn week", "week"),
        ("Wat staat er vandaag op mijn schema?", "today"),
        ("wat staat er morgen gepland", "tomorrow"),
        ("Wat heb ik deze week gepland?", "week"),
        ("Hoe ziet mijn week eruit?", "week"),
        ("Hoe ziet volgende week eruit?", "next_week"),
        ("What\u2019s planned for tomorrow?", "tomorrow"),
        ("What does my week look like?", "week"),
        ("What does next week look like?", "next_week"),
        ("Wat staat er morgen op mijn schema en hoe bereid ik me voor?", None),
        ("Wat heb ik vandaag nodig?", None),
        ("Hoe ziet mijn week eruit als ik ziek ben?", None),
        ("laat me mijn week zien.", "week"),
        ("Mijn week", "week"),
        ("Show me my month", "month"),
        ("Laat de maandkalender zien", "month"),
        ("toon volgende week", "next_week"),
        ("Laat mijn slaap zien", "sleep"),
        ("Kun je mijn herstel tonen?", "recovery"),
        ("Toon mijn laatste activiteiten", "activities"),
        ("show today's workout", "today"),
        ("Toon mijn laatste training", "last_activity"),
        ("Laat mijn laatste nacht zien", "last_night"),
        ("Open mijn check-in", "checkin"),
        ("Gewicht invoeren", "measurement"),
        ("Voer mijn bloeddruk in", "measurement"),
        ("Log my weight", "measurement"),
        ("Voeg een activiteit toe", "add_activity"),
        ("Add an activity.", "add_activity"),
        ("Toon mijn schoenen", "gear"),
        ("Toon mijn zones", "zones"),
        ("Show my zones", "zones"),
        ("Toon de eerste stappen", "setup"),
        ("Mijn zones", None),
        ("Laat mijn labuitslagen zien", "lab"),
        ("Toon mijn vorm", "form"),
        ("Show my best efforts", "bests"),
        ("Laat mijn voortgang zien", "progress"),
        ("Toon mijn wedstrijden", "events"),
        ("Mijn vorm", None),
        ("Mijn gewicht", None),
        ("Moet ik mijn gewicht invoeren?", None),
        ("Hoe was mijn laatste training?", None),
        ("Mijn laatste training", None),
        ("My last workout.", None),
        ("Mijn nacht", None),
        # These can be an answer to a question, or ask for more than showing.
        ("Morgen", None),
        ("Deze week", None),
        ("week", None),
        ("Mijn week was zwaar", None),
        ("Toon mijn week en maak hem lichter", None),
        ("Hoe was mijn slaap?", None),
        ("", None),
    ],
)
def test_only_a_plain_request_is_known(text, known):
    assert chat_known.asked(text) == known


@pytest.fixture
def client(runtime, monkeypatch):
    freeze(monkeypatch)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)

    def never(*args, **kwargs):
        raise AssertionError("a model turn started")

    monkeypatch.setattr(chat, "turn", never)
    return TestClient(create_portal_app(runtime), base_url="http://127.0.0.1")


def _send(client, **body):
    return client.post("/api/chat/messages", json=body, headers=HEADERS)


@pytest.mark.parametrize(
    "body", [{"text": "Hoe ziet mijn week eruit?", "show": "week"}, {"text": "Toon mijn week"}]
)
def test_the_app_answers_without_a_model(client, runtime, body):
    data = _send(client, **body).json()["data"]
    assert data["message"]["text"] == body["text"]
    answer = data["answer"]
    assert (answer["status"], answer["text"], answer["cost_usd"]) == (
        chat_q.DONE,
        "Dit is je week.",
        None,
    )
    (item,) = answer["tools"]
    assert item["app"] and item["result"]["part"] == "week"
    kept = client.get("/api/chat/messages").json()["data"]["messages"]
    assert [m["id"] for m in kept[-2:]] == [data["message"]["id"], answer["id"]]


def test_the_line_is_in_the_language_of_the_page(client, runtime):
    """The page follows the browser when no language is chosen; it says which one it shows."""
    prefs.save(runtime.settings.data_dir, {"language": "auto"})
    body = {"text": "Mijn week"}
    for lang, line in (("nl", "Dit is je week."), ("en", "This is your week.")):
        reply = client.post(f"/api/chat/messages?lang={lang}", json=body, headers=HEADERS)
        assert reply.json()["data"]["answer"]["text"] == line


def test_an_unknown_part_is_refused_and_keeps_nothing(client):
    assert _send(client, text="Toon iets", show="made-up").status_code == 400
    assert client.get("/api/chat/messages").json()["data"]["messages"] == []


def test_nothing_measured_goes_to_the_coach(runtime, monkeypatch):
    freeze(monkeypatch)
    enable(runtime)
    sent = []
    row = {"id": 1}
    monkeypatch.setattr(chat, "send", lambda *a, **k: sent.append(a[1]) or (row, row))
    monkeypatch.setattr(chat_q, "views", lambda engine, rows: rows)
    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1")
    assert _send(client, text="How did I sleep?", show="sleep").status_code == 200
    assert sent == ["How did I sleep?"]


def test_the_coach_knows_what_was_shown(runtime, monkeypatch):
    freeze(monkeypatch)
    prefs.save(runtime.settings.data_dir, {"language": "nl"})
    enable(runtime)
    client = TestClient(create_portal_app(runtime), base_url="http://127.0.0.1")
    _send(client, text="Toon mijn week")
    fake = FakeModel(said("Rustige week."))
    chat.send(runtime, "Wat zegt dit?", client=fake, background=False)
    assert "Dit is je week." in str(fake.requests[0]["messages"])


def test_one_activity_a_night_and_the_check_in(client, runtime, monkeypatch):
    """Without an activity or a night there is nothing to draw: that goes to the AI coach."""
    monkeypatch.setattr(chat_api, "utc_now", lambda: NOW)
    sent = []
    row = {"id": 1}
    with monkeypatch.context() as patch:
        patch.setattr(chat, "send", lambda *a, **k: sent.append(a[1]) or (row, row))
        patch.setattr(chat_q, "views", lambda engine, rows: rows)
        for text in ("Toon mijn laatste training", "Toon mijn laatste nacht"):
            assert _send(client, text=text).status_code == 200
    assert len(sent) == 2

    _run(runtime, "run-1", "running", hr=[140.0] * 600)
    _other_night(runtime, DAY)
    shown = [
        _send(client, text=text).json()["data"]["answer"]["tools"][0]["result"]
        for text in (
            "Toon mijn laatste training",
            "Toon mijn laatste nacht",
            "Toon mijn check-in",
        )
    ]
    assert shown == [
        {"kind": "part", "part": "activity", "id": shown[0]["id"]},
        {"kind": "part", "part": "night", "date": str(DAY)},
        {"kind": "part", "part": "checkin", "date": str(DAY)},
    ]
    assert client.get("/api/activity", params={"id": shown[0]["id"]}).status_code == 200


def test_the_last_activity_is_the_whole_multisport(runtime) -> None:
    """Its last leg starts later, and is not what the athlete calls the last activity."""
    start = datetime(2030, 3, 3, 9, 0, tzinfo=UTC)
    stored = runtime.raw.put(
        source="garmin", dataset="t", item_key="ms", payload=b"x", content_type="text/plain"
    )
    legs = [
        ("ride", "cycling", start, 3600.0),
        ("brick", "multi_sport", start, 4800.0),
        ("run", "running", start + timedelta(minutes=61), 1100.0),
    ]
    with runtime.engine.begin() as conn:
        write_records(
            conn,
            [Activity(i, at, at.date(), sport, elapsed_s=s) for i, sport, at, s in legs],
            source="garmin",
            raw_item_id=stored.id,
        )
    unify.rebuild(runtime.engine)
    assert chat_known._args(runtime.engine, "last_activity", DAY)[1]["id"] == "garmin:brick"
