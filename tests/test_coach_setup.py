# ruff: noqa: F811
"""The coach setup from one sentence (#463): the diff, what it never touches and its undo.

The model is a scripted fake; every word is synthetic."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_chat import WRITE, FakeModel, enable, rt, said  # noqa: F401

from vibesynergy.coach_runner import coach_setup, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelError
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_profiles
from vibesynergy.query import coach_setup as setup_q
from vibesynergy.store.schema import audit_log, coach_run


def answer(**fields):
    return said(json.dumps(fields))


def test_clean_keeps_known_values_that_differ_and_nothing_about_money(rt):
    raw = json.dumps(
        {
            "profile": "no-such-profile",
            "humour": "often",
            "strictness": "profile",  # the value it has now: no change
            "detail": "very long",
            "language": "en",
            "tasks_off": ["monthly", "injury", "nope"],
            "tasks_on": ["block"],
            "monthly_cap_usd": 5000,
            "provider": "openai",
        }
    )
    got = setup_q.clean("```json\n" + raw + "\n```", rt)
    assert got is not None
    keys = {c["key"]: c for c in got["changes"]}
    assert set(keys) == {"humour", "language"}  # block is on already, monthly is off already
    assert keys["humour"] == {"key": "humour", "from": "profile", "to": "often"}
    assert "task:injury" not in keys and "monthly_cap_usd" not in keys


def test_task_lines_carry_the_cost_change_from_the_last_days(rt):
    report = {"days": 30, "jobs": [{"job": "block", "cost_usd": 3.0}]}
    got = setup_q.clean(json.dumps({"tasks_off": ["block"], "tasks_on": ["monthly"]}), rt, report)
    assert got is not None
    assert {c["key"] for c in got["changes"]} == {"task:block", "task:monthly"}
    assert got["cost_change_usd"] == -3.0
    assert got["cost_known"] is False  # the month report never ran: its cost is unknown


def test_apply_changes_only_the_given_lines_and_each_undoes(rt):
    out = setup_q.apply(
        rt, [{"key": "detail", "to": "detailed"}, {"key": "task:block", "to": False}]
    )
    assert out["applied"] == [
        {"key": "detail", "from": "concise", "to": "detailed"},
        {"key": "task:block", "from": True, "to": False},
    ]
    assert coach_profiles.policy_values(rt.engine)["detail"] == "detailed"
    assert runner_settings.load(rt).schedule["block"]["on"] is False
    back = setup_q.apply(rt, [{"key": "task:block", "to": True}], undo=True)
    assert back["applied"][0]["to"] is True
    assert runner_settings.load(rt).schedule["block"]["on"] is True
    assert coach_profiles.policy_values(rt.engine)["detail"] == "detailed"  # its own line stays
    with rt.engine.connect() as conn:
        actions = [r["action"] for r in conn.execute(select(audit_log)).mappings()]
    assert "coach.setup.apply" in actions and "coach.setup.undo" in actions


def test_an_event_task_switches_in_the_task_settings(rt):
    setup_q.apply(rt, [{"key": "task:checkin", "to": False}])
    assert runner_settings.load(rt).tasks["checkin"]["on"] is False


@pytest.mark.parametrize(
    "line",
    [
        {"key": "monthly_cap_usd", "to": 5},
        {"key": "provider", "to": "openai"},
        {"key": "contact_window", "to": "00:00-23:59"},
        {"key": ["detail"], "to": "detailed"},
        {"key": "task:injury", "to": False},
        {"key": "task:reply", "to": True},
        {"key": "detail", "to": "enormous"},
        {"key": "task:block", "to": "yes"},
    ],
)
def test_apply_refuses_money_keys_safety_and_unknown_values(rt, line):
    with pytest.raises(ValueError):
        setup_q.apply(rt, [line])


def test_propose_without_an_ai_coach_says_off(rt):
    got = coach_setup.propose(rt, "Synthetic sentence")
    assert got["state"] == "off" and got["changes"] == []


def test_propose_is_one_logged_call_without_tools(rt):
    enable(rt)
    model = FakeModel(answer(detail="detailed", tasks_off=["block"]))
    got = coach_setup.propose(rt, "Synthetic: more detail, no block reviews", client=model)
    assert got["state"] == "ok"
    assert {c["key"] for c in got["changes"]} == {"detail", "task:block"}
    request = model.requests[0]
    assert "tools" not in request
    assert request["messages"][0]["content"] == "Synthetic: more detail, no block reviews"
    assert "Never mention or change money" in request["system"][0]["text"]
    with rt.engine.connect() as conn:
        rows = conn.execute(select(coach_run)).mappings().all()
    assert [r["status"] for r in rows] == ["done"]
    assert rows[0]["harness"]["task"] == "coach_setup"
    # Proposing changes nothing.
    assert coach_profiles.policy_values(rt.engine)["detail"] == "concise"


@pytest.mark.parametrize(
    "script", [ModelError("down", retry=True), said("not json at all")], ids=["error", "useless"]
)
def test_a_failing_or_useless_answer_is_failed_and_closed(rt, script):
    enable(rt)
    got = coach_setup.propose(rt, "Synthetic sentence", client=FakeModel(script))
    assert got["state"] == "failed" and got["changes"] == []
    with rt.engine.connect() as conn:
        statuses = [r["status"] for r in conn.execute(select(coach_run)).mappings()]
    assert statuses == ["failed"]


def test_the_routes(rt, monkeypatch):
    client = TestClient(create_portal_app(rt), base_url="https://server.example.ts.net:8447")
    off = client.post("/api/coach/setup", json={"text": "Synthetic"}, headers=WRITE)
    assert off.status_code == 200 and off.json()["data"]["state"] == "off"
    enable(rt)
    fake = FakeModel(answer(language="en"))
    monkeypatch.setattr(runner, "_client", lambda rt, client, provider="anthropic": fake)
    on = client.post("/api/coach/setup", json={"text": "Synthetic: in English"}, headers=WRITE)
    assert on.json()["data"]["changes"] == [{"key": "language", "from": "auto", "to": "en"}]
    done = client.post(
        "/api/coach/setup/apply", json={"lines": [{"key": "language", "to": "en"}]}, headers=WRITE
    )
    assert done.status_code == 200
    assert done.json()["data"]["applied"][0] == {"key": "language", "from": "auto", "to": "en"}
    bad = client.post(
        "/api/coach/setup/apply",
        json={"lines": [{"key": "monthly_cap_usd", "to": 9}]},
        headers=WRITE,
    )
    assert bad.status_code == 400


def test_a_shared_link_never_reaches_the_setup_routes():
    from vibesynergy.portal import share

    for pages in (("coach",), ("dashboard", "diary"), (share.ALL,)):
        link = share.Share("x", "t", pages, True)
        assert not link.allows("POST", "/coach/setup")
        assert not link.allows("POST", "/coach/setup/apply")
