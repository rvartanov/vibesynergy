"""The main chat session with the AI coach (#382 step 3a): the store, a turn with its stream,
stop and ceilings, the plan change with its undo, the rolling summary, the portal API and the
MCP read tool.

The model is a scripted fake (with and without streaming); nothing leaves the test. Every
date is fixed; no test reads today's date.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import insert, select

from vibesynergy.coach_runner import chat, runner
from vibesynergy.coach_runner import model as model_mod
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import plan_model
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log, coach_run, plan_chat_change, plan_session

KEY = "sk-ant-api03-SYNTHETIC-chat-key-never-shown"
TAILNET = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{TAILNET}:8447"}
NOW = datetime(2030, 3, 4, 8, 30, tzinfo=UTC)  # a Monday, 09:30 in Amsterdam
DAY = date(2030, 3, 4)
SECRET = "Mijn kuit voelt stijf sinds zaterdag"  # chat text that must never reach a log


def usage(inp=1000, out=200):
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }


def said(text="Prima, rustig aan vandaag.", **u):
    return {
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "usage": usage(**u),
    }


def tool_use(name, arguments, n=1, text=""):
    content = [{"type": "text", "text": text}] if text else []
    content.append({"type": "tool_use", "id": f"tu_{n}", "name": name, "input": arguments})
    return {"content": content, "stop_reason": "tool_use", "usage": usage()}


class FakeModel:
    """Answers from a script, all at once (no ``stream``)."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests = []

    def create(self, request):
        self.requests.append(json.loads(json.dumps(request, default=str)))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(request) if callable(step) else step


class StreamingModel(FakeModel):
    """Streams each text block in pieces; ``stop_after`` pieces it checks ``stop``."""

    def __init__(self, *script, pieces=3):
        super().__init__(*script)
        self.pieces = pieces

    def stream(self, request, on_text, stop=None):
        response = self.create(request)
        sent = []
        for block in response.get("content") or []:
            if block.get("type") != "text":
                continue
            text = block["text"]
            size = max(1, len(text) // self.pieces)
            for start in range(0, len(text), size):
                if stop is not None and stop():
                    return {
                        "content": [{"type": "text", "text": "".join(sent)}],
                        "stop_reason": model_mod.STOPPED,
                        "usage": response.get("usage"),
                    }
                piece = text[start : start + size]
                sent.append(piece)
                on_text(piece)
        return response


@pytest.fixture
def rt(runtime, monkeypatch):
    settings = replace(runtime.settings, server={"public_url": f"https://{TAILNET}"})
    rt = Runtime.open(settings)
    monkeypatch.setattr(chat, "utc_now", lambda: NOW)
    monkeypatch.setattr(runner, "utc_now", lambda: NOW)  # the budget month
    yield rt
    chat._LANES.clear()
    rt.close()


def enable(rt, **changes):
    runner_settings.set_api_key(rt, KEY)
    runner_settings.save(rt, {"enabled": True, **changes})


def send(rt, model, text="Hoe pak ik de duurloop aan?", page=None):
    """One turn, run to the end in this thread; returns (message, stored answer)."""
    user, answer = chat.send(rt, text, page, client=model, background=False)
    return user, chat_q.get_message(rt.engine, answer["id"])


def events_of(monkeypatch):
    """Capture the lanes' events as they are published."""
    seen: list[tuple[str, dict]] = []
    original = chat.Lane.publish

    def publish(self, event, data):
        seen.append((event, data))
        original(self, event, data)

    monkeypatch.setattr(chat.Lane, "publish", publish)
    return seen


# --- the store ---------------------------------------------------------------------------------


def test_one_main_session_made_on_first_use(rt):
    assert chat_q.main_session(rt.engine, create=False) is None
    first = chat_q.main_session(rt.engine)
    again = chat_q.main_session(rt.engine)
    assert first["id"] == again["id"] and first["kind"] == chat_q.MAIN


def test_a_turn_is_stored_and_a_second_waits_for_the_first(rt):
    session = chat_q.main_session(rt.engine)
    page = {"hash": "#/day/2030-03-04", "title": "  Maandag \n 4 maart ", "other": "dropped"}
    user, answer = chat_q.start_turn(rt.engine, session["id"], SECRET, page)
    assert (user["seq"], user["role"], user["status"]) == (1, "user", "done")
    assert (answer["seq"], answer["role"], answer["status"]) == (2, "assistant", "running")
    assert user["page"] == {"hash": "#/day/2030-03-04", "title": "Maandag 4 maart"}
    with pytest.raises(chat_q.Busy):
        chat_q.start_turn(rt.engine, session["id"], "Nog iets")
    # The audit log records that a message was sent, never its words.
    with rt.engine.connect() as conn:
        (row,) = conn.execute(select(audit_log).where(audit_log.c.action == "chat.message"))
    assert row.detail == {"session_id": session["id"], "seq": 1, "chars": len(SECRET)}
    assert SECRET not in json.dumps(row._asdict(), default=str)


def test_a_message_must_have_words_and_stay_short(rt):
    with pytest.raises(chat_q.ChatError, match="Write a message first"):
        chat_q.clean_text("   ")
    with pytest.raises(chat_q.ChatError, match="4,000"):
        chat_q.clean_text("x" * (chat_q.MAX_CHARS + 1))
    assert chat_q.clean_page({"hash": "https://example.test/"}) is None


def test_history_pages_back_oldest_first(rt):
    session = chat_q.main_session(rt.engine)
    for n in range(5):
        _, answer = chat_q.start_turn(rt.engine, session["id"], f"Vraag {n}")
        chat_q.finish(rt.engine, answer["id"], text=f"Antwoord {n}", status=chat_q.DONE)
    newest = chat_q.page(rt.engine, session["id"], limit=4)
    assert [m["seq"] for m in newest["messages"]] == [7, 8, 9, 10] and newest["has_more"]
    older = chat_q.page(rt.engine, session["id"], before=7, limit=4)
    assert [m["seq"] for m in older["messages"]] == [3, 4, 5, 6] and older["has_more"]
    first = chat_q.page(rt.engine, session["id"], before=3, limit=4)
    assert [m["text"] for m in first["messages"]] == ["Vraag 0", "Antwoord 0"]
    assert first["has_more"] is False


# --- the model stream --------------------------------------------------------------------------


def test_a_client_without_streaming_hands_on_the_whole_text():
    pieces = []
    found = model_mod.stream(FakeModel(said("Alles in één.")), {}, pieces.append)
    assert pieces == ["Alles in één."] and found["stop_reason"] == "end_turn"


def test_the_stopped_message_keeps_its_text_only():
    message = {
        "content": [
            {"type": "text", "text": "Tot hier"},
            {"type": "tool_use", "id": "tu_1", "name": "x", "input": {}},
        ],
        "stop_reason": None,
    }
    stopped = model_mod._stopped(message)
    assert stopped["content"] == [{"type": "text", "text": "Tot hier"}]
    assert stopped["stop_reason"] == model_mod.STOPPED


# --- a turn ------------------------------------------------------------------------------------


def test_without_an_ai_coach_no_turn_starts(rt):
    assert chat.unavailable(rt) == "off"
    with pytest.raises(chat.ChatUnavailable) as caught:
        chat.send(rt, "Hallo", client=FakeModel(), background=False)
    assert caught.value.reason == "off"
    assert chat_q.main_session(rt.engine, create=False) is None


def test_the_chat_can_be_switched_off_on_its_own(rt):
    enable(rt, tasks={"chat": {"on": False}})
    assert chat.unavailable(rt) == "off"


def test_a_turn_streams_its_answer_and_stores_it_with_its_cost(rt, monkeypatch, caplog):
    enable(rt)
    seen = events_of(monkeypatch)
    model = StreamingModel(said("Houd hem rustig: zone 2, praattempo."))
    caplog.set_level(logging.DEBUG)
    _, answer = send(rt, model, SECRET, {"hash": "#/plan", "title": "Plan"})
    assert answer["status"] == chat_q.DONE and answer["note"] is None
    assert answer["text"] == "Houd hem rustig: zone 2, praattempo."
    assert answer["cost_usd"] > 0 and answer["run_id"]
    deltas = "".join(d["text"] for e, d in seen if e == "delta")
    assert deltas == answer["text"] and len([e for e, _ in seen if e == "delta"]) > 1
    assert seen[-1][0] == "done" and seen[-1][1]["message"]["id"] == answer["id"]
    # The request: the chat's rules in the system prompt, the context of now and the page
    # in the last message, with the athlete's words.
    (request,) = model.requests
    assert "Harnasregels v20" in request["system"][-1]["text"]
    last = request["messages"][-1]["content"]
    assert "2030-03-04" in last and "(#/plan)" in last and last.endswith(SECRET)
    # One coach_run row (job chat) carries the cost, so the monthly limit counts it.
    with rt.engine.connect() as conn:
        (run,) = conn.execute(select(coach_run).where(coach_run.c.job == "chat"))
    assert run.status == "done" and run.turns == 1 and run.cost_usd == answer["cost_usd"]
    assert run.run_key == f"msg-{answer['id']}"
    # The words stay in the database: not in the log.
    assert SECRET not in caplog.text and answer["text"] not in caplog.text
    assert chat.lane_for(answer["id"]) is None


def test_the_conversation_sends_the_summary_and_the_newest_messages(rt):
    enable(rt)
    send(rt, FakeModel(said("Eerste antwoord.")), "Eerste vraag")
    session = chat_q.main_session(rt.engine)
    chat_q.set_summary(rt.engine, session["id"], "We spraken over de opbouw.", 0)
    model = FakeModel(said("Tweede antwoord."))
    send(rt, model, "Tweede vraag")
    messages = model.requests[0]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert "We spraken over de opbouw." in messages[0]["content"]
    assert messages[0]["content"].endswith("Eerste vraag")
    assert messages[1]["content"] == "Eerste antwoord."
    assert messages[2]["content"].endswith("Tweede vraag")


def test_a_second_message_while_one_runs_is_refused(rt):
    enable(rt)
    session = chat_q.main_session(rt.engine)
    chat._LANES[999] = chat.Lane(session_id=session["id"], message_id=999)
    with pytest.raises(chat_q.Busy):
        chat.send(rt, "Nog een", client=FakeModel(), background=False)


def test_stop_ends_the_answer_and_keeps_what_was_written(rt, monkeypatch):
    enable(rt)
    original = chat.Lane.publish

    def publish(self, event, data):
        original(self, event, data)
        if event == "delta":  # the athlete presses stop after the first words
            chat.stop(self.message_id)

    monkeypatch.setattr(chat.Lane, "publish", publish)
    _, answer = send(rt, StreamingModel(said("Een twee drie vier vijf zes"), pieces=6))
    assert answer["status"] == chat_q.STOPPED and answer["note"] == chat.NOTE_STOPPED
    assert answer["text"] and answer["text"] != "Een twee drie vier vijf zes"
    assert chat.stop(answer["id"]) is False  # the lane is gone


def test_a_turn_ends_at_its_ceiling_of_tool_rounds(rt, monkeypatch):
    enable(rt)
    monkeypatch.setattr(runner_settings, "DEFAULT_CHAT_MAX_ROUNDS", 2)
    model = FakeModel(
        tool_use("vibesynergy_chat_history", {}, 1, text="Even kijken."),
        tool_use("vibesynergy_chat_history", {}, 2),
    )
    _, answer = send(rt, model)
    assert answer["status"] == chat_q.LIMIT and answer["note"] == chat.NOTE_MAX_ROUNDS
    assert answer["text"] == "Even kijken."
    assert [t["tool"] for t in answer["tools"]] == ["vibesynergy_chat_history"] * 2
    assert all(t["ok"] for t in answer["tools"])


def test_the_monthly_limit_holds_before_a_turn(rt):
    enable(rt, monthly_cap_usd=1.0)
    with rt.engine.begin() as conn:
        conn.execute(
            insert(coach_run).values(
                job="morning",
                run_key="spent",
                for_date=DAY,
                trigger="schedule",
                status="done",
                attempts=1,
                model="synthetic-model",
                started_at=NOW,
                updated_at=NOW,
                turns=1,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=2.0,
            )
        )
    assert chat.unavailable(rt) == "budget"
    with pytest.raises(chat.ChatUnavailable) as caught:
        chat.send(rt, "Hallo", client=FakeModel(), background=False)
    assert caught.value.reason == "budget"


def test_a_model_error_ends_the_turn_as_failed(rt):
    enable(rt)
    _, answer = send(rt, FakeModel(model_mod.ModelError("API error 529", retry=True)))
    assert answer["status"] == chat_q.FAILED and answer["note"] == chat.NOTE_ERROR
    # The session is free again for the next message.
    _, after = send(rt, FakeModel(said("Nu wel.")))
    assert after["status"] == chat_q.DONE


def test_an_answer_cut_off_by_a_restart_is_marked_interrupted(rt):
    session = chat_q.main_session(rt.engine)
    _, answer = chat_q.start_turn(rt.engine, session["id"], "Hallo")
    chat.recover(rt.engine, session["id"])
    found = chat_q.get_message(rt.engine, answer["id"])
    assert found["status"] == chat_q.FAILED and found["note"] == chat.NOTE_INTERRUPTED


def test_a_plan_change_asked_in_the_chat_applies_with_its_undo(rt):
    enable(rt)
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=DAY,
        end=DAY + timedelta(days=27),
        reason="new season",
        author="athlete",
    )
    session_id = plan_model.set_session(
        rt.engine,
        session_id=None,
        day=DAY + timedelta(days=1),
        name="Duurrit Z2 60'",
        sport="Ride",
        description="Warmup\n- 10m 50-60%\n\nMain set\n- 40m 65-75%\n\nCooldown\n- 10m 50-60%",
        reason="plan",
        author="athlete",
    )["session_id"]
    move = {
        "session_id": session_id,
        "date": (DAY + timedelta(days=3)).isoformat(),
        "reason": "Op verzoek van de atleet",
    }
    model = FakeModel(
        tool_use("vibesynergy_plan_session_move", move),
        said("Staat op donderdag. Terugdraaien kan."),
    )
    _, answer = send(rt, model, "Zet de duurrit op donderdag")
    assert answer["status"] == chat_q.DONE, answer
    (item,) = answer["tools"]
    assert item["tool"] == "vibesynergy_plan_session_move" and item["ok"]
    with rt.engine.connect() as conn:
        moved = conn.execute(
            select(plan_session.c.date).where(plan_session.c.id == session_id)
        ).scalar_one()
        (change,) = conn.execute(select(plan_chat_change))
    assert moved == DAY + timedelta(days=3)
    assert item["undo"] == {"plan_chat_change": change.id}
    assert change.confirmation == "Zet de duurrit op donderdag"


def test_the_rolling_summary_folds_the_older_messages(rt, monkeypatch):
    enable(rt)
    monkeypatch.setattr(runner_settings, "DEFAULT_CHAT_HISTORY", 2)
    session = chat_q.main_session(rt.engine)
    for n in range(4):  # eight messages: more than 2 + SUMMARY_SLACK after the next turn
        _, answer = chat_q.start_turn(rt.engine, session["id"], f"Vraag {n}")
        chat_q.finish(rt.engine, answer["id"], text=f"Antwoord {n}", status=chat_q.DONE)
    model = FakeModel(said("Goed."), said("Samengevat: opbouw besproken."))
    send(rt, model, "Vraag 4")
    summary_request = model.requests[1]
    assert "tools" not in summary_request
    assert "Vraag 0" in summary_request["messages"][0]["content"]
    found = chat_q.get_session(rt.engine, session["id"])
    assert found["summary"] == "Samengevat: opbouw besproken."
    assert found["summary_through"] == 8  # all but the newest two
    with rt.engine.connect() as conn:
        keys = {r.run_key for r in conn.execute(select(coach_run).where(coach_run.c.job == "chat"))}
    assert f"summary-{session['id']}-8" in keys


# --- the portal --------------------------------------------------------------------------------


def test_the_portal_says_when_no_ai_coach_is_set_up(rt):
    client = TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")
    opened = client.get("/api/chat").json()["data"]
    assert opened["state"] == "off" and opened["settings_link"] == "#/coach/settings"
    assert opened["messages"] == [] and opened["session"] is None
    refused = client.post("/api/chat/messages", json={"text": "Hallo"}, headers=WRITE)
    assert refused.status_code == 409 and refused.json()["code"] == "off"


def test_the_portal_sends_a_message_and_streams_the_answer(rt, monkeypatch):
    enable(rt)
    model = StreamingModel(said("Rustig aan vandaag."))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": model)
    client = TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")
    blank = client.post("/api/chat/messages", json={"text": "  "}, headers=WRITE)
    assert blank.status_code == 400 and blank.json()["error"] == "Write a message first."
    sent = client.post(
        "/api/chat/messages", json={"text": "Hoe gaat het?", "page": {"hash": "#/"}}, headers=WRITE
    ).json()["data"]
    answer_id = sent["answer"]["id"]
    assert sent["message"]["text"] == "Hoe gaat het?" and sent["answer"]["status"] == "running"
    with client.stream("GET", f"/api/chat/messages/{answer_id}/stream") as stream:
        body = "".join(stream.iter_text())
    assert "event: reset" in body and body.rstrip().splitlines()[-1].startswith("data: ")
    done = json.loads(body.split("event: done\ndata: ")[1].split("\n")[0])
    assert done["message"]["text"] == "Rustig aan vandaag."
    opened = client.get("/api/chat").json()["data"]
    assert opened["state"] is None and opened["running"] is None
    assert [m["role"] for m in opened["messages"]] == ["user", "assistant"]
    assert client.post(f"/api/chat/messages/{answer_id}/stop", headers=WRITE).json() == {
        "data": {"stopping": False}
    }
    assert client.get("/api/chat/messages/123456/stream").status_code == 404


# --- MCP ---------------------------------------------------------------------------------------


def test_the_chat_history_is_readable_over_mcp(rt):
    session = chat_q.main_session(rt.engine)
    _, answer = chat_q.start_turn(rt.engine, session["id"], "Vraag")
    chat_q.finish(rt.engine, answer["id"], text="Antwoord", status=chat_q.DONE)
    chat_q.set_summary(rt.engine, session["id"], "Eerder: niets bijzonders.", 0)

    async def go():
        tokens = set_connection("client-1", scopes=frozenset({"read"}), role="own")
        try:
            async with Client(build_server(rt)) as client:
                return await client.call_tool("vibesynergy_chat_history", {"limit": 10})
        finally:
            reset_connection(tokens)

    data = anyio.run(go).structured_content["data"]
    assert data["summary"] == "Eerder: niets bijzonders."
    assert [m["text"] for m in data["messages"]] == ["Vraag", "Antwoord"]
    assert data["has_more"] is False
