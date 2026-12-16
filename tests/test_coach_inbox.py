"""The trigger inbox (#643): ``coach.due`` events for every task the built-in coach would
start, once per idempotency key, whether or not the API coach runs; polling them over MCP;
and the run an MCP entry with such a key logs. All data is synthetic."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from test_coach_roles import FULL, OK, _call, _data, _today
from test_coach_runner import DAY, enable, local

from vibesynergy.coach_runner import runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.query import agent_events
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.store.schema import agent_event, coach_run

SINCE = "2026-10-01T00:00:00Z"
READ = frozenset({"read"})


def due_events(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(agent_event.c.data)
            .where(agent_event.c.type == agent_events.COACH_DUE)
            .order_by(agent_event.c.occurred_at, agent_event.c.id)
        ).all()
    return [data for (data,) in rows]


def by_task(rt, task: str) -> list[dict]:
    return [d for d in due_events(rt) if d["task"] == task]


def test_scheduled_task_is_recorded_once_without_the_api_coach(runtime):
    assert not runner_settings.load(runtime).enabled  # no API coach at all
    now = local(8, 0)
    first = agent_events.run(runtime, now=now)
    again = agent_events.run(runtime, now=now + timedelta(minutes=5))
    morning = by_task(runtime, "morning")
    assert len(morning) == 1
    assert len(first["due"]) >= 1 and again["due"] == []
    item = morning[0]
    assert item["reason"] == "scheduled"
    assert item["idempotency_key"] == f"morning-{DAY.isoformat()}"
    assert item["for_date"] == DAY.isoformat() == item["run_key"]
    assert item["due_at"].startswith(f"{DAY.isoformat()}T07:00")  # the schedule's time, local
    assert item["deadline"].startswith(f"{DAY.isoformat()}T10:00")  # the window the runner uses
    assert item["context"] == {}


def test_recorded_too_when_the_api_coach_runs(runtime):
    enable(runtime)
    agent_events.run(runtime, now=local(8, 0))
    agent_events.run(runtime, now=local(8, 1))
    assert len(by_task(runtime, "morning")) == 1


def test_a_switched_off_task_gives_no_event(runtime):
    runner_settings.save(runtime, {"schedule": {"evening": {"on": False}}})
    agent_events.run(runtime, now=local(22, 0))
    assert by_task(runtime, "evening") == []


def test_outside_the_window_nothing_is_due(runtime):
    agent_events.run(runtime, now=local(13, 0))  # morning's window (07:00 + 3h) is over
    assert by_task(runtime, "morning") == []


def test_published_activity_gives_an_insight_due(runtime):
    activities = [
        {
            "id": "g1",
            "local_date": "2026-11-02",
            "sources": ["garmin:1"],
            "public_insight_missing": True,
        },
        {
            "id": "g2",
            "local_date": "2026-11-02",
            "sources": ["garmin:2"],
            "public_insight_missing": False,
        },
    ]
    from vibesynergy.coach_runner import trigger_inbox

    now = local(12, 0)
    items = trigger_inbox.insight_items("evt_1", activities, now)
    assert [i["idempotency_key"] for i in items] == ["insight-g1"]
    assert len(agent_events.record_due(runtime, items, now=now)) == 1
    assert agent_events.record_due(runtime, items, now=now) == []
    [event] = by_task(runtime, "insight")
    assert event["context"]["activity_id"] == "g1"


@pytest.fixture
def rt(runtime, monkeypatch):
    from vibesynergy.query import daily_advice

    monkeypatch.setattr(daily_advice, "_runner", lambda rt_: (True, False))
    roles.set_role(runtime.engine, "oa-own", roles.OWN)
    return runtime


def test_agent_polls_coach_due_over_mcp(rt):
    agent_events.run(rt, now=local(8, 0))
    result = _call(rt, "oa-own", READ, "vibesynergy_events", types=["coach.due"], since=SINCE)
    events = _data(result)["events"]
    assert {e["type"] for e in events} == {"coach.due"}
    morning = [e for e in events if e["data"]["task"] == "morning"]
    assert len(morning) == 1
    assert morning[0]["data"]["idempotency_key"] == f"morning-{DAY.isoformat()}"
    assert "coach.due" in _data(result)["types"]


def test_mcp_entry_with_a_due_key_logs_a_run(rt):
    day = _today(rt)
    key = f"morning-{day.isoformat()}"
    now = utc_now()
    agent_events.record_due(
        rt,
        [
            {
                "task": "morning",
                "reason": "scheduled",
                "due_at": now.isoformat(),
                "idempotency_key": key,
                "run_key": day.isoformat(),
                "for_date": day.isoformat(),
            }
        ],
        now=now,
    )
    result = _call(
        rt,
        "oa-own",
        FULL,
        "vibesynergy_coach_write",
        entry_type="morning",
        summary="Rustig aan vandaag.",
        idempotency_key=key,
        for_date=day.isoformat(),
        safety=OK,
    )
    entry = _data(result)
    runs = runner_q.harness_runs(rt, "morning")
    assert len(runs) == 1
    run = runs[0]
    assert (run["model"], run["trigger"], run["status"]) == ("mcp agent", "mcp", "done")
    assert run["cost_usd"] == 0 and run["turns"] == 0
    assert run["entry_id"] == entry["id"]
    assert run["harness"]["owner"] == "mcp agent"
    assert run["harness"]["idempotency_key"] == key
    assert run["harness"]["inputs"]  # the next change of the data is measured against it
    # the API coach does not run the same task again
    assert runner.get_run(rt, "morning", day.isoformat())["id"] == run["id"]
    # writing it again does not log a second run
    _call(
        rt,
        "oa-own",
        FULL,
        "vibesynergy_coach_write",
        entry_type="morning",
        summary="Rustig aan vandaag.",
        idempotency_key=key,
        for_date=day.isoformat(),
        safety=OK,
    )
    with rt.engine.connect() as conn:
        assert len(conn.execute(select(coach_run.c.id)).all()) == 1


def test_an_entry_without_a_due_key_logs_no_run(rt):
    day = _today(rt)
    _call(
        rt,
        "oa-own",
        FULL,
        "vibesynergy_coach_write",
        entry_type="morning",
        summary="Rustig aan.",
        idempotency_key=f"morning-{day.isoformat()}",
        for_date=day.isoformat(),
        safety=OK,
    )
    with rt.engine.connect() as conn:
        assert conn.execute(select(coach_run.c.id)).all() == []


def test_the_inbox_never_asks_the_gate_model_while_the_api_coach_is_off(runtime, monkeypatch):
    from test_coach_runner import KEY, FakeModel
    from test_continuous_advice import at, base_run, hrv

    from vibesynergy.coach_runner import gate, trigger_inbox, triggers

    monkeypatch.setattr(triggers, "DEFAULT_COLLAPSE_MINUTES", 5)
    fake = FakeModel()
    monkeypatch.setattr(runner, "_client", lambda rt, client=None, provider="anthropic": fake)
    # A key and a model for the advice check are still stored, but the coach is switched off.
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(
        runtime,
        {
            "enabled": False,
            "tasks": {gate.TASK: {"provider": "anthropic", "model": "claude-haiku-4-5-20251001"}},
        },
    )
    base_run(runtime)
    hrv(runtime, 48.0)
    trigger_inbox.items(runtime, at(12, 0))
    items = trigger_inbox.items(runtime, at(12, 6))
    assert [i["reason"] for i in items] == ["new_data"]
    assert fake.requests == []
    with runtime.engine.connect() as conn:
        assert conn.execute(select(coach_run.c.id).where(coach_run.c.job == gate.TASK)).all() == []


def test_new_data_updates_by_an_mcp_agent_count_for_the_daily_limit(runtime):
    from test_continuous_advice import at

    from vibesynergy.coach_runner import trigger_inbox, triggers

    now = at(12, 0)
    for n, reason in enumerate(("new_data", "new_data", "scheduled")):
        key = f"morning-{DAY.isoformat()}-event-{n}"
        agent_events.record_due(
            runtime,
            [
                {
                    "task": "morning",
                    "reason": reason,
                    "due_at": now.isoformat(),
                    "idempotency_key": key,
                    "run_key": f"event-{n}",
                    "for_date": DAY.isoformat(),
                }
            ],
            now=now,
        )
        assert (
            trigger_inbox.log_mcp_run(runtime, key, entry_id=None, entry_type="morning", now=now)
            is not None
        )
    assert triggers.runs_today(runtime, now) == 2
    assert triggers.limit_reached(runtime, runner_settings.load(runtime), now)


def _due(rt, task: str, key: str, day) -> None:
    now = utc_now()
    agent_events.record_due(
        rt,
        [
            {
                "task": task,
                "reason": "scheduled",
                "due_at": now.isoformat(),
                "idempotency_key": key,
                "run_key": day.isoformat(),
                "for_date": day.isoformat(),
            }
        ],
        now=now,
    )


def test_an_entry_of_another_type_than_the_task_logs_no_run(rt):
    day = _today(rt)
    key = f"morning-{day.isoformat()}"
    _due(rt, "morning", key, day)
    # an evening entry written with the morning's key does not stand in for the morning
    _call(
        rt,
        "oa-own",
        FULL,
        "vibesynergy_coach_write",
        entry_type="evening",
        summary="Rustig herstellen vanavond.",
        idempotency_key=key,
        for_date=day.isoformat(),
        safety=OK,
    )
    _call(
        rt,
        "oa-own",
        FULL,
        "vibesynergy_coach_write",
        entry_type="note",
        summary="Een losse notitie.",
        idempotency_key=key + "-x",
        for_date=day.isoformat(),
    )
    with rt.engine.connect() as conn:
        assert conn.execute(select(coach_run.c.id)).all() == []
    assert runner.get_run(rt, "morning", day.isoformat()) is None


@pytest.fixture
def mail(monkeypatch):
    from vibesynergy import alerts, mailer

    sent = []
    monkeypatch.setattr(mailer, "configured", lambda settings: True)
    monkeypatch.setattr(alerts, "recipient", lambda settings, engine=None: "athlete@example.test")
    monkeypatch.setattr(
        mailer, "send", lambda settings, to, subject, body, html=None: sent.append(subject)
    )
    return sent


def test_a_report_written_over_mcp_is_mailed_once(rt, mail):
    day = _today(rt)
    key = f"weekly-{day.isoformat()}"
    _due(rt, "weekly", key, day)
    write = dict(
        entry_type="note",
        summary="Een rustige week met genoeg slaap; volgende week iets meer duur.",
        idempotency_key=key,
        for_date=day.isoformat(),
    )
    entry = _data(_call(rt, "oa-own", FULL, "vibesynergy_coach_write", **write))
    assert len(mail) == 1
    run = runner.get_run(rt, "weekly", day.isoformat())
    assert run["entry_id"] == entry["id"] and run["mailed_at"] and run["mail_error"] is None
    _call(rt, "oa-own", FULL, "vibesynergy_coach_write", **write)  # the same key again
    assert len(mail) == 1


def test_a_daily_advice_logged_over_mcp_is_not_mailed(rt, mail):
    day = _today(rt)
    key = f"morning-{day.isoformat()}"
    _due(rt, "morning", key, day)
    _call(
        rt,
        "oa-own",
        FULL,
        "vibesynergy_coach_write",
        entry_type="morning",
        summary="Rustig aan vandaag.",
        idempotency_key=key,
        for_date=day.isoformat(),
        safety=OK,
    )
    assert mail == []
