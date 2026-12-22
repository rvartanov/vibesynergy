"""Full AI mode (#844), step 3: a call that waits for events (``wait_s``) and "Seen" in the
chat once an AI agent has the athlete's message. All data is synthetic."""

from __future__ import annotations

import threading
import time

import pytest
from sqlalchemy import func, select
from test_chat_mcp import ask, reply
from test_coach_roles import ADVISOR, FULL, OWN_AGENT, _call, _data, _text

from vibesynergy.coach_runner import restart
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.query import agent_events
from vibesynergy.query import chat as chat_q
from vibesynergy.store.schema import audit_log


@pytest.fixture
def rt(runtime, monkeypatch):
    roles.set_role(runtime.engine, OWN_AGENT, roles.OWN)
    roles.set_role(runtime.engine, ADVISOR, roles.ADVISORY)
    monkeypatch.setattr(agent_events, "WAIT_STEP", 0.02)
    return runtime


def record(rt, message_id=1, key="chat-1", task="chat"):
    now = utc_now().isoformat()
    context = {"session_id": 1, "message_id": message_id, "seq": 1}
    item = {"task": task, "reason": "chat_unanswered", "due_at": now, "idempotency_key": key}
    agent_events.record_due(rt, [{**item, "context": context}])


def events(rt, client=OWN_AGENT, scopes=FULL, **args):
    return _call(rt, client, scopes, "vibesynergy_events", **args)


def seen(rt, message_id) -> int:
    with rt.engine.connect() as conn:
        return conn.execute(
            select(func.count())
            .select_from(audit_log)
            .where(
                audit_log.c.action == chat_q.SEEN,
                audit_log.c.target == f"chat_message:{message_id}",
            )
        ).scalar_one()


def test_a_waiting_call_returns_as_soon_as_an_event_arrives(rt):
    timer = threading.Timer(0.2, record, (rt,))
    timer.start()
    started = time.monotonic()
    found = agent_events.wait(rt, wait_s=20)
    timer.join()
    assert [e["data"]["idempotency_key"] for e in found["events"]] == ["chat-1"]
    assert time.monotonic() - started < 10


def test_without_news_it_ends_after_the_time_asked(rt):
    started = time.monotonic()
    assert agent_events.wait(rt, wait_s=1)["events"] == []
    assert 0.9 < time.monotonic() - started < 10


def test_what_is_there_already_comes_at_once(rt):
    record(rt)
    started = time.monotonic()
    assert agent_events.wait(rt, wait_s=50)["events"]
    assert time.monotonic() - started < 10


@pytest.mark.parametrize("wait_s", [-1, 51])
def test_the_wait_has_a_limit(rt, wait_s):
    refused = events(rt, wait_s=wait_s)
    assert refused.is_error and "0 to 50" in _text(refused)


def test_a_stopping_service_ends_the_wait(rt, monkeypatch):
    monkeypatch.setattr(restart, "draining", lambda: True)
    started = time.monotonic()
    agent_events.wait(rt, wait_s=50)
    assert time.monotonic() - started < 10


def test_too_many_waiting_calls_are_answered_at_once(rt, monkeypatch):
    monkeypatch.setattr(agent_events, "_waiting", threading.BoundedSemaphore(1))
    assert agent_events._waiting.acquire(blocking=False)
    started = time.monotonic()
    assert agent_events.wait(rt, wait_s=50)["events"] == []
    assert time.monotonic() - started < 10


def test_the_built_in_coach_never_waits(rt, monkeypatch):
    asked = []
    real = agent_events.wait
    monkeypatch.setattr(
        agent_events, "wait", lambda *a, **k: (asked.append(k["wait_s"]), real(*a, **k))[1]
    )
    events(rt, client=roles.RUNNER_CLIENT, wait_s=50)
    assert asked == [0]


def test_a_message_is_seen_once_the_agent_has_it_and_no_longer_after_the_answer(rt):
    user, _ = ask(rt)
    session = user["session_id"]
    with rt.engine.begin() as conn:  # the agent answers here: no placeholder of a failed turn
        conn.execute(
            chat_q.chat_message.delete().where(chat_q.chat_message.c.role == chat_q.ASSISTANT)
        )
    record(rt, user["id"], chat_q.reply_key(user["id"]))
    assert not chat_q.waiting_seen(rt.engine, session)
    _data(events(rt))
    _data(events(rt))
    assert seen(rt, user["id"]) == 1 and chat_q.waiting_seen(rt.engine, session)
    _data(reply(rt, user))
    assert not chat_q.waiting_seen(rt.engine, session)
    [answer] = chat_q.newer(rt.engine, session, user["seq"])
    assert answer["role"] == "assistant"


@pytest.mark.parametrize(("client", "scopes"), [(ADVISOR, FULL), (OWN_AGENT, frozenset({"read"}))])
def test_an_ai_app_that_may_not_answer_does_not_make_it_seen(rt, client, scopes):
    record(rt, 7)
    assert _data(events(rt, client=client, scopes=scopes))["events"]
    assert seen(rt, 7) == 0


def test_only_chat_tasks_count_as_seen(rt):
    record(rt, 7, key="summary-1-7", task="chat_summary")
    _data(events(rt))
    assert seen(rt, 7) == 0
