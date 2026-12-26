"""Known parts the app shows by itself in the chat (#1053): no model, kept in the conversation,
and only for a message that asks for that part and nothing else."""

import pytest
from fastapi.testclient import TestClient
from test_chat import FakeModel, enable, said
from test_chat_functions import freeze

from vibesynergy.coach_runner import chat, chat_known
from vibesynergy.portal import prefs
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q

HEADERS = {"x-vibesynergy": "portal"}


@pytest.mark.parametrize(
    ("text", "known"),
    [
        ("Toon mijn week", "week"),
        ("laat me mijn week zien.", "week"),
        ("Mijn week", "week"),
        ("Show me my month", "month"),
        ("Laat de maandkalender zien", "month"),
        ("toon volgende week", "next_week"),
        ("Laat mijn slaap zien", "sleep"),
        ("Kun je mijn herstel tonen?", "recovery"),
        ("Toon mijn laatste activiteiten", "activities"),
        ("show today's workout", "today"),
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
