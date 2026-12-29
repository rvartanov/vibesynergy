"""The archive is counted once and then only where something was written (#931); what one read
remembers ends with that read."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import event, insert

from vibesynergy import ai_view
from vibesynergy.core.timeutil import Window
from vibesynergy.query import plan, plan_lint, request_memo, snapshot, training, views
from vibesynergy.store import raw_counts
from vibesynergy.store.schema import training_plan


def put(rt, key: str, *, source: str = "garmin", dataset: str = "sleep"):
    return rt.raw.put(
        source=source,
        dataset=dataset,
        item_key=key,
        payload=b"{}",
        content_type="application/json",
    )


def processing(engine) -> dict[tuple[str, str], tuple[int, int, int]]:
    return {
        (d["source"], d["dataset"]): tuple(
            d["processing"][k] for k in ("current_items", "pending", "errors")
        )
        for d in views.sync_status(engine)["datasets"]
    }


@pytest.fixture
def counts(runtime):
    """The statements that count the archive."""
    seen: list[tuple[str, object]] = []

    def record(_conn, _cursor, statement, params, *_rest) -> None:
        if "count(*)" in statement and "FROM raw_item" in statement:
            seen.append((statement, params))

    event.listen(runtime.engine, "before_cursor_execute", record)
    yield seen
    event.remove(runtime.engine, "before_cursor_execute", record)


def test_only_what_was_written_is_counted_again(runtime, counts) -> None:
    put(runtime, "a")
    put(runtime, "a", dataset="hrv")
    before = processing(runtime.engine)
    assert before == {("garmin", "sleep"): (1, 1, 0), ("garmin", "hrv"): (1, 1, 0)}
    assert processing(runtime.engine) == before and len(counts) == 1

    counts.clear()
    second = put(runtime, "b")
    assert processing(runtime.engine)[("garmin", "sleep")] == (2, 2, 0)
    [(_statement, params)] = counts
    assert "sleep" in params and "hrv" not in params

    runtime.raw.mark_normalised(second.id, error="does not read")
    assert processing(runtime.engine)[("garmin", "sleep")] == (2, 1, 1)
    runtime.raw.mark_normalised(second.id)
    assert processing(runtime.engine)[("garmin", "sleep")] == (2, 1, 0)
    # A dataset the first count did not know.
    put(runtime, "a", source="withings", dataset="weight")
    assert processing(runtime.engine)[("withings", "weight")] == (1, 1, 0)


def test_a_write_during_the_count_is_counted_next_time(runtime) -> None:
    put(runtime, "a")
    key = ("garmin", "sleep")
    asked = []

    def count(datasets):
        asked.append(datasets)
        if len(asked) == 1:
            raw_counts.touched(key)
        return {key: {"current_items": len(asked)}}

    assert raw_counts.current(runtime.engine, count)[key]["current_items"] == 1
    assert raw_counts.current(runtime.engine, count)[key]["current_items"] == 2
    assert raw_counts.current(runtime.engine, count)[key]["current_items"] == 2
    assert asked == [None, [key]]


@pytest.mark.parametrize("known", [True, False])  # False: both count everything
def test_a_count_that_ends_late_does_not_replace_a_newer_one(runtime, known) -> None:
    """Two requests count at once; the one that began before the write ends last."""
    key, gone = ("garmin", "sleep"), ("garmin", "hrv")
    if known:
        raw_counts.current(runtime.engine, lambda _d: {key: {"pending": 2}, gone: {"pending": 2}})
        raw_counts.touched(key)
        raw_counts.touched(gone)

    def newer(_datasets):
        return {key: {"pending": 0}}

    def older(_datasets):
        raw_counts.touched(key)
        raw_counts.touched(gone)
        assert raw_counts.current(runtime.engine, newer) == newer(None)
        return {key: {"pending": 1}, gone: {"pending": 1}}

    raw_counts.current(runtime.engine, older)
    for _ in range(2):
        assert raw_counts.current(runtime.engine, lambda _d: pytest.fail("counted")) == newer(None)


def test_a_write_from_another_process_is_seen_in_time(runtime, counts, monkeypatch) -> None:
    processing(runtime.engine)
    later = raw_counts.time.monotonic() + raw_counts.MAX_AGE_S
    monkeypatch.setattr(raw_counts.time, "monotonic", lambda: later)
    processing(runtime.engine)
    assert len(counts) == 2


def test_the_ai_coach_still_sees_no_hidden_source(runtime) -> None:
    """Both readers share the counts; the hidden source stays out of the AI's answer."""
    put(runtime, "a")
    put(runtime, "a", source=ai_view.HIDDEN, dataset="activities")
    ai = ai_view.runtime(runtime).engine
    for _ in range(2):  # whoever asks first
        assert (ai_view.HIDDEN, "activities") in processing(runtime.engine)
        assert set(processing(ai)) == {("garmin", "sleep")}
        with ai.connect() as conn:
            assert set(processing(snapshot.SnapshotReader(conn))) == {("garmin", "sleep")}
        put(runtime, "b", source=ai_view.HIDDEN, dataset="activities")


def test_what_a_snapshot_read_does_not_outlive_it(runtime) -> None:
    """The database connection goes back to the pool; the next read must not find old answers."""

    def names() -> tuple[int, dict]:
        with runtime.engine.connect() as conn:
            conn.exec_driver_sql("BEGIN")
            reader = snapshot.SnapshotReader(conn)
            plan.plan(reader, Window(date(2026, 3, 1), date(2026, 3, 2)), date(2026, 3, 1))
            assert snapshot.read_cache(reader) is snapshot.read_cache(reader)
            return len(snapshot.read_cache(reader)["training_plans"]), processing(reader)

    assert names() == (0, {})
    item = put(runtime, "a")
    with runtime.engine.begin() as conn:
        conn.execute(
            insert(training_plan).values(
                source="vibesynergy", source_id="plan-a", subject_id=1, name="Example",
                start_date=date(2026, 3, 1), end_date=date(2026, 3, 29), extra={},
                raw_item_id=item.id, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
            )
        )  # fmt: skip
    assert names() == (1, {("garmin", "sleep"): (1, 1, 0)})
    assert snapshot.read_cache(runtime.engine) is None


def test_a_snapshot_works_the_loads_of_a_period_out_once(runtime, monkeypatch) -> None:
    done = []
    monkeypatch.setattr(
        training, "_read_loads", lambda *a: done.append(a) or [({"load": 40.0}, False)]
    )
    window = Window(date(2026, 3, 1), date(2026, 3, 2))

    def ask(engine, days=window):
        return training._loads_with_kind(
            engine, days, None, parquet=None, sport=None, include_coaching=True
        )

    with runtime.engine.connect() as conn:
        first = ask(snapshot.SnapshotReader(conn))
        first[0][0]["load"] = 0.0  # a caller may change its own copy
        assert ask(snapshot.SnapshotReader(conn)) == [({"load": 40.0}, False)]
        assert len(done) == 1
        ask(snapshot.SnapshotReader(conn), Window(date(2026, 3, 1), date(2026, 3, 3)))
        assert len(done) == 2
    ask(runtime.engine)
    ask(runtime.engine)
    assert len(done) == 4


def test_one_page_checks_the_plan_once(runtime, monkeypatch) -> None:
    done = []
    monkeypatch.setattr(plan_lint, "lint", lambda *a: done.append(a) or [{"code": "x"}])
    day = date(2026, 3, 1)
    with request_memo.scope():
        plan_lint.upcoming(runtime.engine, day)[0]["code"] = "y"
        assert plan_lint.upcoming(runtime.engine, day) == [{"code": "x"}]
        assert len(done) == 1
    plan_lint.upcoming(runtime.engine, day)
    assert len(done) == 2
