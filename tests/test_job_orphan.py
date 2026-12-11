"""A job never stays 'running' after the worker lost it (#413). Synthetic data only."""

from __future__ import annotations

import os
import socket
from datetime import timedelta

import pytest
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner

from vibesynergy.sync import jobs as jobs_module
from vibesynergy.sync.worker import Worker, blocking_job, recover_stale_jobs

OWN = f"{socket.gethostname()}:{os.getpid()}"
DEAD = f"{socket.gethostname()}:{os.getpid() + 999_999}"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.setattr(jobs_module, "LOCK_WAIT_SECONDS", 0)


def _locked() -> OperationalError:
    return OperationalError("UPDATE job", {}, Exception("database is locked"))


def _row(q):
    return q.recent()[0]


def test_failed_bookkeeping_releases_the_job(runtime, monkeypatch) -> None:
    q = runtime.jobs
    q.enqueue("ping", {})
    worker = Worker(q, {"ping": lambda _job: None})

    def broken_complete(_id):
        raise _locked()

    monkeypatch.setattr(q, "complete", broken_complete)
    with pytest.raises(OperationalError):
        worker.run_once()
    row = _row(q)
    assert row["status"] == "queued" and row["locked_by"] is None
    assert row["attempts"] == 1 and "locked" in row["last_error"]


def test_failed_bookkeeping_on_last_attempt_is_dead(runtime, monkeypatch) -> None:
    q = runtime.jobs
    q.enqueue("ping", {}, max_attempts=1)
    worker = Worker(q, {"ping": lambda _job: None})
    monkeypatch.setattr(q, "complete", lambda _id: (_ for _ in ()).throw(_locked()))
    with pytest.raises(OperationalError):
        worker.run_once()
    assert _row(q)["status"] == "dead"


def test_unreleasable_job_is_recovered_on_next_poll(runtime, monkeypatch) -> None:
    q = runtime.jobs
    q.enqueue("ping", {})
    worker = Worker(q, {"ping": lambda _job: None})
    monkeypatch.setattr(q, "complete", lambda _id: (_ for _ in ()).throw(_locked()))
    monkeypatch.setattr(q, "fail", lambda *_a: (_ for _ in ()).throw(_locked()))
    with pytest.raises(OperationalError):
        worker.run_once()
    assert _row(q)["status"] == "running"  # nothing could be written
    assert recover_stale_jobs(q) == 1  # our own id, but not working on it
    row = _row(q)
    assert row["status"] == "queued" and row["locked_by"] is None
    assert row["attempts"] == 1 and row["last_error"]


def test_orphan_of_own_worker_at_max_attempts_is_dead(runtime) -> None:
    q = runtime.jobs
    q.enqueue("ping", {}, max_attempts=1)
    q.claim(OWN)
    assert recover_stale_jobs(q) == 1
    assert _row(q)["status"] == "dead"


def test_dead_owner_is_released_at_start_and_remote_is_left(runtime) -> None:
    q = runtime.jobs
    q.enqueue("a", {})
    q.enqueue("b", {})
    q.claim(DEAD)
    q.claim("other-host:5")
    assert recover_stale_jobs(q) == 1
    by_kind = {r["kind"]: r["status"] for r in q.recent()}
    assert by_kind == {"a": "queued", "b": "running"}


def test_active_job_of_this_worker_is_not_released(runtime) -> None:
    q = runtime.jobs
    q.enqueue("ping", {})
    seen = []

    def handler(job):
        seen.append(recover_stale_jobs(q))  # another lane polling meanwhile

    assert Worker(q, {"ping": handler}).run_once()
    assert seen == [0]
    assert _row(q)["status"] == "done"


def test_short_lock_is_retried_and_job_finishes(runtime, monkeypatch) -> None:
    q = runtime.jobs
    q.enqueue("ping", {})
    real = jobs_module.JobQueue._finish.__wrapped__
    calls = {"n": 0}

    def flaky(self, job_id, **values):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _locked()
        return real(self, job_id, **values)

    monkeypatch.setattr(
        jobs_module.JobQueue, "_finish", jobs_module.retry_locked(flaky), raising=True
    )
    assert Worker(q, {"ping": lambda _job: None}).run_once()
    assert calls["n"] == 3
    assert _row(q)["status"] == "done"


def test_lock_that_never_lifts_gives_up(runtime, monkeypatch) -> None:
    q = runtime.jobs
    q.enqueue("ping", {})
    monkeypatch.setattr(jobs_module, "LOCK_RETRIES", 2)
    calls = {"n": 0}

    @jobs_module.retry_locked
    def always():
        calls["n"] += 1
        raise _locked()

    with pytest.raises(OperationalError):
        always()
    assert calls["n"] == 2


def test_blocking_job_ignores_orphans(runtime) -> None:
    q = runtime.jobs
    q.enqueue("calendar", {})
    q.claim(DEAD)
    assert blocking_job(q) is None
    q.enqueue("sync", {})
    q.claim("other-host:5", kinds=("sync",))
    blocker = blocking_job(q)
    assert blocker["kind"] == "sync" and blocker["locked_by"] == "other-host:5"


@pytest.fixture
def update_cli(runtime, monkeypatch):
    from vibesynergy import updater
    from vibesynergy.cli import main

    monkeypatch.setattr(
        updater,
        "check",
        lambda: {"behind": 1, "latest": "abcdef1234", "count_known": True, "titles": []},
    )
    monkeypatch.setattr(updater, "installed", lambda: {"kind": "tool"})
    monkeypatch.setattr(main, "_runtime", lambda _config: runtime)
    ran = []
    monkeypatch.setattr(updater, "run", lambda *a, **k: ran.append(1) or {"result": "ok"})
    monkeypatch.setattr("vibesynergy.cut_release.cut", lambda **_k: None)
    return main, ran


def test_update_names_the_blocking_job(runtime, update_cli) -> None:
    main, ran = update_cli
    q = runtime.jobs
    q.enqueue("calendar", {})
    job = q.claim("other-host:5")
    result = CliRunner().invoke(main.app, ["update", "--yes"])
    assert result.exit_code == 1
    assert f"#{job.id}, calendar, running since " in result.output
    assert not ran


def test_update_goes_on_past_an_orphan(runtime, update_cli) -> None:
    main, ran = update_cli
    q = runtime.jobs
    q.enqueue("calendar", {})
    q.claim(DEAD)
    result = CliRunner().invoke(main.app, ["update", "--yes"])
    assert result.exit_code == 0, result.output
    assert ran
    assert _row(q)["status"] == "queued"


def test_backoff_keeps_released_job_waiting(runtime) -> None:
    q = runtime.jobs
    q.enqueue("ping", {})
    q.claim(OWN)
    recover_stale_jobs(q)
    assert q.claim("w") is None
    assert _row(q)["run_after"] is not None
    assert timedelta(0) < jobs_module.backoff(1)


# --- `vibesynergy jobs release` (#507) ---------------------------------------------------


@pytest.fixture
def jobs_cli(runtime, monkeypatch):
    from vibesynergy.cli import main

    monkeypatch.setattr(main, "_runtime", lambda _config: runtime)
    return main


def test_update_points_at_release_for_a_job_of_another_machine(runtime, update_cli) -> None:
    main, ran = update_cli
    q = runtime.jobs
    q.enqueue("calendar", {})
    job = q.claim("otherhost:123")
    result = CliRunner().invoke(main.app, ["update", "--yes"])
    assert result.exit_code == 1
    flat = " ".join(result.output.split())
    assert "another machine" in flat
    assert f"vibesynergy jobs release {job.id}" in flat
    assert not ran


def test_update_for_a_local_job_does_not_suggest_release(runtime, update_cli) -> None:
    main, _ran = update_cli
    q = runtime.jobs
    q.enqueue("calendar", {})
    q.claim(f"{socket.gethostname()}:{os.getppid()}")  # another live process of this host
    result = CliRunner().invoke(main.app, ["update", "--yes"])
    assert result.exit_code == 1
    assert "jobs release" not in result.output


def test_release_requeues_a_job_of_another_machine(runtime, jobs_cli) -> None:
    q = runtime.jobs
    q.enqueue("calendar", {})
    job = q.claim("otherhost:123")
    result = CliRunner().invoke(jobs_cli.app, ["jobs", "release", str(job.id), "--yes"])
    assert result.exit_code == 0, result.output
    assert "otherhost:123" in result.output
    row = _row(q)
    assert row["status"] == "queued" and row["locked_by"] is None
    assert row["attempts"] == 0
    assert row["last_error"] == "Released by the owner"
    assert q.running() == []


def test_release_asks_first_and_stops_on_no(runtime, jobs_cli) -> None:
    q = runtime.jobs
    q.enqueue("calendar", {})
    job = q.claim("otherhost:123")
    result = CliRunner().invoke(jobs_cli.app, ["jobs", "release", str(job.id)], input="n\n")
    assert result.exit_code == 0
    assert _row(q)["status"] == "running"
    result = CliRunner().invoke(jobs_cli.app, ["jobs", "release", str(job.id)], input="y\n")
    assert result.exit_code == 0, result.output
    assert _row(q)["status"] == "queued"


def test_release_refuses_a_job_that_is_not_running(runtime, jobs_cli) -> None:
    q = runtime.jobs
    q.enqueue("calendar", {})
    result = CliRunner().invoke(jobs_cli.app, ["jobs", "release", "1", "--yes"])
    assert result.exit_code == 1
    assert "not running" in result.output
    assert _row(q)["status"] == "queued"


def test_release_refuses_a_live_local_worker_unless_forced(runtime, jobs_cli) -> None:
    q = runtime.jobs
    q.enqueue("calendar", {})
    job = q.claim(f"{socket.gethostname()}:{os.getppid()}")
    result = CliRunner().invoke(jobs_cli.app, ["jobs", "release", str(job.id), "--yes"])
    assert result.exit_code == 1
    assert _row(q)["status"] == "running"
    result = CliRunner().invoke(jobs_cli.app, ["jobs", "release", str(job.id), "--yes", "--force"])
    assert result.exit_code == 0, result.output
    assert _row(q)["status"] == "queued"


def test_release_does_not_touch_a_job_claimed_again(runtime) -> None:
    q = runtime.jobs
    q.enqueue("calendar", {})
    job = q.claim("otherhost:123")
    assert q.release_running(job.id, "someone-else:1") is False
    assert q.release_running(job.id, "otherhost:123") is True
    assert q.release_running(job.id, "otherhost:123") is False
