"""SQLite engine pooling: one shared engine across portal, API, workers and MCP."""

from __future__ import annotations

import os
import socket
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import event
from sqlalchemy.pool import QueuePool

from vibesynergy.store import db


def test_create_db_engine_keeps_connections_and_never_waits(settings) -> None:
    """Connections are reused (opening SQLite per query was a large part of a page's time),
    and the pool has no limit, so nobody waits on it under load."""
    engine = db.create_db_engine(settings.db_path)
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == db.POOL_SIZE
        assert engine.pool._max_overflow == -1
        opened = []
        event.listen(engine, "connect", lambda *_: opened.append(1))
        for _ in range(20):
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
        assert len(opened) == 1  # one connection, used twenty times
    finally:
        engine.dispose()


def test_many_concurrent_connections_do_not_exhaust_pool(runtime) -> None:
    assert isinstance(runtime.engine.pool, QueuePool)

    def ping() -> int:
        with runtime.engine.connect() as conn:
            return conn.exec_driver_sql("SELECT 1").scalar_one()

    # Twice the pool's size at once: the extra connections open and close, nobody waits.
    with ThreadPoolExecutor(max_workers=2 * db.POOL_SIZE) as pool:
        assert list(pool.map(lambda _: ping(), range(4 * db.POOL_SIZE))) == [1] * 4 * db.POOL_SIZE


def _scratch_engine(tmp_path):
    engine = db.create_db_engine(tmp_path / "pool.sqlite")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE note (id INTEGER PRIMARY KEY, text TEXT)")
    return engine


def test_every_connection_has_the_pragmas_also_a_reused_one(tmp_path) -> None:
    """The pragmas are set when a connection is opened, so a reused one and an overflow one
    (opened beyond the kept ones) carry them like the first."""
    engine = _scratch_engine(tmp_path)
    try:

        def pragmas(conn) -> tuple:
            return tuple(
                conn.exec_driver_sql(f"PRAGMA {name}").scalar_one()
                for name in ("journal_mode", "synchronous", "foreign_keys", "busy_timeout")
            )

        expected = ("wal", 1, 1, 10000)
        for _ in range(3):  # the same kept connection, three times
            with engine.connect() as conn:
                assert pragmas(conn) == expected
        held = [engine.connect() for _ in range(db.POOL_SIZE + 2)]  # kept and overflow
        try:
            assert all(pragmas(conn) == expected for conn in held)
        finally:
            for conn in held:
                conn.close()
    finally:
        engine.dispose()


def test_a_returned_connection_leaks_no_transaction_to_the_next_user(tmp_path) -> None:
    """An unfinished write is rolled back when its connection goes back to the pool: the
    next user does not see it and nothing stays locked."""
    engine = _scratch_engine(tmp_path)
    try:
        conn = engine.connect()
        conn.exec_driver_sql("INSERT INTO note (text) VALUES ('never committed')")
        conn.close()  # no commit: back in the pool, rolled back
        with engine.connect() as other:
            assert other.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == 0
            assert not other.connection.dbapi_connection.in_transaction
        # Another connection (as another process would) can write at once: no lock is kept.
        with engine.begin() as writer:
            writer.exec_driver_sql("INSERT INTO note (text) VALUES ('kept')")
        with engine.connect() as reader:
            assert reader.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == 1

        class Boom(Exception):
            pass

        try:
            with engine.begin() as failing:
                failing.exec_driver_sql("INSERT INTO note (text) VALUES ('rolled back')")
                raise Boom
        except Boom:
            pass
        with engine.connect() as reader:
            assert reader.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == 1
    finally:
        engine.dispose()


def test_reused_connections_see_writes_of_another_process_and_a_restore(tmp_path) -> None:
    """A kept connection has no snapshot of its own: it reads what another connection to the
    file (a CLI command, ``db upgrade``) wrote, and what a restore put back in place."""
    import sqlite3

    from vibesynergy import updater

    engine = _scratch_engine(tmp_path)
    try:
        with engine.connect() as conn:  # the connection that stays in the pool
            assert conn.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == 0
        backup = updater.backup_database(tmp_path / "pool.sqlite", tmp_path / "backups")
        other = sqlite3.connect(tmp_path / "pool.sqlite")
        with other:
            other.execute("INSERT INTO note (text) VALUES ('from elsewhere')")
            other.execute("CREATE TABLE extra (x INTEGER)")  # a schema change too
        other.close()
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == 1
            assert conn.exec_driver_sql("SELECT count(*) FROM extra").scalar_one() == 0
        updater.restore_database(backup, tmp_path / "pool.sqlite")
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == 0
            tables = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master")}
            assert "extra" not in tables
    finally:
        engine.dispose()


def test_concurrent_writers_and_readers_share_the_pool(tmp_path) -> None:
    """Threads (the portal's pool, background jobs) write and read through the same kept
    connections without locking errors or lost rows."""
    engine = _scratch_engine(tmp_path)
    try:

        def work(n: int) -> int:
            with engine.begin() as conn:
                conn.exec_driver_sql("INSERT INTO note (text) VALUES (?)", (f"row {n}",))
            with engine.connect() as conn:
                return conn.exec_driver_sql("SELECT count(*) FROM note").scalar_one()

        with ThreadPoolExecutor(max_workers=db.POOL_SIZE) as pool:
            list(pool.map(work, range(10 * db.POOL_SIZE)))
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == (
                10 * db.POOL_SIZE
            )
    finally:
        engine.dispose()


def test_dispose_closes_the_kept_connections_and_the_engine_reopens(tmp_path) -> None:
    """``db upgrade`` disposes before it restores a backup; the engine opens again after."""
    engine = _scratch_engine(tmp_path)
    try:
        opened = []
        event.listen(engine, "connect", lambda *_: opened.append(1))
        with engine.connect():
            pass
        engine.dispose()
        assert engine.pool.checkedin() == 0
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM note").scalar_one() == 0
        assert len(opened) == 1  # the connection kept before was closed, this one is new
    finally:
        engine.dispose()


def test_recover_stale_jobs_before_workers(tmp_path, monkeypatch) -> None:
    from vibesynergy.core.config import load_settings
    from vibesynergy.runtime import Runtime
    from vibesynergy.sync.worker import Worker, recover_stale_jobs

    config = tmp_path / "config.toml"
    config.write_text(
        f'[paths]\ndata_dir = "{tmp_path / "data"}"\n[user]\ntimezone = "Europe/Amsterdam"\n'
        "[sources.demo]\nenabled = true\n"
    )
    monkeypatch.setenv("VIBESYNERGY_CONFIG", str(config))
    monkeypatch.setenv("VIBESYNERGY_DATA_DIR", str(tmp_path / "data"))
    rt = Runtime.open(load_settings(config))
    rt.migrate()
    try:
        job_id = rt.jobs.enqueue("sync", {"source": "demo"})
        dead_owner = f"{socket.gethostname()}:{os.getpid() + 999_999}"
        rt.jobs.claim(dead_owner)
        assert rt.jobs.recent()[0]["status"] == "running"
        assert recover_stale_jobs(rt.jobs) == 1
        worker = Worker(rt.jobs, {"sync": lambda _job: None})
        assert worker.run_once()
        assert rt.jobs.recent()[0]["status"] == "done"
        assert rt.jobs.recent()[0]["id"] == job_id
    finally:
        rt.close()
