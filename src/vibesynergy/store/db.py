"""SQLite engine and schema migrations."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import QueuePool

log = logging.getLogger(__name__)

# Open connections kept for reuse. A portal page makes many small queries; opening SQLite
# for each one (and reading its schema again) was a large part of a page's time.
POOL_SIZE = 16
BUSY_TIMEOUT_MS = 10_000


@contextmanager
def write_if_free(engine: Engine, wait_ms: int = 50) -> Iterator[Connection]:
    """A transaction for something that is only kept to save work later: when another writer
    has the database for longer than ``wait_ms``, nothing is stored and nobody waits. A
    rebuild after a sync can hold the write lock for seconds; a page must not wait for it."""
    with engine.connect() as conn:
        conn.exec_driver_sql(f"PRAGMA busy_timeout={wait_ms}")
        try:
            yield conn
            conn.commit()
        except OperationalError as exc:
            conn.rollback()
            if "locked" not in str(exc.orig).lower():
                raise
            log.debug("the database is busy; stored by a later read")
        finally:
            conn.rollback()
            conn.exec_driver_sql(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")


def create_db_engine(db_path: Path) -> Engine:
    """Open SQLite for many concurrent readers/writers in one process.

    Connections are reused (``POOL_SIZE`` kept open), and the pool never makes anyone wait:
    beyond those it opens more (unlimited overflow), which close when they are returned. A
    small pool with a limit made portal, health, MCP and several worker lanes block on
    ``QueuePool`` timeouts under load; WAL and ``busy_timeout`` handle contention instead.
    A returned connection is rolled back, so it holds no read snapshot or lock.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}",
        poolclass=QueuePool,
        pool_size=POOL_SIZE,
        max_overflow=-1,
        pool_pre_ping=False,
        # The archive is private: a failed statement is logged without the values it carried.
        hide_parameters=True,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        cur.close()

    return engine


def _alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", "vibesynergy.store:migrations")
    return cfg


def upgrade(engine: Engine, revision: str = "head") -> None:
    cfg = _alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, revision)


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


@lru_cache(maxsize=1)
def head_revision() -> str | None:
    """The newest migration in the code. Read once: finding it imports every migration, and
    they cannot change while the process runs."""
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def new_revision(engine: Engine, message: str) -> None:
    """Autogenerate a migration from schema.py changes (development only)."""
    cfg = _alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.revision(cfg, message=message, autogenerate=True)
