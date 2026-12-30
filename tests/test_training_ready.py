"""The Form page's figures are worked out after a sync (query/training_ready.py): the page
then reads no stream, and it never shows a figure from before the newest data."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

from vibesynergy.core.timeutil import today_in
from vibesynergy.model import Activity, Stream, ZoneSet
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import training_ready


def _stream(rt, key: str, start: datetime, watts: float) -> None:
    times = [start + timedelta(seconds=n) for n in range(1801)]
    rt.parquet.write_stream(
        Stream(key, {"t": times, "hr": [140.0] * 1801, "power": [watts] * 1801})
    )


def _ride(rt, key: str, days_ago: int, watts: float = 200.0) -> datetime:
    day = today_in(rt.settings.timezone) - timedelta(days=days_ago)
    start = datetime.combine(day, time(8), UTC)
    _stream(rt, key, start, watts)
    stored = rt.raw.put(
        source="garmin",
        dataset="test",
        item_key=key,
        payload=key.encode(),
        content_type="text/plain",
    )
    records = [
        ZoneSet("power", "cycling", day, (100.0, 200.0), threshold=250.0),
        Activity(key, start, day, "cycling", elapsed_s=1800.0, moving_s=1800.0, fit_id=key),
    ]
    with rt.engine.begin() as conn:
        write_records(conn, records, source="garmin", raw_item_id=stored.id)
    return start


def _work(rt) -> None:
    worker = rt.worker()
    while worker.run_once():
        pass


@pytest.fixture
def read(runtime, monkeypatch) -> list[str]:
    seen: list[str] = []
    original = type(runtime.parquet).read_stream

    def counted(self, key, columns=None):
        seen.append(key)
        return original(self, key, columns)

    monkeypatch.setattr(type(runtime.parquet), "read_stream", counted)
    return seen


def test_after_a_sync_the_page_counts_nothing_and_shows_the_newest(runtime, read) -> None:
    start = _ride(runtime, "ride-a", 3)
    _ride(runtime, "ride-old", 900)
    runtime.derive()
    _work(runtime)
    assert {"ride-a", "ride-old"} <= set(read)
    with TestClient(create_portal_app(runtime), base_url="http://localhost") as client:

        def page(period: str = "last_3m") -> dict:
            reply = client.get("/api/training", params={"period": period})
            assert reply.status_code == 200, reply.text
            return reply.json()["data"]

        read.clear()
        before = page()
        page("all")
        assert read == []
        # Written again, and the job has not run yet: the page counts it by itself.
        _stream(runtime, "ride-a", start, 260.0)
        assert page() != before
        assert set(read) == {"ride-a"}


def test_it_makes_way_for_a_sync_and_goes_on_after_it(runtime, read) -> None:
    _ride(runtime, "ride-a", 3)
    _ride(runtime, "ride-old", 900)
    runtime.derive()
    runtime.jobs.enqueue("sync", {}, dedupe_key="other")
    training_ready.run(runtime)
    assert set(read) == {"ride-a"}
    waiting = [j for j in runtime.jobs.recent(limit=9) if j["kind"] == training_ready.JOB]
    assert any(j["payload"].get("until") for j in waiting)
    until = next(j["payload"] for j in waiting if j["payload"].get("until"))
    training_ready.run(runtime, until)  # always one period further, however busy it is
    training_ready.run(runtime, {"until": str(today_in("UTC") - timedelta(days=700))})
    assert "ride-old" in read


def test_data_that_comes_in_while_it_runs_gets_a_run_of_its_own(runtime) -> None:
    _ride(runtime, "ride-a", 3)
    runtime.derive()
    claimed = runtime.jobs.claim("test", kinds=(training_ready.JOB,))
    assert claimed is not None
    runtime.derive()
    runtime.derive()
    kinds = [j["status"] for j in runtime.jobs.recent(limit=9) if j["kind"] == training_ready.JOB]
    assert sorted(kinds) == ["queued", "running"]


def test_without_a_stream_nothing_is_queued(runtime) -> None:
    runtime.derive()
    assert not [j for j in runtime.jobs.recent(limit=9) if j["kind"] == training_ready.JOB]
