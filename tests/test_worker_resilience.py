"""Worker loop resilience, sync timeouts and lane health."""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from vibesynergy.api.app import create_app
from vibesynergy.sync import lanes
from vibesynergy.sync.engine import SyncTimeout
from vibesynergy.sync.worker import Worker


def test_worker_survives_operational_error_from_claim(runtime, monkeypatch) -> None:
    q = runtime.jobs
    calls = {"n": 0}
    real_claim = q.claim

    def flaky_claim(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_claim(*args, **kwargs)

    monkeypatch.setattr(q, "claim", flaky_claim)
    job_id = q.enqueue("ping", {})
    stop = threading.Event()
    worker = Worker(q, {"ping": lambda _job: None})
    thread = threading.Thread(target=worker.run, kwargs={"stop": stop, "poll_seconds": 0.05})
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if q.recent(status="done") and q.recent(status="done")[0]["id"] == job_id:
                break
            time.sleep(0.02)
        else:
            pytest.fail("job did not complete")
        assert thread.is_alive()
    finally:
        stop.set()
        thread.join(timeout=5)
    assert not thread.is_alive()


def test_health_reports_dead_lane(runtime) -> None:
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    prior = dict(lanes._lanes)
    lanes._lanes.clear()
    try:
        lanes.register("synthetic", dead)
        reply = TestClient(create_app(runtime)).get("/vibesynergy/health")
        body = reply.json()
        assert reply.status_code == 503
        assert body["ok"] is False
        assert body["status"] == "fail"
        assert body["checks"]["synthetic"] == [{"status": "fail"}]
    finally:
        lanes._lanes.clear()
        lanes._lanes.update(prior)


def test_sync_job_times_out(runtime, monkeypatch) -> None:
    from vibesynergy.sync.engine import _check_sync_deadline

    entered = threading.Event()

    def slow_sync(source_id, datasets=None, window=None, *, deadline=None):
        entered.set()
        while True:
            _check_sync_deadline(deadline)
            time.sleep(0.01)

    settings = replace(runtime.settings, schedule={"sync_job_timeout_minutes": 1 / 60})
    runtime.sync._settings = settings
    monkeypatch.setattr(runtime.sync, "sync", slow_sync)
    runtime.jobs.enqueue("sync", {"source": "demo"})
    stop = threading.Event()
    worker = runtime.worker(lane="sync")
    thread = threading.Thread(target=worker.run, kwargs={"stop": stop, "poll_seconds": 0.05})
    thread.start()
    try:
        assert entered.wait(timeout=5)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            row = runtime.jobs.recent()[0]
            if row["status"] != "running" and "timed out" in (row.get("last_error") or ""):
                break
            time.sleep(0.05)
        else:
            pytest.fail(f"job not failed on timeout: {runtime.jobs.recent()[0]}")
        assert runtime.jobs.counts().get("running", 0) == 0
    finally:
        stop.set()
        thread.join(timeout=10)


def test_sync_raises_when_deadline_is_already_past(runtime) -> None:
    with pytest.raises(SyncTimeout):
        runtime.sync.sync("demo", deadline=time.monotonic() - 0.01)


def test_sync_deadline_helper() -> None:
    from vibesynergy.sync.engine import _check_sync_deadline

    with pytest.raises(SyncTimeout):
        _check_sync_deadline(time.monotonic() - 1)


def test_health_warns_about_a_job_that_runs_for_hours(runtime, monkeypatch) -> None:
    client = TestClient(create_app(runtime))
    runtime.jobs.enqueue("sync", {})
    runtime.jobs.claim("worker")
    assert client.get("/vibesynergy/health").json()["checks"]["jobs"] == [{"status": "pass"}]
    monkeypatch.setattr(runtime.jobs, "oldest_running_seconds", lambda: 7 * 3600)
    reply = client.get("/vibesynergy/health")
    assert (reply.status_code, reply.json()["status"], reply.json()["ok"]) == (200, "warn", True)
    assert reply.json()["checks"]["jobs"] == [{"status": "warn"}]


def test_health_without_a_database_fails_and_says_only_that(runtime, monkeypatch) -> None:
    def broken() -> int:
        raise OperationalError("select private", {}, Exception("/private/path"))

    monkeypatch.setattr(runtime.jobs, "oldest_running_seconds", broken)
    reply = TestClient(create_app(runtime)).get("/vibesynergy/health")
    assert reply.status_code == 503
    assert reply.json()["checks"]["database"] == [{"status": "fail"}]
    assert "private" not in reply.text
