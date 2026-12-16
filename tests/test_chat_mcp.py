"""An AI agent over MCP in the athlete's chat (#643 step 2): ``coach.due`` for a message that
got no answer and for a rolling summary to write, ``vibesynergy_chat_reply`` and
``vibesynergy_chat_summary_write``. All data is synthetic."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select
from test_coach_roles import ADVISOR, FULL, OWN_AGENT, _call, _data, _text

from vibesynergy.coach_runner import chat, trigger_inbox
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.query import agent_events
from vibesynergy.query import chat as chat_q
from vibesynergy.store.schema import agent_event, audit_log, chat_message, coach_run

ASK = "Mijn kuit voelt stijf sinds zaterdag"  # athlete text: data, never in an event
READ = frozenset({"read"})


@pytest.fixture
def rt(runtime, monkeypatch):
    from vibesynergy.query import daily_advice

    monkeypatch.setattr(daily_advice, "_runner", lambda rt_: (True, False))
    roles.set_role(runtime.engine, OWN_AGENT, roles.OWN)
    roles.set_role(runtime.engine, ADVISOR, roles.ADVISORY)
    return runtime


def ask(rt, text=ASK, status=chat_q.FAILED, note=None, answer=""):
    """One athlete message with the turn that followed it, ended as ``status``."""
    session = chat_q.main_session(rt.engine)
    user, placeholder = chat_q.start_turn(rt.engine, session["id"], text)
    if status != chat_q.RUNNING:
        chat_q.finish(rt.engine, placeholder["id"], status=status, note=note, text=answer)
    return user, placeholder


def chat_due(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(agent_event.c.data).where(agent_event.c.type == agent_events.COACH_DUE)
        ).all()
    return [d for (d,) in rows if d["task"] in ("chat", "chat_summary")]


def reply(rt, user, text="Rustig aan met die kuit.", key=None, client=OWN_AGENT, scopes=FULL):
    return _call(
        rt,
        client,
        scopes,
        "vibesynergy_chat_reply",
        text=text,
        in_reply_to=user["id"],
        idempotency_key=key or chat_q.reply_key(user["id"]),
    )


def messages(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(select(chat_message).order_by(chat_message.c.seq)).mappings()
        ]


# --- the trigger ---------------------------------------------------------------------------


def test_a_failed_turn_gives_a_chat_due_once_with_ids_only(rt):
    user, _ = ask(rt)
    agent_events.run(rt)
    agent_events.run(rt)
    [item] = [d for d in chat_due(rt) if d["task"] == "chat"]
    assert item["reason"] == "chat_unanswered"
    assert item["idempotency_key"] == f"chat-{user['id']}" == item["run_key"]
    assert item["context"] == {
        "session_id": user["session_id"],
        "message_id": user["id"],
        "seq": user["seq"],
    }
    assert ASK not in json.dumps(item)  # the athlete's words stay in the chat


@pytest.mark.parametrize(
    ("status", "note", "answer"),
    [
        (chat_q.RUNNING, None, ""),  # being answered now
        (chat_q.DONE, None, "Prima."),  # answered
        (chat_q.STOPPED, None, ""),  # the athlete stopped it
        (chat_q.FAILED, "interrupted", ""),  # a restart goes on with it
        (chat_q.FAILED, None, "Een half antw"),  # part of an answer came through
    ],
)
def test_a_message_that_is_answered_or_being_answered_gives_no_chat_due(rt, status, note, answer):
    ask(rt, status=status, note=note, answer=answer)
    agent_events.run(rt)
    assert chat_due(rt) == []


def test_a_budget_stop_gives_a_chat_due_and_a_switched_off_task_none(rt):
    ask(rt, status=chat_q.BUDGET)
    runner_settings.save(rt, {"tasks": {"chat": {"on": False}}})
    agent_events.run(rt)
    assert chat_due(rt) == []
    runner_settings.save(rt, {"tasks": {"chat": {"on": True}}})
    agent_events.run(rt)
    assert len(chat_due(rt)) == 1


def test_the_agent_polls_the_chat_due_over_mcp(rt):
    user, _ = ask(rt)
    agent_events.run(rt)
    result = _call(
        rt, OWN_AGENT, READ, "vibesynergy_events", types=["coach.due"], since="2026-01-01T00:00:00Z"
    )
    keys = [
        e["data"]["idempotency_key"] for e in _data(result)["events"] if e["data"]["task"] == "chat"
    ]
    assert keys == [f"chat-{user['id']}"]


# --- the reply -----------------------------------------------------------------------------


def test_a_reply_fills_the_failed_turn_as_the_ai_coach_and_logs_a_run(rt):
    user, placeholder = ask(rt)
    out = _data(reply(rt, user))
    assert out["replayed"] is False
    shown = out["message"]
    assert shown["id"] == placeholder["id"] and shown["role"] == "assistant"
    assert shown["status"] == "done" and shown["text"] == "Rustig aan met die kuit."
    assert shown["note"] is None and shown["cost_usd"] == 0.0
    assert [(m["seq"], m["role"]) for m in messages(rt)] == [(1, "user"), (2, "assistant")]
    with rt.engine.connect() as conn:
        run = conn.execute(select(coach_run)).mappings().one()
        audit = conn.execute(select(audit_log).where(audit_log.c.action == "chat.reply")).one()
    assert (run["job"], run["run_key"], run["model"], run["trigger"]) == (
        "chat",
        f"chat-{user['id']}",
        "mcp agent",
        "mcp",
    )
    assert run["cost_usd"] == 0 and run["status"] == "done"
    assert run["harness"]["author"] == f"client:{OWN_AGENT}"
    assert messages(rt)[1]["run_id"] == run["id"]
    assert ASK not in json.dumps(audit._asdict(), default=str)
    assert "Rustig aan" not in json.dumps(audit._asdict(), default=str)
    # the chat shows it as it shows the built-in coach's answer, and no coach.due is left
    page = chat_q.page(rt.engine, user["session_id"])["messages"]
    assert page[-1]["role"] == "assistant" and page[-1]["text"].startswith("Rustig")
    agent_events.run(rt)
    assert chat_due(rt) == []


def test_the_same_key_returns_the_stored_answer_and_another_is_refused(rt):
    user, _ = ask(rt)
    first = _data(reply(rt, user))
    again = _data(reply(rt, user, text="Een ander antwoord."))
    assert again["replayed"] is True and again["message"]["id"] == first["message"]["id"]
    assert again["message"]["text"] == "Rustig aan met die kuit."
    assert len(messages(rt)) == 2
    other = reply(rt, user, key="chat-other")
    assert other.is_error and "idempotency key" in _text(other)
    assert len(messages(rt)) == 2


def test_an_older_message_gets_one_answer_however_often_the_agent_tries(rt):
    # A failed turn that kept some text, then a newer exchange: the reply lands at the end,
    # outside the messages right after the athlete's. Only the key holds a second one off.
    user, _ = ask(rt, answer="Half antw")
    _, later = chat_q.start_turn(rt.engine, user["session_id"], "Nog iets")
    chat_q.finish(rt.engine, later["id"], status=chat_q.DONE, text="Prima.")
    first = _data(reply(rt, user))
    assert first["replayed"] is False and first["message"]["seq"] == 5
    again = _data(reply(rt, user, text="Nog een antwoord."))
    assert again["replayed"] is True and again["message"]["id"] == first["message"]["id"]
    assert reply(rt, user, key="chat-again").is_error
    assert reply(rt, user, key=f"msg-{later['id']}").is_error  # a built-in turn's run key
    assert len(messages(rt)) == 5


def test_a_reply_without_a_failed_turn_is_the_next_message(rt):
    session = chat_q.main_session(rt.engine)
    with rt.engine.begin() as conn:
        conn.execute(
            chat_message.insert().values(
                session_id=session["id"],
                seq=1,
                role="user",
                text=ASK,
                status="done",
                created_at=utc_now(),
                updated_at=utc_now(),
            )
        )
    user = messages(rt)[0]
    out = _data(reply(rt, user))
    assert out["message"]["seq"] == 2
    assert [m["role"] for m in messages(rt)] == ["user", "assistant"]


def test_a_reply_is_refused_while_an_answer_runs_or_for_what_is_not_the_athletes(rt):
    user, placeholder = ask(rt, status=chat_q.RUNNING)
    busy = reply(rt, user)
    assert busy.is_error and "still answering" in _text(busy)
    assert reply(rt, {"id": placeholder["id"]}).is_error  # the coach's own message
    assert reply(rt, {"id": 9999}).is_error
    extra = chat_q.new_session(rt.engine, "Rustdag")
    chat_q.finish(rt.engine, placeholder["id"], status=chat_q.FAILED)
    other, _ = chat_q.start_turn(rt.engine, extra["id"], "Iets anders")
    refused = reply(rt, other)
    assert refused.is_error and "main conversation" in _text(refused)
    assert reply(rt, user, text="   ").is_error  # no words
    assert reply(rt, user, key="  ").is_error  # no key


def test_a_reply_needs_the_coach_write_scope_and_not_an_advisory_role(rt):
    user, _ = ask(rt)
    assert reply(rt, user, scopes=READ).is_error
    advisory = reply(rt, user, client=ADVISOR)
    assert advisory.is_error and "advisory" in _text(advisory)
    assert [m["role"] for m in messages(rt)] == ["user", "assistant"]
    assert messages(rt)[1]["status"] == "failed"  # untouched
    assert _data(reply(rt, user))["replayed"] is False


def test_the_built_in_coach_is_not_offered_the_chat_tools(rt):
    from vibesynergy.coach_runner import tools

    assert {"vibesynergy_chat_reply", "vibesynergy_chat_summary_write"} <= tools.NEVER


# --- the summary ---------------------------------------------------------------------------


def long_session(rt, exchanges):
    for n in range(exchanges):
        _, placeholder = chat_q.start_turn(
            rt.engine, chat_q.main_session(rt.engine)["id"], f"Vraag {n}"
        )
        chat_q.finish(rt.engine, placeholder["id"], status=chat_q.DONE, text=f"Antwoord {n}")
    return chat_q.main_session(rt.engine)


def due_summaries(rt) -> list[dict]:
    return [d for d in chat_due(rt) if d["task"] == "chat_summary"]


def test_a_long_session_gives_a_summary_due_with_the_builtin_key(rt):
    keep = runner_settings.load(rt).chat_history
    session = long_session(rt, (keep + chat.SUMMARY_SLACK) // 2)
    agent_events.run(rt)
    assert due_summaries(rt) == []  # not enough beyond the window yet
    long_session(rt, 1)
    agent_events.run(rt)
    [item] = due_summaries(rt)
    assert item["reason"] == "chat_summary"
    through = item["context"]["through"]
    assert item["idempotency_key"] == f"summary-{session['id']}-{through}"
    assert item["context"]["session_id"] == session["id"]
    assert item["context"]["summary_through"] is None
    assert through == item["context"]["messages"]  # folded from the start of the chat


def test_the_summary_is_written_once_and_never_beyond_the_fold(rt):
    keep = runner_settings.load(rt).chat_history
    session = long_session(rt, (keep + chat.SUMMARY_SLACK) // 2 + 1)
    agent_events.run(rt)
    [item] = due_summaries(rt)
    through = item["context"]["through"]

    def write(**changes):
        arguments = {"session_id": session["id"], "through": through, "summary": "Kuit stijf."}
        return _call(rt, OWN_AGENT, FULL, "vibesynergy_chat_summary_write", **(arguments | changes))

    too_far = write(through=through + 2)
    assert too_far.is_error and "at most" in _text(too_far)
    assert write(summary="  ").is_error
    assert _call(
        rt,
        ADVISOR,
        FULL,
        "vibesynergy_chat_summary_write",
        session_id=session["id"],
        through=through,
        summary="x",
    ).is_error
    done = _data(write())
    assert done["stored"] is True and done["replayed"] is False
    stored = chat_q.get_session(rt.engine, session["id"])
    assert (stored["summary"], stored["summary_through"]) == ("Kuit stijf.", through)
    assert _data(write(summary="Anders."))["replayed"] is True
    assert chat_q.get_session(rt.engine, session["id"])["summary"] == "Kuit stijf."
    with rt.engine.connect() as conn:
        run = (
            conn.execute(select(coach_run).where(coach_run.c.run_key == item["idempotency_key"]))
            .mappings()
            .one()
        )
    assert (run["job"], run["model"], run["cost_usd"]) == ("chat", "mcp agent", 0)
    agent_events.run(rt)
    assert len(due_summaries(rt)) == 1  # nothing new to fold


def test_the_builtin_summary_does_not_fold_what_an_agent_folded(rt):
    keep = runner_settings.load(rt).chat_history
    session = long_session(rt, (keep + chat.SUMMARY_SLACK) // 2 + 1)
    point = chat_q.fold_point(rt.engine, session["id"], keep, chat.SUMMARY_SLACK)
    _call(
        rt,
        OWN_AGENT,
        FULL,
        "vibesynergy_chat_summary_write",
        session_id=session["id"],
        through=point["through"],
        summary="Kuit stijf.",
    )
    assert chat_q.fold_point(rt.engine, session["id"], keep, chat.SUMMARY_SLACK) is None
    assert trigger_inbox.CHAT_TASK == "chat"
