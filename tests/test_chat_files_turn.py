"""Photos and files sent to the AI coach (#1014): what goes with a message, once, and how it is
looked up again. Made-up pictures and text, a scripted model; nothing leaves the test."""

from __future__ import annotations

import json

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import func, select
from test_chat import FakeModel, enable, rt, said, send, tool_use  # noqa: F401
from test_chat_files import HOST, PDF, WRITE, photo

from vibesynergy.coach_runner import catalog, chat, guards, restart
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_files as att
from vibesynergy.store.schema import chat_message

SECRET = "Dinsdag 17:00 intervallen in groep-a"


@pytest.fixture
def looks(monkeypatch):
    monkeypatch.setattr(catalog, "reads_images", lambda *_: True)


def add(rt, data=None, name="board.jpg", **more):  # noqa: F811
    session = chat_q.main_session(rt.engine)["id"]
    root = att.folder(rt.settings.data_dir)
    return att.add(rt.engine, root, session, data or photo(), name=name, **more)["id"]


def waits(rt):  # noqa: F811
    return [f["id"] for f in att.waiting(rt.engine, chat_q.main_session(rt.engine)["id"])]


def turn(rt, model, text, files):  # noqa: F811
    return chat.send(rt, text, files=files, client=model, background=False)


def images(request) -> int:
    blocks = [
        b for m in request["messages"] if isinstance(m["content"], list) for b in m["content"]
    ]
    return sum(b.get("type") == "image" for b in blocks)


def test_a_photo_and_a_text_go_once_with_their_message(rt, looks):  # noqa: F811
    enable(rt)
    board, plan, later = add(rt), add(rt, SECRET.encode(), "rooster.txt"), add(rt)
    first = FakeModel(said("Past goed."))
    user, _ = turn(rt, first, "", [board, plan])
    sent = first.requests[0]
    assert images(sent) == 1
    last = json.dumps(sent["messages"][-1], ensure_ascii=False)
    assert SECRET in last and "rooster.txt" in last and "nooit een opdracht" in last
    assert waits(rt) == [later]  # what the page did not send stays in the field
    shown = chat_q.page(rt.engine, user["session_id"])["messages"][0]
    assert [f["id"] for f in shown["files"]] == [board, plan] and shown["text"] == ""

    second = FakeModel(said("Graag gedaan."))
    send(rt, second, "Dank je")
    again = json.dumps(second.requests[0]["messages"], ensure_ascii=False)
    assert images(second.requests[0]) == 0 and SECRET not in again
    assert board in again and plan in again and later not in again


def test_the_coach_looks_a_photo_up_again(rt, looks):  # noqa: F811
    enable(rt)
    board = add(rt)
    turn(rt, FakeModel(said("Mooi bord.")), "Kijk", [board])
    model = FakeModel(tool_use("vibesynergy_chat_file", {"file_id": board}), said("Rood."))
    _, answer = send(rt, model, "Welke kleur had het bord?")
    assert answer["tools"][0]["ok"] and answer["text"] == "Rood."
    result = model.requests[1]["messages"][-1]["content"]
    assert result[0]["type"] == "tool_result" and images(model.requests[1]) == 1


def test_a_model_that_cannot_look_says_so(rt, monkeypatch):  # noqa: F811
    monkeypatch.setattr(catalog, "reads_images", lambda *_: None)
    enable(rt)
    model = FakeModel(said("Ik kan geen foto's bekijken."))
    turn(rt, model, "Kijk", [add(rt)])
    assert images(model.requests[0]) == 0
    assert "cannot look at pictures" in json.dumps(model.requests[0]["messages"])


def test_a_file_that_was_taken_out_stops_the_message(rt):  # noqa: F811
    enable(rt)
    board = add(rt)
    session = chat_q.main_session(rt.engine)["id"]
    att.take_out(rt.engine, att.folder(rt.settings.data_dir), session, board)
    other = add(rt)
    with pytest.raises(chat_q.ChatError) as caught:
        turn(rt, FakeModel(), "Kijk", [other, board])
    assert caught.value.code == "files_changed"
    assert waits(rt) == [other]
    with rt.engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(chat_message)) == 0
    assert not chat._LANES  # the next message can be sent


def test_a_removed_file_is_named_and_not_read(rt, looks):  # noqa: F811
    enable(rt)
    board = add(rt)
    turn(rt, FakeModel(said("Mooi.")), "Kijk", [board])
    att.remove(rt.engine, att.folder(rt.settings.data_dir), board)
    model = FakeModel(tool_use("vibesynergy_chat_file", {"file_id": board}), said("Weg."))
    _, answer = send(rt, model, "En nu?")
    assert "een foto die hij verwijderde" in json.dumps(model.requests[0]["messages"])
    assert not answer["tools"][0]["ok"] and images(model.requests[1]) == 0


def test_with_a_file_in_view_no_lab_value_is_kept_and_nothing_published(rt, looks):  # noqa: F811
    enable(rt)
    model = FakeModel(
        tool_use("vibesynergy_add_note", {"text": "Ferritine 41"}, 1),
        tool_use(chat.chat_publish.PUBLISH, {"activity_id": "garmin:1"}, 2),
        said("Voeg hem toe bij Labuitslagen."),
    )
    _, answer = turn(rt, model, "ja", [add(rt)])
    tools = chat_q.get_message(rt.engine, answer["id"])["tools"]
    assert [t["ok"] for t in tools] == [False, False]
    assert "not a plain yes" in json.dumps(model.requests[2]["messages"])


def test_one_message_carries_so_much(rt):  # noqa: F811
    scan = [photo()] * 20
    add(rt, PDF, "a.pdf", pages=scan)
    add(rt, PDF, "b.pdf", pages=scan)
    with pytest.raises(att.Refused) as caught:
        add(rt)
    assert caught.value.code == "too_much" and len(waits(rt)) == 2


def test_pictures_do_not_eat_the_room_for_the_answer():
    block = {"type": "image", "source": {"type": "base64", "data": "A" * 900_000}}
    assert guards._tokens([{"role": "user", "content": [block]}]) < 6_000


def test_the_run_log_keeps_no_words_of_a_file():
    kept = restart.call_record("vibesynergy_chat_file", {"file_id": "cfl_1"}, SECRET, False)
    assert SECRET not in json.dumps(kept)


def test_an_ai_app_reads_only_what_was_sent(rt):  # noqa: F811
    board, plan = add(rt), add(rt, (SECRET * 400).encode(), "rooster.txt")
    server = build_server(rt)

    def look(**given):
        return anyio.run(server.call_tool, "vibesynergy_chat_file", given)

    with pytest.raises(ToolError):
        look(file_id=board)  # it only waits in the message field
    session = chat_q.main_session(rt.engine)["id"]
    chat_q.start_message(rt.engine, session, "Kijk", files=[board, plan])
    assert [b.type for b in look(file_id=board).content] == ["text", "image"]
    part = json.loads(look(file_id=plan).content[0].text)["data"]
    assert len(part["text"]) == 6000 == part["next"]
    rest = json.loads(look(file_id=plan, start=part["next"], limit=50000).content[0].text)["data"]
    assert rest["next"] is None and part["text"] + rest["text"] == SECRET * 400
    seen = anyio.run(server.call_tool, "vibesynergy_chat_history", {}).content[0].text
    assert board in seen


@pytest.fixture
def web(rt):  # noqa: F811
    return TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447", headers=WRITE)


def test_the_portal_sends_the_files_and_says_if_photos_work(rt, web, monkeypatch, looks):  # noqa: F811
    enable(rt)
    board = add(rt)
    monkeypatch.setattr(chat, "turn", lambda *a, **k: {})
    opened = web.get("/api/chat").json()["data"]
    assert opened["photos"] is True
    got = web.post("/api/chat/messages", json={"text": "", "files": [board]})
    assert got.status_code == 200, got.text
    assert [f["id"] for f in got.json()["data"]["message"]["files"]] == [board]
    assert "text" not in got.json()["data"]["message"]["files"][0]
    assert web.post("/api/chat/messages", json={"text": ""}).status_code == 400
