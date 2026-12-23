"""A page keeps moving while a job computes in the same process.

Every row SQLite hands over gives up the interpreter lock, and a busy thread keeps it for a
switch interval, so what counts is how many rows a page reads and how long that interval is.
Counts rows, not time, so it does not depend on the machine."""

from __future__ import annotations

import sys
import time
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import event, func, insert, select

from vibesynergy.cli import main, server
from vibesynergy.core.timeutil import Window
from vibesynergy.query import training
from vibesynergy.store import db
from vibesynergy.store.schema import activity_load, activity_unified, daily_unified


def _resting(runtime, values: list[float]) -> None:
    rows = [
        {"subject_id": 1, "date": date(2020, 1, 1) + timedelta(days=i), "metric": "hr.resting",
         "value": value, "unit": "bpm", "source": "demo"}
        for i, value in enumerate(values)
    ]  # fmt: skip
    with runtime.engine.begin() as conn:
        conn.execute(insert(daily_unified), rows)


@pytest.mark.parametrize(
    ("values", "median"),
    [([52.0], 52.0), ([60.0, 48.0, 51.0], 51.0), ([60.0, 48.0, 51.0, 55.0], 55.0)],
)
def test_resting_heart_rate_is_the_middle_day(runtime, values, median) -> None:
    _resting(runtime, values)
    found = training.hr_profile(runtime.engine)
    assert (found["rest_hr"], found["rest_from"]) == (median, "median resting HR")


def test_resting_heart_rate_without_any_day_is_the_default(runtime) -> None:
    found = training.hr_profile(runtime.engine)
    assert (found["rest_hr"], found["rest_from"]) == (training.DEFAULT_REST_HR, "default")


def test_years_of_history_are_read_in_one_statement_that_gives_one_row(runtime) -> None:
    _resting(runtime, [50.0 + i % 9 for i in range(1500)])
    seen: list[tuple[str, object]] = []

    def record(_conn, _cursor, statement, params, _context, _many) -> None:
        if "daily_unified" in statement:
            seen.append((statement, params))

    event.listen(runtime.engine, "before_cursor_execute", record)
    try:
        assert training.hr_profile(runtime.engine)["rest_hr"] == 54.0
    finally:
        event.remove(runtime.engine, "before_cursor_execute", record)
    # One statement: a rebuild cannot land between counting the days and picking the middle.
    [(statement, params)] = seen
    with runtime.engine.connect() as conn:
        assert len(conn.exec_driver_sql(statement, params).all()) == 1


def test_a_page_does_not_wait_for_the_write_lock_to_keep_a_load(runtime) -> None:
    """A rebuild after a sync holds the write lock; the loads are shown and stored later."""
    engine, day = runtime.engine, date(2026, 3, 2)
    workout = {
        "group_id": "garmin:1", "subject_id": 1, "local_date": day, "sport": "running",
        "start_utc": datetime(2026, 3, 2, 8, tzinfo=UTC), "elapsed_s": 3600.0,
        "moving_s": 3600.0, "avg_hr": 140.0, "primary_source": "garmin",
        "sources": ["garmin:1"], "updated_at": datetime(2026, 3, 2, 9, tzinfo=UTC),
    }  # fmt: skip
    with engine.begin() as conn:
        conn.execute(insert(activity_unified), [workout])

    def loads() -> list[float]:
        found = training.activity_loads(
            engine, Window(day, day), {"max_hr": 190, "resting_hr": 50}, parquet=runtime.parquet
        )
        return [item["load"] for item in found]

    def stored() -> int | None:
        with engine.connect() as conn:
            return conn.scalar(select(func.count()).select_from(activity_load))

    with engine.connect() as busy:
        busy.exec_driver_sql("BEGIN IMMEDIATE")
        started = time.monotonic()
        shown = loads()
        assert time.monotonic() - started < 2 and shown[0] > 0
        assert stored() == 0
        busy.rollback()
    assert loads() == pytest.approx(shown) and stored() == 1
    # The connection goes back to the pool with the usual patience.
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar() == db.BUSY_TIMEOUT_MS


def test_background_work_gives_way_to_pages() -> None:
    before = sys.getswitchinterval()
    try:
        server.keep_pages_responsive()
        assert sys.getswitchinterval() == pytest.approx(server.SWITCH_INTERVAL)
        assert before > server.SWITCH_INTERVAL
    finally:
        sys.setswitchinterval(before)


def test_serve_makes_background_work_give_way(monkeypatch) -> None:
    class Called(Exception):
        pass

    def called() -> None:
        raise Called

    monkeypatch.setattr(server, "keep_pages_responsive", called)
    with pytest.raises(Called):
        main.serve()
