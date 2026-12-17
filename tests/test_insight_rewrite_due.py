"""The insight rewrite after a text change has its own ``coach.due`` (#652).

With the insight task on "Your own AI agent" the rewrite is not made by the API coach, so the
agent needs the trigger: task ``insight``, reason ``text_changed``, once per text version.
The insight timing setting (#662) is about the first insight; the rewrite is the athlete's
own action and stays at once for the built-in path. Synthetic data only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from test_insight_rewrite import (  # noqa: F401
    KEY,
    at,
    enable,
    insight_jobs,
    offline,
    write_insight,
)
from test_workout_page import _workout

from vibesynergy.coach_runner import handler, runner, schedule, trigger_inbox
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.query import agent_events, workout_texts
from vibesynergy.store.schema import agent_event


def _rewrite_due(rt):
    with rt.engine.connect() as conn:
        return [
            d
            for (d,) in conn.execute(
                select(agent_event.c.data).where(agent_event.c.type == agent_events.COACH_DUE)
            )
            if d["task"] == "insight" and d["reason"] == "text_changed"
        ]


def _emit(rt, now) -> int:
    """Run the inbox; how many rewrite dues it recorded (the scheduled reports of the day
    are recorded too and are no part of these tests)."""
    before = len(_rewrite_due(rt))
    agent_events.emit_due(rt, now=now)
    return len(_rewrite_due(rt)) - before


def _changed(runtime, monkeypatch, group):
    enable(runtime)
    write_insight(runtime, group)
    t0 = datetime.now(UTC) + timedelta(minutes=10)
    at(monkeypatch, t0)
    workout_texts.set_texts(runtime.engine, group, public="Mijn eigen woorden.")
    return t0


def test_a_text_change_records_one_due_per_text_version(runtime, monkeypatch):
    group = _workout(runtime)
    t0 = _changed(runtime, monkeypatch, group)
    # Still inside the quiet minutes: nothing yet.
    assert _emit(runtime, t0 + timedelta(minutes=2)) == 0
    ready = t0 + timedelta(minutes=6)
    assert _emit(runtime, ready) == 1
    (due,) = _rewrite_due(runtime)
    version = workout_texts.history(runtime.engine, group, "public")[0]["version"]
    assert due["run_key"] == f"text-{group}-{version}"
    assert due["idempotency_key"] == runner.insight_key(group, due["run_key"], redo=True)
    assert due["context"]["activity_id"] == group and due["context"]["redo"] is True
    assert due["context"]["changed"] == ["public"]
    # Recorded once per version, however often it is asked.
    assert _emit(runtime, ready + timedelta(minutes=1)) == 0
    assert len(_rewrite_due(runtime)) == 1
    # A newer text version is a new due.
    at(monkeypatch, ready + timedelta(minutes=2))
    workout_texts.set_texts(runtime.engine, group, public="Nog een keer anders.")
    assert _emit(runtime, ready + timedelta(minutes=9)) == 1
    assert len(_rewrite_due(runtime)) == 2


def test_no_due_without_an_insight_or_when_the_task_or_rewrites_are_off(runtime, monkeypatch):
    group = _workout(runtime)
    enable(runtime)
    at(monkeypatch, datetime.now(UTC) + timedelta(minutes=10))
    workout_texts.set_texts(runtime.engine, group, public="Nog geen inzicht.")
    later = datetime.now(UTC) + timedelta(hours=1)
    assert _emit(runtime, later) == 0  # first insight reads the texts
    write_insight(runtime, group)
    at(monkeypatch, later)
    workout_texts.set_texts(runtime.engine, group, public="Na het inzicht.")
    runner_settings.save(runtime, {"tasks": {"insight": {"on": False}}})
    assert _emit(runtime, later + timedelta(minutes=6)) == 0
    runner_settings.save(runtime, {"tasks": {"insight": {"on": True}}})
    runtime.settings.coach_runner["insight_rewrites_per_day"] = 0
    assert _emit(runtime, later + timedelta(minutes=6)) == 0


def test_an_own_agent_gets_the_due_and_the_api_coach_queues_nothing(runtime, monkeypatch):
    group = _workout(runtime)
    t0 = _changed(runtime, monkeypatch, group)
    monkeypatch.setattr(handler, "mcp_connected", lambda rt: True)
    runner_settings.save(runtime, {"tasks": {"insight": {"handler": "mcp"}}})
    ready = t0 + timedelta(minutes=6)
    monkeypatch.setattr(schedule, "utc_now", lambda: ready)
    schedule.enqueue_due(runtime, ready)
    assert insight_jobs(runtime) == []
    assert _emit(runtime, ready) == 1
    # The agent writes the entry with the key: it is logged as a run, nothing is due again.
    (due,) = _rewrite_due(runtime)
    write_insight(runtime, group, text="Nieuw inzicht.", key=due["idempotency_key"])
    entry_id = trigger_inbox.log_mcp_run(
        runtime, due["idempotency_key"], entry_id=1, entry_type="activity_assessment"
    )
    assert entry_id is not None
    assert _emit(runtime, ready + timedelta(minutes=30)) == 0
    assert [
        i
        for i in trigger_inbox.items(runtime, ready + timedelta(minutes=30))
        if i["reason"] == "text_changed"
    ] == []


@pytest.mark.parametrize("timing", ["direct", "next_run", "fixed"])
def test_the_timing_setting_does_not_delay_or_double_the_built_in_rewrite(
    runtime, monkeypatch, timing
):
    """The built-in path queues the rewrite after the quiet minutes under every timing, once,
    and the ``coach.due`` is recorded at the same moment for the agent."""
    group = _workout(runtime)
    t0 = _changed(runtime, monkeypatch, group)
    runner_settings.save(runtime, {"tasks": {"insight": {"timing": timing}}})
    ready = t0 + timedelta(minutes=6)
    monkeypatch.setattr(schedule, "utc_now", lambda: ready)
    assert _emit(runtime, ready) == 1  # nothing waits for the timing
    queued = schedule.enqueue_due(runtime, ready)
    mine = [j for j in insight_jobs(runtime) if j["id"] in queued]
    assert len(mine) == 1 and mine[0]["payload"]["payload"]["redo"] is True
    schedule.enqueue_due(runtime, ready + timedelta(minutes=1))
    assert len(insight_jobs(runtime)) == 1
