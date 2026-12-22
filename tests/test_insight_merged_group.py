"""The day's insight bundle and a workout whose group id changes while it waits.

A workout that reaches VibeSynergy as a file first is its own group (``files:<id>``). When
the Garmin copy comes in later the two are merged and the group id becomes the Garmin one.
The insight run queued for the ``activity.published`` event waits for the evening moment with
the id it was queued with; the workout must still get exactly one built-in insight run, and
that run must read and write the workout under the id it has by then.

Synthetic data only; the model is a scripted fake.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel, done, tool_use
from test_evidence import START, activity, put

from vibesynergy.coach_runner import batching, handler, insight_rewrite, registry, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.query import agent_events, views
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import coach_decision_log, coach_run
from vibesynergy.store.schema import job as job_table

T0 = START + timedelta(hours=1)
PUBLISHED = T0 + timedelta(minutes=6)
MERGED = PUBLISHED + timedelta(minutes=20)


@pytest.fixture
def rt(runtime):
    opened = Runtime.open(runtime.settings)
    runner_settings.set_api_key(opened, KEY)
    # The waiting case: "At a fixed time" (the evening report's); "Right away" is in
    # test_insight_timing.py.
    runner_settings.save(opened, {"enabled": True, "tasks": {"insight": {"timing": "fixed"}}})
    yield opened
    opened.close()


def _file_first(rt, monkeypatch) -> str:
    """A workout that is public on Strava and has no Garmin copy is announced as published."""
    monkeypatch.setattr(schedule, "utc_now", lambda: PUBLISHED)
    agent_events.since(rt, now=START - timedelta(hours=1))
    agent_events.since(rt, now=START - timedelta(hours=1), key="published_since")
    put(rt, "files", replace(activity(), source_id="3", name="Indoor ride", fit_id=None))
    put(
        rt,
        "strava",
        replace(
            activity(), source_id="2", name="Indoor ride", fit_id=None, extra={"private": False}
        ),
    )
    agent_events.observe(rt, now=T0)
    result = agent_events.run(rt, now=PUBLISHED)
    assert result["published"]
    assert views.resolve_activity(rt.engine, "files:3") == "files:3"
    return result["published"]


def _merge(rt) -> None:
    """The Garmin copy comes in: the group id becomes the Garmin one."""
    put(rt, "garmin", activity())
    assert views.resolve_activity(rt.engine, "files:3") == "garmin:1"


def _jobs(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(job_table).where(job_table.c.kind == schedule.JOB)).mappings()
        return [dict(r) for r in rows if r["payload"]["job"] == "insight"]


def _runs(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(coach_run).where(coach_run.c.job == "insight")).mappings()
        return [dict(r) for r in rows]


def test_a_merged_workout_keeps_its_waiting_insight_run(rt, monkeypatch) -> None:
    event_id = _file_first(rt, monkeypatch)
    evening = batching.evening_at(rt, runner_settings.load(rt), PUBLISHED)
    (queued,) = _jobs(rt)
    assert queued["payload"]["run_key"] == event_id
    assert queued["payload"]["payload"]["activity_ids"] == ["files:3"]
    assert schedule._aware(queued["run_after"]) == evening  # pyright: ignore[reportPrivateUsage]

    _merge(rt)

    # The waiting run is still this workout's: the page says when it is written, and neither
    # the Publish tick nor a second event queues another run for it.
    with rt.engine.connect() as conn:
        assert schedule.insight_busy(conn, ["garmin:1"]) is True
        assert schedule.insight_waits(conn, "garmin:1", MERGED) == evening
    assert insight_rewrite.status(rt, "garmin:1", MERGED)["state"] == "evening"
    assert insight_rewrite.after_publish(rt, "garmin:1", MERGED) is None
    assert len(_jobs(rt)) == 1


def test_a_merged_workout_gets_exactly_one_builtin_insight_run(rt, monkeypatch) -> None:
    event_id = _file_first(rt, monkeypatch)
    _merge(rt)
    assert insight_rewrite.after_publish(rt, "garmin:1", MERGED) is None

    with rt.engine.begin() as conn:  # the evening moment has come
        conn.execute(job_table.update().values(run_after=PUBLISHED))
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
    assert worker.run_once() is False  # nothing else was queued

    start = fake.requests[0]["messages"][0]["content"]
    # The run names the workout by the id it has now, with the key that goes with it.
    assert "activity_ids=garmin:1" in start
    assert 'activity_id "garmin:1": idempotency_key "insight-garmin:1"' in start
    assert "files:3" not in start.split("</routine-fire-payload>")[0]
    (row,) = _runs(rt)
    assert row["run_key"] == event_id and row["status"] == "done" and row["trigger"] == "event"
    with rt.engine.connect() as conn:
        (entry,) = (
            conn.execute(
                select(coach_decision_log).where(
                    coach_decision_log.c.entry_type == "activity_assessment"
                )
            )
            .mappings()
            .all()
        )
    assert entry["meta"]["public_insight"] == "Rustige rit, netjes in Z2."


def test_two_waiting_workouts_that_merge_into_one_are_named_once(rt, monkeypatch) -> None:
    _file_first(rt, monkeypatch)
    _merge(rt)
    payload = {"activity_ids": ["files:3", "garmin:1", "garmin:404"]}
    assert schedule.current_groups(rt.engine, payload["activity_ids"]) == ["garmin:1"]


@pytest.mark.parametrize("task", sorted(registry.live()))
def test_with_default_settings_the_api_coach_runs_every_task(rt, task) -> None:
    """No handler saved (the default): every live task is the built-in coach's, so neither
    ``runner.run`` nor ``schedule.due_runs`` skips it as "the athlete's own agent"."""
    cfg = runner_settings.load(rt)
    assert "handler" not in (cfg.tasks.get(task) or {})
    assert handler.of(cfg, task) == handler.BUILTIN
    assert handler.builtin_runs(cfg, task) is True


def test_with_default_settings_a_queued_insight_is_not_skipped(rt, monkeypatch) -> None:
    _file_first(rt, monkeypatch)
    with rt.engine.begin() as conn:
        conn.execute(job_table.update().values(run_after=PUBLISHED))
    fake = FakeModel(done())
    monkeypatch.setattr(runner, "AnthropicClient", lambda key: fake)
    rt.worker(lane="coach").run_once()
    assert fake.requests, "the API coach was asked"
    (row,) = _runs(rt)
    assert row["model"] != "mcp agent" and row["status"] != "skipped"


def test_right_away_a_merged_workout_still_gets_exactly_one_run(rt, monkeypatch) -> None:
    """ "Right away": the insight is queued at activity.ready under the id the workout had
    (the Strava one); when the Garmin copy merges before it runs, it is read and written under
    the Garmin id, and the publish event and the Publish tick add nothing."""
    runner_settings.save(rt, {"tasks": {"insight": {"timing": "direct"}}})
    published = _file_first(rt, monkeypatch)
    (queued,) = _jobs(rt)  # one run for ready and published together
    assert queued["payload"]["run_key"] != published  # it is the ready event's
    assert queued["payload"]["payload"]["event_type"] == agent_events.ACTIVITY_READY
    assert queued["payload"]["payload"]["activity_ids"] == ["files:3"]
    assert schedule._aware(queued["run_after"]) <= PUBLISHED  # pyright: ignore[reportPrivateUsage]

    _merge(rt)
    assert insight_rewrite.after_publish(rt, "garmin:1", MERGED) is None
    fake = FakeModel(done())
    monkeypatch.setattr(runner, "AnthropicClient", lambda key: fake)
    worker = rt.worker(lane="coach")
    assert worker.run_once() is True
    assert worker.run_once() is False
    assert len(fake.requests) == 1
    start = fake.requests[0]["messages"][0]["content"]
    assert "activity_ids=garmin:1" in start
    assert "files:3" not in start.split("</routine-fire-payload>")[0]
