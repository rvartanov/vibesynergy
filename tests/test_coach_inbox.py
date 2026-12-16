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
