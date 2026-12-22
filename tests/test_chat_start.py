"""Full AI mode (#844), step 2: messages the AI coach starts itself. Who may, the daily
maximum, no repeats, the contact window and what the push shows. All data is synthetic."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select
from test_chat_mcp import ask, chat_due
from test_coach_roles import _call, _data, _text
from test_coach_runner import enable
from test_full_ai import AGENT, agent, save

from vibesynergy import alerts
from vibesynergy.coach_runner import caching, chat_start, contact, task_tools
from vibesynergy.coach_runner import tools as runner_tools
from vibesynergy.mcp import roles
from vibesynergy.query import agent_events, daily_advice
from vibesynergy.query import chat as chat_q
from vibesynergy.store.schema import chat_message, coach_run

SCOPES = frozenset({"read", "coach.write"})
TEXT = "Je knie was gisteren gevoelig: vandaag wandelen in plaats van lopen."


@pytest.fixture
def clock(monkeypatch):
    now = {"at": None}

    def moment():
        return now["at"]

    monkeypatch.setattr(chat_start, "utc_now", moment)
    return now


@pytest.fixture
def rt(runtime, clock, monkeypatch):
    clock["at"] = datetime(2026, 1, 14, 12, 0, tzinfo=contact.zone(runtime))
    agent(runtime)
    save(runtime, on=True)
    monkeypatch.setattr(contact, "spec_for", lambda rt: dict(contact.DEFAULT_WINDOW))
    monkeypatch.setattr(alerts, "routes", lambda settings: {"daily_coach": ["portal", "push"]})
    return runtime


@pytest.fixture
def pushed(monkeypatch):
    out = []

    def deliver(rt, subject, body, only=None, url="", **_):
        out.append({"subject": subject, "body": body, "only": only, "url": url})
        return list(only or [])

    monkeypatch.setattr(alerts, "deliver", deliver)
    return out


def start(rt, key="a", about=None, client=AGENT, **extra):
    args = {"text": TEXT, "kind": "message", "about": about or f"topic:{key}", **extra}
    return _call(rt, client, SCOPES, "vibesynergy_chat_start", idempotency_key=key, **args)


def count(rt) -> int:
    with rt.engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(chat_message)).scalar_one()


def test_the_holder_starts_a_message_and_the_push_shows_no_details(rt, pushed):
    found = _data(start(rt, kind="change"))
    message = found["message"]
    assert message["role"] == "assistant" and message["text"] == TEXT
    assert found["delivery"] == "sent" and not found["replayed"]
    [push] = pushed
    assert push["only"] == ["push"]
    assert push["url"] == f"/#/coach/chats/main?message={message['id']}"
    assert "knie" not in f"{push['subject']} {push['body']}"
    with rt.engine.connect() as conn:
        run = conn.execute(select(coach_run)).mappings().one()
    assert run["cost_usd"] == 0 and run["harness"]["about"] == "topic:a"


def test_the_same_key_gives_the_same_message_and_no_second_push(rt, pushed):
    first = _data(start(rt))
    again = _data(start(rt))
    assert again["replayed"] and again["message"]["id"] == first["message"]["id"]
    assert count(rt) == 1 and len(pushed) == 1


@pytest.mark.parametrize("change", ["off", "advisory", "own"])
def test_nobody_starts_a_message_without_the_mode(rt, pushed, change):
    if change == "off":
        save(rt, on=False)
    else:
        roles.set_role(rt.engine, AGENT, getattr(roles, change.upper()))
    assert start(rt).is_error
    assert count(rt) == 0 and pushed == []


def test_another_connection_is_refused_while_the_mode_is_on(rt, pushed):
    for client in ("pat:other", roles.RUNNER_CLIENT):
        assert start(rt, client=client).is_error
    assert count(rt) == 0


def test_the_daily_maximum_holds_and_a_new_day_starts_again(rt, pushed, clock):
    assert not start(rt, "a").is_error and not start(rt, "b").is_error
    refused = start(rt, "c")
    assert refused.is_error and "maximum of 2" in _text(refused)
    assert count(rt) == 2
    clock["at"] += timedelta(days=1)
    assert not start(rt, "c").is_error


def test_zero_messages_a_day_means_none(rt, pushed):
    save(rt, messages_per_day=0)
    assert start(rt).is_error


def test_the_same_subject_waits_until_the_athlete_writes(rt, pushed):
    assert not start(rt, "a", about="session:2026-01-14").is_error
    refused = start(rt, "b", about="Session:2026-01-14")
    assert refused.is_error and "not reacted" in _text(refused)
    ask(rt, "Prima", status=chat_q.DONE, answer="Mooi.")
    assert not start(rt, "b", about="session:2026-01-14").is_error


def test_outside_the_window_the_message_is_stored_and_one_push_waits(rt, pushed, clock):
    clock["at"] = clock["at"].replace(hour=23, minute=30)
    assert _data(start(rt, "a"))["delivery"] == "waits for the contact window"
    newest = _data(start(rt, "b"))["message"]["id"]
    assert count(rt) == 2 and pushed == []
    [held] = contact.outbox(rt)
    assert held["url"].endswith(f"message={newest}") and "knie" not in held["body"]
    contact.release(rt, now=clock["at"] + timedelta(hours=9))
    assert len(pushed) == 1 and pushed[0]["url"] == held["url"]


def test_urgent_counts_only_when_todays_advice_is_urgent(rt, pushed, clock, monkeypatch):
    clock["at"] = clock["at"].replace(hour=5)
    asked = _data(start(rt, "a", urgent=True))
    assert not asked["urgent"] and asked["delivery"] == "waits for the contact window"
    entry = {
        "meta": {
            "safety": {"level": "refuse"},
            "harness": {"rules_floor": {"rules": ["sick"]}},
        }
    }
    monkeypatch.setattr(daily_advice, "newest_version", lambda rt_, day: entry)
    monkeypatch.setattr(daily_advice, "ai_safety", lambda meta: meta["safety"])
    save(rt, messages_per_day=1)
    first = _data(start(rt, "b", urgent=True))
    assert first["urgent"] and first["delivery"] == "sent"
    # One a day: the next one is an ordinary message, and the maximum is reached.
    assert start(rt, "c", urgent=True).is_error


def test_a_started_message_is_no_answer_to_the_athlete(rt, pushed):
    user, _ = ask(rt)
    assert not start(rt).is_error
    assert (chat_q.unanswered(rt.engine) or {})["id"] == user["id"]
    agent_events.run(rt)
    assert [d["context"]["message_id"] for d in chat_due(rt)] == [user["id"]]


def test_no_message_in_between_while_an_answer_is_written(rt, pushed):
    ask(rt, status=chat_q.RUNNING)
    assert start(rt).is_error


@pytest.mark.parametrize("bad", [{"kind": "alarm"}, {"about": "Pijn in de knie"}, {"text": " "}])
def test_wrong_input_is_refused(rt, pushed, bad):
    assert start(rt, **bad).is_error
    assert count(rt) == 0


def test_a_failed_push_keeps_the_message(rt, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("no network")

    monkeypatch.setattr(alerts, "deliver", broken)
    assert _data(start(rt))["delivery"] == "in the chat only"
    assert count(rt) == 1


def test_the_built_in_coach_sees_the_tool_only_while_it_holds_the_mode(runtime, clock, pushed):
    name = "vibesynergy_chat_start"
    clock["at"] = datetime(2026, 1, 14, 12, 0, tzinfo=contact.zone(runtime))
    assert name not in (task_tools.only("coach") or ())
    assert name not in (task_tools.only("report", starts=True) or ())
    shown = task_tools.only("coach", starts=True)
    box = runner_tools.ToolBox(runtime, caching.offer_scopes("coach"), only=shown)
    args = {"text": TEXT, "kind": "message", "about": "x", "idempotency_key": "k"}
    assert box.call(name, args)[1]  # shown, but the mode is off
    enable(runtime)
    save(runtime, on=True)
    text, failed = box.call(name, args)
    assert not failed, text
