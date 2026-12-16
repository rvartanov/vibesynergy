"""When the insight of a new activity is written (the timing on the Insight task card).

"Right away" is the default: the insight starts at ``activity.ready``. "With the next coach
run" and "At a fixed time" wait and are written once the day's runs allow, started by
``activity.published`` as before. Whatever the choice, an activity gets one first insight run.

Synthetic data only; the model is a scripted fake."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel, done, strava_public, tool_use
from test_evidence import START, activity, put

from vibesynergy.coach_runner import batching, handler, insight_rewrite, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.query import agent_events
from vibesynergy.query.agent_events import ACTIVITY_PUBLISHED, ACTIVITY_READY
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import agent_event, coach_run
from vibesynergy.store.schema import job as job_table


@pytest.fixture
def rt(runtime):
    opened = Runtime.open(runtime.settings)
    runner_settings.set_api_key(opened, KEY)
    runner_settings.save(opened, {"enabled": True})
    yield opened
    opened.close()


def _at(rt, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(datetime(2030, 3, 4).date(), time(hour, minute), tzinfo=runner.zone(rt))


def _timing(rt, timing: str, at: str | None = None) -> None:
    spec = {"timing": timing, **({"time": at} if at else {})}
    runner_settings.save(rt, {"tasks": {"insight": spec}})


def _event(rt, kind: str, event_id: str, group: str):
    with rt.engine.begin() as conn:
        return schedule.on_agent_event(
            rt,
            conn,
            {
                "type": kind,
                "id": event_id,
                "data": {"activities": [{"id": group, "local_date": "2030-03-04"}]},
            },
        )


def _jobs(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table.c.payload, job_table.c.run_after).where(
                job_table.c.kind == schedule.JOB
            )
        ).all()
    return [
        {**p, "run_after": at} for p, at in rows if isinstance(p, dict) and p["job"] == "insight"
    ]


# --- the setting --------------------------------------------------------------------------------


def test_the_default_is_right_away(rt) -> None:
    cfg = runner_settings.load(rt)
    assert cfg.tasks["insight"]["timing"] == "direct"
    assert batching.insight_timing(cfg) == "direct"
    assert "time" not in cfg.tasks["insight"]


def test_the_timing_is_saved_and_checked(rt) -> None:
    _timing(rt, "fixed", "18:30")
    spec = runner_settings.load(rt).tasks["insight"]
    assert (spec["timing"], spec["time"]) == ("fixed", "18:30")
    _timing(rt, "next_run")  # the time stays for when "fixed" is chosen again
    spec = runner_settings.load(rt).tasks["insight"]
    assert (spec["timing"], spec["time"]) == ("next_run", "18:30")
    for bad in ({"timing": "soon"}, {"time": "25:00"}, {"time": 1830}):
        with pytest.raises(runner_settings.RunnerSettingsError):
            runner_settings.save(rt, {"tasks": {"insight": bad}})
    with pytest.raises(runner_settings.RunnerSettingsError):  # only the insight has it
        runner_settings.save(rt, {"tasks": {"morning": {"timing": "fixed"}}})


def test_the_moments_each_choice_names(rt) -> None:
    now = _at(rt, 8)
    cfg = runner_settings.load(rt)
    assert batching.insight_run_after(rt, cfg, now) == now
    _timing(rt, "fixed")
    cfg = runner_settings.load(rt)
    assert batching.insight_run_after(rt, cfg, now) == _at(rt, 21, 45)  # the evening report's
    _timing(rt, "fixed", "12:15")
    cfg = runner_settings.load(rt)
    assert batching.insight_run_after(rt, cfg, now) == _at(rt, 12, 15)
    late = _at(rt, 13)
    assert batching.insight_run_after(rt, cfg, late) == late  # passed today: at once
    _timing(rt, "next_run")
    cfg = runner_settings.load(rt)
    assert batching.insight_run_after(rt, cfg, now) == _at(rt, 21, 45)  # morning has run
    assert batching.insight_run_after(rt, cfg, _at(rt, 6)) == _at(rt, 7)
    night = _at(rt, 22)
    assert batching.insight_run_after(rt, cfg, night) == night  # no run left today


# --- each mode ----------------------------------------------------------------------------------


def test_right_away_starts_at_activity_ready(rt, monkeypatch) -> None:
    now = _at(rt, 8)
    monkeypatch.setattr(schedule, "utc_now", lambda: now)
    assert _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101") is not None
    (job,) = _jobs(rt)
    assert job["run_key"] == "evt_ready" and job["payload"]["activity_ids"] == ["garmin:101"]
    assert "bundle" not in job["payload"]
    assert schedule._aware(job["run_after"]) == now  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize("timing", ["next_run", "fixed"])
def test_the_waiting_choices_ignore_ready_and_batch_on_published(rt, monkeypatch, timing) -> None:
    _timing(rt, timing)
    now = _at(rt, 8)
    monkeypatch.setattr(schedule, "utc_now", lambda: now)
    assert _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101") is None
    assert _jobs(rt) == []
    assert _event(rt, ACTIVITY_PUBLISHED, "evt_a", "garmin:101") is not None
    assert _event(rt, ACTIVITY_PUBLISHED, "evt_b", "garmin:102") is None  # joins the bundle
    (job,) = _jobs(rt)
    assert job["payload"]["activity_ids"] == ["garmin:101", "garmin:102"]
    assert schedule._aware(job["run_after"]) == _at(rt, 21, 45)  # pyright: ignore[reportPrivateUsage]


def test_a_fixed_time_of_the_athlete(rt, monkeypatch) -> None:
    _timing(rt, "fixed", "12:15")
    monkeypatch.setattr(schedule, "utc_now", lambda: _at(rt, 8))
    _event(rt, ACTIVITY_PUBLISHED, "evt_a", "garmin:101")
    (job,) = _jobs(rt)
    assert schedule._aware(job["run_after"]) == _at(rt, 12, 15)  # pyright: ignore[reportPrivateUsage]


def test_the_next_run_takes_the_waiting_insights_along(rt, monkeypatch) -> None:
    _timing(rt, "next_run")
    monkeypatch.setattr(schedule, "utc_now", lambda: _at(rt, 8))
    _event(rt, ACTIVITY_PUBLISHED, "evt_a", "garmin:101")
    (job,) = _jobs(rt)
    assert schedule._aware(job["run_after"]) == _at(rt, 21, 45)  # pyright: ignore[reportPrivateUsage]
    # A triggered coach run starts at 10:00: the waiting insights go with it, still in one run.
    ten = _at(rt, 10)
    assert schedule.release_waiting_insights(rt, ten) == 1
    (job,) = _jobs(rt)
    assert schedule._aware(job["run_after"]) == ten  # pyright: ignore[reportPrivateUsage]
    assert schedule.release_waiting_insights(rt, ten) == 0


def test_a_fixed_time_is_not_released_by_a_run_of_the_day(rt, monkeypatch) -> None:
    _timing(rt, "fixed")
    monkeypatch.setattr(schedule, "utc_now", lambda: _at(rt, 8))
    _event(rt, ACTIVITY_PUBLISHED, "evt_a", "garmin:101")
    monkeypatch.setattr(schedule, "due_runs", lambda rt, now=None: [])
    assert schedule.enqueue_due(rt, _at(rt, 9)) == []
    (job,) = _jobs(rt)
    assert schedule._aware(job["run_after"]) == _at(rt, 21, 45)  # pyright: ignore[reportPrivateUsage]


# --- one run per activity -----------------------------------------------------------------------


def test_ready_then_published_is_one_run(rt, monkeypatch) -> None:
    monkeypatch.setattr(schedule, "utc_now", lambda: _at(rt, 8))
    assert _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101") is not None
    assert _event(rt, ACTIVITY_PUBLISHED, "evt_pub", "garmin:101") is None  # busy
    assert _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101") is None  # same event again
    assert len(_jobs(rt)) == 1


def test_the_publish_tick_after_ready_queues_nothing(rt, monkeypatch) -> None:
    now = _at(rt, 8)
    monkeypatch.setattr(schedule, "utc_now", lambda: now)
    _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101")
    assert insight_rewrite.after_publish(rt, "garmin:101", now) is None
    assert len(_jobs(rt)) == 1


def test_the_publish_tick_before_ready_leaves_ready_nothing_to_do(rt, monkeypatch) -> None:
    now = _at(rt, 8)
    monkeypatch.setattr(schedule, "utc_now", lambda: now)
    with rt.engine.begin() as conn:
        conn.execute(
            job_table.insert().values(
                kind=schedule.JOB,
                payload={
                    "job": "insight",
                    "run_key": "publish-garmin:101",
                    "for_date": "2030-03-04",
                    "trigger": "publish",
                    "payload": {"activity_ids": ["garmin:101"]},
                },
                status="queued",
                priority=5,
                run_after=now,
                attempts=0,
                max_attempts=3,
                dedupe_key="coach_run:insight:publish-garmin:101",
                created_at=now,
            )
        )
    assert _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101") is None
    assert len(_jobs(rt)) == 1


def test_an_activity_with_an_insight_gets_no_run(rt, monkeypatch) -> None:
    monkeypatch.setattr(schedule, "utc_now", lambda: _at(rt, 8))
    with rt.engine.begin() as conn:
        out = schedule.on_agent_event(
            rt,
            conn,
            {
                "type": ACTIVITY_READY,
                "id": "evt_ready",
                "data": {
                    "activities": [
                        {
                            "id": "garmin:101",
                            "local_date": "2030-03-04",
                            "public_insight_missing": False,
                        }
                    ]
                },
            },
        )
    assert out is None and _jobs(rt) == []


# --- cost and the handler -----------------------------------------------------------------------


def test_the_insight_task_off_queues_nothing(rt) -> None:
    runner_settings.save(rt, {"tasks": {"insight": {"on": False}}})
    assert _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101") is None
    assert _jobs(rt) == []


def test_over_the_monthly_limit_the_run_does_not_call_the_model(rt, monkeypatch) -> None:
    _event(rt, ACTIVITY_READY, "evt_ready", "garmin:101")
    fake = FakeModel(done())
    monkeypatch.setattr(runner, "AnthropicClient", lambda key: fake)
    monkeypatch.setattr(runner, "over_budget", lambda rt, cfg, now=None: True)
    rt.worker(lane="coach").run_once()
    assert fake.requests == []


def test_an_own_agent_gets_only_the_due_event(rt, monkeypatch) -> None:
    """With the insight handled by the athlete's own agent, ready records ``coach.due`` and
    the API coach makes no call."""
    runner_settings.save(rt, {"tasks": {"insight": {"timing": "direct"}}})
    monkeypatch.setattr(handler, "mcp_connected", lambda rt: True)
    runner_settings.save(rt, {"tasks": {"insight": {"handler": "mcp"}}})
    agent_events.since(rt, now=START - timedelta(hours=1))
    put(rt, "garmin", activity())
    agent_events.observe(rt, now=START + timedelta(hours=1))
    result = agent_events.run(rt, now=START + timedelta(hours=1, minutes=6))
    assert result["event"]
    with rt.engine.connect() as conn:
        due = [
            d
            for (d,) in conn.execute(
                select(agent_event.c.data).where(agent_event.c.type == agent_events.COACH_DUE)
            )
            if d["task"] == "insight"
        ]
    assert [d["reason"] for d in due] == ["activity_ready"]
    fake = FakeModel(done())
    monkeypatch.setattr(runner, "AnthropicClient", lambda key: fake)
    rt.worker(lane="coach").run_once()
    assert fake.requests == []
    with rt.engine.connect() as conn:
        rows = conn.execute(select(coach_run.c.status).where(coach_run.c.job == "insight")).all()
    assert all(status == "skipped" for (status,) in rows)


def test_a_real_ready_event_writes_one_insight_with_one_model_call(rt, monkeypatch) -> None:
    agent_events.since(rt, now=START - timedelta(hours=1))
    agent_events.since(rt, now=START - timedelta(hours=1), key="published_since")
    put(rt, "garmin", activity())
    agent_events.observe(rt, now=START + timedelta(hours=1))
    result = agent_events.run(rt, now=START + timedelta(hours=1, minutes=6))
    assert result["event"]
    write = {
        "entry_type": "activity_assessment",
        "summary": "Rustig gereden.",
        "idempotency_key": "insight-garmin:1",
        "for_date": START.date().isoformat(),
        "activity_id": "garmin:1",
        "public_insight": "Rustige rit, netjes in Z2.",
    }
    fake = FakeModel(tool_use("vibesynergy_coach_write", write), done())
    monkeypatch.setattr(runner, "AnthropicClient", lambda key: fake)
    worker = rt.worker(lane="coach")
    assert worker.run_once() is True
    assert worker.run_once() is False
    with rt.engine.connect() as conn:
        (row,) = conn.execute(select(coach_run).where(coach_run.c.job == "insight")).mappings()
    assert row["run_key"] == result["event"] and row["status"] == "done"


def test_published_adds_no_second_call_after_a_finished_ready_run(rt, monkeypatch) -> None:
    agent_events.since(rt, now=START - timedelta(hours=1))
    agent_events.since(rt, now=START - timedelta(hours=1), key="published_since")
    put(rt, "garmin", activity())
    agent_events.observe(rt, now=START + timedelta(hours=1))
    ready = agent_events.run(rt, now=START + timedelta(hours=1, minutes=6))["event"]
    fake = FakeModel(done())  # the model writes nothing: the run ends without an insight
    monkeypatch.setattr(runner, "AnthropicClient", lambda key: fake)
    assert rt.worker(lane="coach").run_once() is True
    assert len(fake.requests) == 1
    # The athlete makes the Strava copy public later: no second model call for the activity.
    put(rt, "strava", strava_public(private=False))
    agent_events.observe(rt, now=START + timedelta(hours=2))
    result = agent_events.run(rt, now=START + timedelta(hours=2, minutes=6))
    assert result["published"] and ready != result["published"]
    assert rt.worker(lane="coach").run_once() is False
    assert len(fake.requests) == 1
