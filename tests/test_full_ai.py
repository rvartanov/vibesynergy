"""Full AI mode (#844), step 1: who may hold it, that it only overlays the handlers, and what
happens when the holder is away. All data is synthetic."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import update
from test_coach_runner import DAY, enable
from test_task_handler import WRITE, approve_app, connect, set_handler
from test_task_handler import client as client

from vibesynergy import alerts, webpush
from vibesynergy.coach_runner import contact, full_ai, handler, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.store.schema import mcp_pat, oauth_grant

AGENT = "pat:t-agent"
Refused = runner_settings.RunnerSettingsError


def save(rt, **value):
    return runner_settings.save(rt, {"full_ai": value}).full_ai


def agent(rt, role=roles.PRIMARY, scopes=("read", "coach.write")):
    connect(rt, scopes)
    set_token(rt, expires_at=utc_now() + timedelta(days=30))
    roles.set_role(rt.engine, AGENT, role)


def set_token(rt, **values):
    with rt.engine.begin() as conn:
        conn.execute(update(mcp_pat).where(mcp_pat.c.id == "t-agent").values(**values))


def status(rt, now=None):
    return full_ai.status(rt, runner_settings.load(rt), now)


def test_it_is_off_by_default_and_changes_nothing(runtime):
    cfg = runner_settings.load(runtime)
    assert cfg.full_ai == {**full_ai.DEFAULT, "active": False}
    assert status(runtime)["state"] == "off"
    assert {handler.of(cfg, t) for t in handler.CHOOSABLE} == {"builtin"}


def test_the_ai_coach_inside_vibesynergy_must_be_on(runtime):
    with pytest.raises(Refused, match="switch on the AI coach"):
        save(runtime, on=True)
    enable(runtime)
    spec = save(runtime, on=True)
    assert spec["active"] and spec["holder"] == roles.RUNNER_CLIENT
    assert spec["level"] == "ask" and spec["messages_per_day"] == 2


def test_both_can_be_switched_on_in_one_save(runtime):
    runner_settings.set_api_key(runtime, "sk-ant-synthetic-key")
    saved = runner_settings.save(runtime, {"enabled": True, "full_ai": {"on": True}})
    assert saved.enabled and saved.full_ai["active"]


@pytest.mark.parametrize("role", [roles.OWN, roles.ADVISORY])
def test_only_the_primary_ai_coach_can_hold_it(runtime, role):
    agent(runtime, role)
    with pytest.raises(Refused, match="primary AI coach"):
        save(runtime, on=True, holder=AGENT)
    assert not runner_settings.load(runtime).full_ai["on"]


def test_the_app_must_be_connected_and_may_write(runtime):
    agent(runtime, scopes=("read",))
    with pytest.raises(Refused, match="not connected"):
        save(runtime, on=True, holder=AGENT)
    set_token(runtime, scopes=["read", "coach.write"], revoked_at=utc_now())
    with pytest.raises(Refused, match="not connected"):
        save(runtime, on=True, holder=AGENT)
    set_token(runtime, revoked_at=None, expires_at=utc_now() - timedelta(minutes=1))
    with pytest.raises(Refused, match="not connected"):
        save(runtime, on=True, holder=AGENT)


def test_an_app_over_oauth_needs_a_live_grant(runtime):
    approve_app(runtime, "app-coach", ["read", "coach.write"])
    roles.set_role(runtime.engine, "app-coach", roles.PRIMARY)
    with pytest.raises(Refused, match="not connected"):
        save(runtime, on=True)
    with runtime.engine.begin() as conn:
        conn.execute(
            oauth_grant.insert().values(
                token_hash="a" * 64,
                kind="refresh",
                client_id="app-coach",
                data={},
                expires_at=utc_now() + timedelta(days=1),
                created_at=utc_now(),
            )
        )
    assert save(runtime, on=True)["holder"] == "app-coach"
    with runtime.engine.begin() as conn:
        conn.execute(update(oauth_grant).values(used_at=utc_now()))
    assert status(runtime)["reason"] == "disconnected"


def test_the_holder_handles_every_task_and_the_saved_choices_come_back(runtime):
    enable(runtime)
    agent(runtime)
    set_handler(runtime, "evening", "both")
    save(runtime, on=True)
    cfg = runner_settings.load(runtime)
    assert {handler.of(cfg, t) for t in handler.CHOOSABLE} == {"mcp"}
    assert handler.of(cfg, "advice_gate") == "builtin"
    # No paid API run in the place of the agent.
    assert runner.run(runtime, "morning", "signal-1", DAY, trigger="signal").status == "skipped"
    save(runtime, on=False)
    cfg = runner_settings.load(runtime)
    assert handler.of(cfg, "evening") == "both" and handler.of(cfg, "morning") == "builtin"


def test_losing_the_role_ends_it_at_once(runtime):
    enable(runtime)
    agent(runtime)
    save(runtime, on=True)
    roles.set_role(runtime.engine, AGENT, roles.OWN)
    cfg = runner_settings.load(runtime)
    assert cfg.full_ai["on"] and not cfg.full_ai["active"]
    assert handler.of(cfg, "morning") == "builtin"
    assert status(runtime)["reason"] == "role"


def test_a_silent_agent_is_away_after_three_hours(runtime):
    agent(runtime)
    set_token(runtime, last_used_at=utc_now() - timedelta(days=2))
    save(runtime, on=True)
    now = utc_now()
    assert status(runtime, now)["state"] == "active"  # counted from switching on
    later = now + timedelta(hours=3, minutes=1)
    assert status(runtime, later)["reason"] == "silent"
    set_token(runtime, last_used_at=later - timedelta(minutes=5))
    assert status(runtime, later)["state"] == "active"
    set_token(runtime, revoked_at=now)
    assert status(runtime, now)["reason"] == "disconnected"


def test_one_message_when_away_and_none_when_back(runtime, monkeypatch):
    agent(runtime)
    save(runtime, on=True)
    monkeypatch.setattr(contact, "allowed", lambda rt, **_: True)
    assert alerts._full_ai_away(runtime) == []
    set_token(runtime, revoked_at=utc_now())
    monkeypatch.setattr(
        alerts,
        "collect",
        lambda rt, today, since=None: alerts.Collected(alerts._full_ai_away(rt)),
    )

    pushed = []
    monkeypatch.setattr(alerts, "channels", lambda *a: {"email": False, "push": True})
    monkeypatch.setattr(webpush, "send_all", lambda rt, *a, **k: pushed.append(a) or 1)

    def check():
        found = alerts.check(runtime)
        return found, [a["key"] for a in alerts.open_alerts(runtime.settings)]

    found, open_now = check()
    assert found["new"] == open_now == [alerts.FULL_AI_AWAY]
    found, open_now = check()  # still away: nothing new
    assert found["new"] == [] and open_now == [alerts.FULL_AI_AWAY]
    set_token(runtime, revoked_at=None)
    found, open_now = check()  # back: closed, and no message says so
    assert open_now == []
    assert len(pushed) == 1


def test_outside_the_contact_window_the_message_waits(runtime):
    assert alerts._held(alerts.FULL_AI_AWAY, frozenset({"full_ai"}))
    assert not alerts._held(alerts.FULL_AI_AWAY, frozenset({"attention"}))


@pytest.mark.parametrize(
    "value",
    [
        {"on": "yes"},
        {"level": "all"},
        {"messages_per_day": 11},
        {"messages_per_day": True},
        {"holder": " "},
        {"since": "2026-01-01T00:00:00+00:00"},
        {"active": True},
    ],
)
def test_a_wrong_value_is_refused(runtime, value):
    with pytest.raises(Refused):
        save(runtime, **value)


def test_the_portal_saves_it_and_no_mcp_tool_can(client):
    rt, http = client
    enable(rt)
    answer = http.post(
        "/api/coach-runner/settings",
        json={"full_ai": {"on": True, "level": "days"}},
        headers=WRITE,
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["data"]["full_ai"]["level"] == "days"
    assert runner_q.overview(rt)["full_ai"]["state"] == "active"
    assert not [name for name in roles.WRITE_POLICY if "full_ai" in name]


def test_a_level_nobody_chose_becomes_asking_first(runtime):
    """An older save wrote its default level along; only his own choice stays."""
    old = {"on": False, "holder": None, "level": "plan", "messages_per_day": 2, "since": None}
    assert full_ai.normalise(old)["level"] == "ask"
    assert full_ai.normalise({**old, "on": True, "holder": AGENT})["level"] == "plan"
    agent(runtime)
    save(runtime, on=False, level="days")
    assert save(runtime, on=True)["level"] == "days"
    save(runtime, on=False)
    assert runner_settings.load(runtime).full_ai["level"] == "days"
