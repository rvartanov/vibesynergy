"""A page keeps moving while a job computes in the same process.

Every row SQLite hands over gives up the interpreter lock, and a busy thread keeps it for a
switch interval, so what counts is how many rows a page reads and how long that interval is.
Counts rows, not time, so it does not depend on the machine."""

from __future__ import annotations

import sys
from datetime import date, timedelta

import pytest
from sqlalchemy import event, insert

from vibesynergy.cli import main, server
from vibesynergy.query import training
from vibesynergy.store.schema import daily_unified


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
